"""End-to-end research ledger, frozen choices and local paper portfolio inbox."""
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tuna_farm.__main__ import main
from tuna_farm.analysis import analyze
from tuna_farm.index_engine import backtest, generate
from tuna_farm.journal import register_run
from tuna_farm.lab import execute, live_rows, research
from tuna_farm.lab_commands import poll
from tuna_farm.lab_demo import OOS, TRAIN, close, market, sample_step, study
from tuna_farm.lab_log import history

KIND = "synthetic"
OWNER = "demo-manager"
RULE = "quality-6-equal-c30-b0-r1-a0"
START = TRAIN + OOS


def request(exp="test"):
    sample = study(exp, "Quality", "quality")
    sample["methods"] = [m for m in generate(sample["idea"])
                         if m["count"] == 6 and m["weighting"] == "equal"]
    return sample


def decision(action="freeze", exp="test", method_id=RULE):
    return {"action": action, "experiment_id": exp, "method_id": method_id,
            "reason": "합성 검증용 사전 지정 후보"}


class LabWorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "lab.sqlite"
        self.inbox = Path(tmp.name) / "inbox"
        self.inbox.mkdir()

    def submit(self, data, actor=OWNER):
        return execute(self.db, KIND, actor, data)

    def prepare(self, exp="test"):
        self.assertEqual(self.submit(request(exp))["status"], "completed")
        self.assertEqual(self.submit(decision(exp=exp))["status"], "freeze")
        self.assertEqual(self.submit(sample_step(exp, "oos", TRAIN, OOS))["status"], "oos")

    def test_ledger_preserves_failed_and_rejected_trials_and_exact_retries(self):
        sample = study("test", "Quality", "quality")
        result = self.submit(sample)
        self.assertEqual((result["methods"], result["scored"], result["rejected"], result["failed"]),
                         (27, 23, 3, 1))
        events = history(self.db, KIND, "test")
        self.assertEqual(events[0]["event"], "registered")
        self.assertTrue(all(e["actor"] == OWNER and e["recorded_at"] for e in events))
        self.assertEqual([e["event"] for e in events].count("proposed"), 27)
        self.assertEqual([e["event"] for e in events].count("started"), 27)
        self.assertEqual(history(self.db, "historical"), [])
        s = research(self.db, KIND)["test"]
        self.assertEqual(s["metrics"]["unique_scored"], 26)
        self.assertEqual(s["metrics"]["failed"], 1)
        failed = next(t for t in s["methods"].values() if t["status"] == "failed")
        rejected = next(t for t in s["methods"].values() if t["status"] == "rejected")
        self.assertIn("cap", failed["reason"])
        self.assertNotIn("excess", failed)
        self.assertTrue(rejected["violations"])
        self.assertEqual(len(rejected["excess"]), TRAIN)
        self.assertIn(rejected["method_id"], s["metrics"]["trials"])
        self.assertEqual(self.submit(sample), result)
        sample["idea"]["theme"] = "Changed"
        with self.assertRaises(ValueError):
            self.submit(sample)
        self.assertEqual(history(self.db, KIND), events)

    def test_interrupted_backtest_resumes_without_duplicate_or_skipped_trial(self):
        sample = request()
        first = backtest(sample["idea"], sample["methods"][0], sample["periods"])
        with (patch("tuna_farm.index_engine.backtest", side_effect=[first, KeyboardInterrupt]),
              self.assertRaises(KeyboardInterrupt)):
            self.submit(sample)
        partial = research(self.db, KIND)["test"]["metrics"]
        self.assertTrue(partial["blocked"])
        self.assertEqual(partial["pending"], 2)
        with self.assertRaises(ValueError):
            self.submit(decision())
        with patch("tuna_farm.index_engine.backtest", wraps=backtest) as replay:
            self.assertEqual(self.submit(sample)["scored"], 3)
            self.assertEqual(replay.call_count, 2)
        events = history(self.db, KIND)
        for event in ("started", "scored"):
            self.assertEqual([e["event"] for e in events].count(event), 3)

    def test_failed_design_and_future_data_are_auditable(self):
        invalid = request("empty") | {"methods": []}
        self.assertEqual(self.submit(invalid)["status"], "design_failed")
        self.assertEqual(history(self.db, KIND, "empty")[-1]["event"], "design_failed")
        sample = request()
        sample["periods"][-1]["available_at"] = close(TRAIN + 1)
        self.assertEqual(self.submit(sample)["failed"], 3)
        s = research(self.db, KIND)["test"]
        self.assertEqual(s["metrics"]["unique_scored"], 0)
        self.assertTrue(all("available_at" in t["reason"] for t in s["methods"].values()))
        with self.assertRaises(ValueError):
            self.submit(decision())

    def test_family_deduplicates_rules_and_blocks_incompatible_series(self):
        self.submit(request())
        alternative = request("repeat")
        alternative["idea"].update(idea_id="test", family_id="test")
        alternative["methods"][0]["method_id"] = "renamed"
        self.submit(alternative)
        self.submit(request("independent"))
        studies = research(self.db, KIND)
        m = studies["test"]["metrics"]
        self.assertEqual((m["attempted"], m["unique_scored"]), (6, 3))
        self.assertEqual(studies["independent"]["metrics"]["attempted"], 3)
        changed = request("other")
        changed["idea"].update(idea_id="test", family_id="other")
        with self.assertRaises(ValueError):
            self.submit(changed)
        changed["idea"].update(family_id="test", basis="incompatible")
        self.submit(changed)
        current = research(self.db, KIND)["test"]
        self.assertTrue(current["metrics"]["blocked"])
        self.assertFalse(current["statistics"]["metrics"]["blocked"])
        with self.assertRaises(ValueError):
            self.submit(decision())
        self.assertEqual(self.submit(decision(exp="independent"))["status"], "freeze")

    def test_independent_review_owner_checks_rejection_and_freeze(self):
        sample = request()
        self.submit(sample)
        review = {"action": "review", "experiment_id": "test", "reason": "독립 검토"}
        for actor in (OWNER, OWNER.upper()):
            with self.subTest(actor=actor), self.assertRaisesRegex(ValueError, "독립 검토"):
                self.submit(review, actor)
        self.assertEqual(self.submit(review, "reviewer")["status"], "review")
        with self.assertRaises(ValueError):
            self.submit(decision(), "reviewer")
        other = sample["methods"][1]["method_id"]
        rejection = decision("reject", method_id=other)
        self.assertEqual(self.submit(rejection)["status"], "rejected")
        self.assertTrue(self.submit(rejection)["replayed"])
        with self.assertRaises(ValueError):
            self.submit(decision(method_id=other))
        choice = decision() | {"request_id": "freeze-1"}
        self.submit(choice)
        self.assertTrue(self.submit(choice)["replayed"])
        with self.assertRaises(ValueError):
            self.submit(choice | {"reason": "changed"})
        with self.assertRaises(ValueError):
            self.submit(decision() | {"request_id": "freeze-2"})
        methods = research(self.db, KIND)["test"]["methods"]
        self.assertEqual(methods[other]["reason"], rejection["reason"])
        self.assertEqual([m for m, t in methods.items() if t["status"] == "scored"], [RULE])

    def test_oos_continues_training_then_forward_launches_once_and_resumes(self):
        sample = request()
        self.submit(sample)
        self.submit(decision())
        self.assertEqual(self.submit(sample_step("test", "forward", START, 1))["status"],
                         "forward_failed")
        self.assertEqual(self.submit(sample_step("test", "oos", TRAIN - 1, OOS))["status"],
                         "oos_failed")
        oos = sample_step("test", "oos", TRAIN, OOS)
        self.assertEqual(self.submit(oos)["status"], "oos")
        self.assertTrue(self.submit(oos)["replayed"])
        self.assertEqual(self.submit(sample_step("test", "oos", TRAIN, OOS + 1))["status"],
                         "oos_failed")
        first = sample_step("test", "forward", START, 2)
        self.assertEqual(self.submit(first)["status"], "forward")
        self.assertTrue(self.submit(first)["replayed"])
        for offset in (1, 3):
            invalid = sample_step("test", "forward", START + offset, 2)
            self.assertEqual(self.submit(invalid)["status"], "forward_failed")
        second = sample_step("test", "forward", START + 2, 2)
        self.assertEqual(self.submit(second)["status"], "forward")
        saved = research(self.db, KIND)["test"]
        method = saved["methods"][RULE]["method"]
        idea = sample["idea"] | {"as_of": second["as_of"]}
        batch = backtest(idea, method, sample["periods"] + oos["periods"])
        self.assertEqual(saved["oos"]["rows"], batch["rows"][TRAIN:])
        self.assertEqual(saved["oos"]["state"], batch["state"])
        paper = backtest(idea, method, first["periods"] + second["periods"])
        self.assertEqual(live_rows(saved), paper["rows"])
        self.assertEqual(saved["forward"][-1]["state"], paper["state"])
        self.assertEqual(saved["metrics"]["series_hash"], saved["freeze"]["metrics"]["series_hash"])
        self.assertEqual(len(saved["methods"][RULE]["excess"]), TRAIN)

    def test_assessment_with_no_launch_history_withholds_forecasts(self):
        self.prepare()
        result = sample_step("test", "forward", START, 5)
        self.submit(result)
        cutoff = result["as_of"]
        assess = {"experiment_id": "test", "action": "assess", "history": [],
                  "history_ref": "synthetic-empty", "market": market(cutoff), "as_of": cutoff}
        self.assertEqual(self.submit(assess | {"as_of": close(START)})["status"], "assess_failed")
        self.assertEqual(self.submit(assess)["status"], "assessment")
        decision = research(self.db, KIND)["test"]["assessment"]["decision"]
        self.assertEqual(decision["portfolio"]["observations"], 5)
        self.assertEqual(decision["review_status"], "pending")
        self.assertIsNone(decision["timing"])
        for scenario in decision["scenarios"]:
            self.assertIsNone(scenario["forecasts"]["12"]["target_probability"])

    def test_outcome_requires_saved_assessment_and_corresponding_etf_run(self):
        self.prepare()
        self.submit(sample_step("test", "forward", START, 5))
        launched, end = close(START + 5), close(START + 5 + 92)
        ref = self.submit({"experiment_id": "test", "action": "assess", "history": [],
                           "history_ref": "synthetic-empty", "market": market(launched),
                           "as_of": launched})["request_id"]
        shared = {"currency": "KRW", "benchmark_id": "DEMO-PARENT-TR"}
        interval = {"start_at": launched, "end_at": end, "available_at": end}
        report = analyze({
            "case_id": "case", "run_id": "post-launch",
            "context": {**shared, "as_of": end, "fund_id": "DEMO", "data_kind": KIND,
                        "owner": OWNER, "reviewer": "risk", "input_ref": "synthetic-v1",
                        "mandate": "equity", "strategy": "passive", "hedge_policy": "none"},
            "tracking": {**shared, "basis": "TR", "frequency": "quarterly", "periods_per_year": 4,
                         "source_ref": "synthetic-tracking", "nav_returns": [interval | {"return": .02}],
                         "index_returns": [interval | {"return": .01}]},
        })
        self.assertFalse(report["checks_failed"])
        register_run(self.db, report)
        register_run(self.db, report | {"run_id": "failed", "checks_failed": {"tracking": "missing data"}})
        actual = {"launch_id": "DEMO", "idea_id": "test", "currency": "KRW",
                  "launched_at": launched, "market": market(launched),
                  "outcomes": {"3": {"closed": False, "source": "synthetic-tracking",
                                    "available_at": end, "excess_return": .01}}}
        outcome = {"action": "outcome", "experiment_id": "test", "assessment_id": ref,
                   "as_of": end, "run_id": "post-launch", "actual": actual, "finding": "result",
                   "counterargument": "short sample", "next_check": "6 months"}
        late_launch = actual | {"launched_at": close(START + 100), "outcomes": {}}
        for change in ({"assessment_id": "other"}, {"actual": actual | {"launch_id": "other"}},
                       {"run_id": "failed"}, {"actual": late_launch, "as_of": close(START + 105)}):
            with self.subTest(change=change):
                self.assertEqual(self.submit(outcome | change)["status"], "outcome_failed")
        self.assertEqual(self.submit(outcome)["status"], "outcome")
        saved = research(self.db, KIND)["test"]["outcome"]
        self.assertEqual((saved["case_id"], saved["assessment_id"]), ("case", ref))
        observed = saved["comparison"]["results"]
        self.assertEqual(list(observed), ["3"])
        self.assertEqual(observed["3"]["actual"]["excess_return"], .01)
        self.assertEqual(observed["3"]["actual_minus_forecast"], {})

    def test_poll_isolates_bad_experiment_and_retries_in_order_without_input_writes(self):
        self.prepare("a")
        self.prepare("b")
        first = sample_step("a", "forward", START, 1)
        bad = first | {"as_of": close(START)}
        files = {
            "01.json": bad, "02.json": sample_step("a", "forward", START + 1, 1),
            "03.json": sample_step("b", "forward", START, 1),
        }
        for name, data in files.items():
            (self.inbox / name).write_text(json.dumps(data), encoding="utf8")
        seen = {}
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(poll(self.db, KIND, OWNER, self.inbox, seen), 1)
            self.assertEqual(list(seen), [self.inbox / "03.json"])
            for name, data in files.items():
                self.assertEqual((self.inbox / name).read_text(encoding="utf8"), json.dumps(data))
            (self.inbox / "01.json").write_text(json.dumps(first), encoding="utf8")
            self.assertEqual(poll(self.db, KIND, OWNER, self.inbox, seen), 0)
            before = history(self.db, KIND)
            self.assertEqual(poll(self.db, KIND, OWNER, self.inbox, {}), 0)
            self.assertEqual(before, history(self.db, KIND))
        studies = research(self.db, KIND)
        self.assertEqual(len(live_rows(studies["a"])), 2)
        self.assertEqual(len(live_rows(studies["b"])), 1)

    def test_poll_reports_invalid_ids_and_blocks_followups_after_wrong_action(self):
        self.prepare()
        files = [
            {"experiment_id": 42, "action": "forward"},
            {"experiment_id": "test", "action": "oos"},
            sample_step("test", "forward", START, 1),
        ]
        for i, data in enumerate(files):
            (self.inbox / f"{i}.json").write_text(json.dumps(data), encoding="utf8")
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(poll(self.db, KIND, OWNER, self.inbox, {}), 2)
        self.assertEqual(research(self.db, KIND)["test"]["forward"], [])

    def test_cli_import_export_and_single_pass_watch_exit_codes(self):
        def command(*args):
            out = StringIO()
            with redirect_stdout(out), redirect_stderr(StringIO()):
                status = main([*args, "--db", str(self.db), "--data-kind", KIND])
            return status, json.loads(out.getvalue()) if out.getvalue() else None

        path = self.db.with_suffix(".json")
        self.assertEqual(command("lab-log")[0], 1)
        path.write_text(json.dumps(request()), encoding="utf-8-sig")
        status, reply = command("lab", str(path), "--owner", OWNER)
        self.assertEqual((status, reply["status"]), (0, "completed"))
        self.assertEqual(command("lab-log", "--events", "--experiment-id", "test"),
                         (0, history(self.db, KIND)))
        self.assertEqual(command("lab-log")[1][0]["experiment_id"], "test")
        self.assertEqual(command("lab-watch", str(self.inbox), "--owner", OWNER)[0], 0)
        (self.inbox / "bad.json").write_text("invalid", encoding="utf8")
        self.assertEqual(command("lab-watch", str(self.inbox), "--owner", OWNER)[0], 2)
        self.assertEqual(command("lab-watch", str(self.inbox), "--owner", OWNER,
                                 "--interval", "-1")[0], 1)
        path.write_text(json.dumps(request("bad") | {"methods": []}), encoding="utf8")
        self.assertEqual(command("lab", str(path), "--owner", OWNER)[0], 2)

    def test_demo_resumes_after_training_and_repeated_seed_is_inert(self):
        def stop_before_freeze(path, kind, actor, data):
            if data["action"] == "freeze":
                raise KeyboardInterrupt
            return execute(path, kind, actor, data)

        args = ["lab-demo", "--db", str(self.db)]
        with (patch("tuna_farm.lab_commands.execute", side_effect=stop_before_freeze),
              self.assertRaises(KeyboardInterrupt)):
            main(args)
        self.assertEqual(history(self.db, KIND)[-1]["event"], "statistics")
        with redirect_stdout(StringIO()):
            self.assertEqual(main(args), 0)
            before = history(self.db, KIND)
            self.assertEqual(main(args), 0)
        self.assertEqual(before, history(self.db, KIND))
        for exp in ("sample-quality", "sample-value"):
            events = [e["event"] for e in before if e["experiment_id"] == exp]
            for action in ("statistics", "freeze", "oos", "forward", "assessment"):
                self.assertEqual(events.count(action), 1)


if __name__ == "__main__":
    unittest.main()
