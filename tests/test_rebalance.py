import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from tuna_farm.__main__ import main
from tuna_farm.analysis import analyze
from tuna_farm.journal import record, record_openbb, records, register_run
from tuna_farm.report import render


def example(name):
    path = Path(__file__).resolve().parents[1] / "examples" / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


class RebalanceTests(unittest.TestCase):
    def setUp(self):
        self.data = example("rebalance")

    def test_demo_reconciles(self):
        result = analyze(self.data)
        self.assertFalse(result["warnings"] or result["checks_failed"])
        self.assertAlmostEqual(result["index"]["one_way_turnover"], 0.45)
        self.assertEqual([r["action"] for r in result["index"]["rows"]],
                         ["reweight", "deletion", "addition"])
        market = result["market"]
        self.assertEqual(market["summary"]["covered_weight"], 1)
        self.assertAlmostEqual(market["rows"][2]["days_to_trade_change"], 1)
        self.assertAlmostEqual(market["summary"]["stress_max_days_to_trade"], 3)
        costs = result["execution"]["totals"]
        self.assertEqual(costs["estimated_cost"], 90_000)
        self.assertEqual(costs["realized_cost"], 48_000)
        self.assertEqual(costs["cost_variance_nav_bps"], -4.2)
        self.assertEqual(costs["reconciliation_residual"], 0)
        self.assertAlmostEqual(result["tracking"]["difference_bps"], -5.0116)
        self.assertAlmostEqual(result["tracking"]["annual_error_bps"], 126 ** 0.5)
        self.assertIn("합성 예시", render(result))

    def test_no_backdating(self):
        self.data["context"]["phase"] = "forecast"
        with self.assertRaises(ValueError):
            analyze(self.data)
        self.data["context"]["as_of"] = "2026-12-03T16:00:00+09:00"
        with self.assertRaises(ValueError):
            analyze(self.data)
        self.data["context"].update(phase="announcement", as_of="2026-12-04T16:00:00+09:00")
        index = self.data["index"]
        index["prior_drifted"]["available_at"] = index["forecast"]["available_at"]
        index["effective"]["available_at"] = index["announced"]["available_at"]
        result = analyze(self.data)
        self.assertEqual(result["index"]["target"], "announced")
        self.assertNotIn("corrected", result["index"]["sources"])
        self.assertNotIn("effective", result["index"]["sources"])
        self.assertEqual(set(result["checks_failed"]), {"execution", "market", "tracking"})

    def test_bad_index_preserves_independent_sections(self):
        index = self.data["index"]
        del index["effective"]["weights"]["BBB"]  # even though remaining weights sum to 1
        result = analyze(self.data)
        self.assertEqual(set(result["checks_failed"]), {"index"})
        self.assertIn("판단 보류", render(result))
        self.assertIn("execution", result)
        self.assertNotIn("index", result)

    def test_evidence_allows_only_dated_references(self):
        ctx = self.data["context"]
        source = {"source_ref": "notice", "observed_at": ctx["effective_at"],
                  "available_at": ctx["as_of"]}
        ctx["evidence"] = [source]
        self.assertFalse(analyze(self.data)["checks_failed"])
        source["payload"] = "do not write raw material to the result"
        with self.assertRaises(ValueError):
            analyze(self.data)
        del source["payload"]
        source["available_at"] = "2026-12-16T00:00:00Z"
        with self.assertRaises(ValueError):
            analyze(self.data)

    def test_contradictory_sources(self):
        self.data["index"]["corrected"]["available_at"] = "2026-12-01T10:00:00Z"
        self.data["execution"]["estimate_frozen_at"] = "2026-12-11T15:00:00+09:00"
        self.data["tracking"]["benchmark_id"] = "wrong-variant"
        result = analyze(self.data)
        self.assertEqual(set(result["checks_failed"]), {"index", "tracking", "execution"})
        self.assertIn("market", result)

    def test_tracking_alignment_and_single_observation(self):
        tracking = self.data["tracking"]
        tracking["index_returns"][1]["start_at"] = "2026-12-11T15:31:00+09:00"
        self.assertIn("tracking", analyze(self.data)["checks_failed"])
        tracking["nav_returns"].pop()
        tracking["index_returns"].pop()
        result = analyze(self.data)
        self.assertAlmostEqual(result["tracking"]["difference_bps"], -2)
        self.assertIsNone(result["tracking"]["annual_error_bps"])
        self.assertTrue(result["warnings"])

    def test_cli_immutable_runs_and_failures(self):
        with TemporaryDirectory() as folder, redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            workspace = Path(folder)
            source = workspace / "event.json"
            args = ["analyze", str(source), "--out", folder, "--db", str(workspace / "test.db")]
            source.write_text(json.dumps(self.data))
            self.assertEqual(main(args), 0)
            self.assertEqual(main(args), 0)
            self.data["market"]["basket"][0]["weight"] = 0.9
            source.write_text(json.dumps(self.data))
            self.assertEqual(main(args), 1)
            self.data["run_id"] = "revision"
            source.write_text(json.dumps(self.data))
            self.assertEqual(main(args), 2)
            output = (workspace / "revision" / "review.md").read_text(encoding="utf-8")
            self.assertIn("검증 실패", output)
            self.assertIn("체결 비용 평가", output)
            source.write_text('{"run_id":1,"run_id":2}')
            self.assertEqual(main(args), 1)


class JournalTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "log.sqlite"
        self.result = analyze(example("rebalance"))
        register_run(self.db, self.result)
        record(self.db, example("resource"))

    def test_catalog_note_and_independent_review(self):
        self.assertTrue(record(self.db, example("note")))
        self.assertFalse(record(self.db, example("note")))
        self.assertTrue(record(self.db, example("review")))
        case = records(self.db, case_id="DEMO-202612")
        self.assertEqual([r["kind"] for r in case], ["run", "note", "review"])
        resources = records(self.db, owner="demo-pm", kind="resource")
        self.assertEqual(case[1]["resource_ids"], [resources[0]["id"]])
        with self.assertRaises(ValueError):
            record(self.db, example("note") | {"finding": "overwrite"})
        for owner in ("demo-pm", "demo-pm ", " DEMO-PM"):
            with self.subTest(owner=owner), self.assertRaisesRegex(ValueError, "independent reviewer"):
                record(self.db, example("review") | {"id": "other", "owner": owner})
        self.assertEqual(len(records(self.db, kind="review")), 1)

    def test_case_export_checks_run_identity_and_retains_history(self):
        record(self.db, example("note"))
        record(self.db, example("review"))
        base = self.db.parent
        folder = base / self.result["run_id"]
        folder.mkdir()
        report = folder / "result.json"
        report.write_text(json.dumps(self.result))
        target = base / "summary.md"
        args = ["case", self.result["case_id"], "--db", str(self.db),
                "--reports", str(base), "--out", str(target)]
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(main(args), 0)
            content = target.read_text(encoding="utf-8")
            for expected in ("-4.20 bp", "demo-liquidity-v1", "다른 설명", "판단 보류"):
                self.assertIn(expected, content)
            report.write_text(json.dumps(self.result | {"case_id": "other-case"}))
            self.assertEqual(main(args), 1)
            self.assertEqual(content, target.read_text(encoding="utf-8"))

    def test_missing_refs_wrong_case_and_unknown_fields(self):
        for extra in ({"source_refs": ["unseen"]}, {"resource_ids": ["missing"]},
                      {"messages": []}, {"run_id": "wrong"}, {"case_id": "foreign"}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                record(self.db, example("note") | extra)
        self.result["run_id"] = "different-event"
        self.result["context"]["effective_at"] = "2026-12-12T15:30:00+09:00"
        with self.assertRaises(ValueError):
            register_run(self.db, self.result)
        self.assertFalse(records(self.db, kind="note"))

    def test_openbb_final_turn_with_trading_r1_evidence(self):
        draft = example("note")
        text = {k: draft[k] for k in ("finding", "hypothesis", "counterargument",
                                      "next_check", "source_refs")}
        message = {"type": "message", "role": "assistant",
                   "content": [{"type": "output_text", "text": json.dumps(text)}]}
        args = {
            "request": {"messages": [{"role": "human", "content": "private input"}]},
            "response": {"output": [message], "status": "completed", "model": "fixture",
                         "id": "resp-test", "instructions": "private instructions"},
            "trading_r1": {"session_id": "sample", "id": "e2", "inputs": ["e1"],
                           "tool": "quote", "recorded_at": "2026-12-15T00:00:00Z",
                           "args": {"raw": "private data"}, "output": "private tool"},
            "note_id": "agent-note", "run_id": draft["run_id"], "owner": draft["owner"],
            "prompt_version": "v1", "turn_id": "test-1",
        }
        self.assertTrue(record_openbb(self.db, **args))
        self.assertFalse(record_openbb(self.db, **args))
        args["note_id"] = "different"
        with self.assertRaises(ValueError):
            record_openbb(self.db, **args)
        notes = records(self.db, kind="note")
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["trading_r1"]["inputs"], ["e1"])
        self.assertNotIn("private", json.dumps(notes))
