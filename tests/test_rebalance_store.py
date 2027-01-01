"""Offline cohort and journal checks. All evidence, events and account records are fixtures."""

import io
import json
import sqlite3
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tuna_farm import journal
from tuna_farm import rebalance_store as store
from tuna_farm.__main__ import main
from tuna_farm.fund_monitor import _digest
from tuna_farm.rebalance_demo import demo_case

_PASSIVE, _ACTIVE = "0155M0", "0087F0"
_STAGES = ("forecast", "announcement", "implementation", "post")


def _evidence(ticker):
    fund = {"fund_id": ticker, "isin": "TEST-" + ticker, "fund_name": "가상 " + ticker,
            "strategy": "active" if ticker == _ACTIVE else "passive", "currency": "KRW",
            "benchmark_id": "INDEX-" + ticker, "data_kind": "historical", "retrospective_only": True,
            "windows": [], "run_id": "test-ace", "ace_sha256": "e" * 64, "market_audit": "test-audit",
            "ace_as_of": "2021-01-01T00:00:00Z", "snapshot_date": "2020-12-30"}
    return {**fund, "evidence_sha256": _digest(fund)}


def _case(fund, count=4, *, private=False):
    data = demo_case(fund)
    data["runs"] = data["runs"][:count]
    if private:
        # Exercise the historical import path with generated dates safely in the past.
        data = json.loads(json.dumps(data).replace("2026-10-", "2020-10-"))
        data["data_kind"] = "historical"
        for run in data["runs"]:
            run["context"]["data_kind"] = "historical"
    return data


class RebalanceStoreTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.home, self.desk = root / "pilot", root / "private"
        self.enterContext(patch.object(store, "HOME", self.home))
        self.public = {ticker: _evidence(ticker) for ticker in (_PASSIVE, _ACTIVE)}
        self.passive, self.active = self.public.values()

    def test_missing_stage_and_malformed_note(self):
        for changes in ({"runs": []}, {"note": None}, {"note": {"kind": "note"}}):
            with self.assertRaises(ValueError):
                store.register(self.home, self.public, [{**_case(self.active), **changes}], local=True)

    def test_private_cli_and_journal_use_the_same_case(self):
        store.register(self.home, self.public, [_case(self.active)], local=True)
        path = self.home.parent / "input.json"
        cmd = ["rebalance", "import", str(path), "--pilot", str(self.home), "--out", str(self.desk)]
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            for count in (1, 2, 3, 4):
                case = _case(self.active, count, private=True)
                path.write_text(json.dumps(case, ensure_ascii=False), encoding="utf-8-sig")
                self.assertEqual(main(cmd), 0)
            reg = store.Registry(self.desk)
            self.assertEqual(reg.stage(_ACTIVE, "post")["case_id"], case["case_id"])
            path.write_text(json.dumps({"kind": "review", "id": "verify-one", "owner": "test-independent",
                                        "target_id": case["note"]["id"], "outcome": "unresolved",
                                        "comment": "Check the original forecast."}), encoding="utf-8")
            self.assertEqual(main(["record", str(path), "--db", str(reg.path)]), 0)
            self.assertEqual(reg.stage(_ACTIVE, "post")["reviews"][0]["id"], "verify-one")
            path.write_text(json.dumps(_case(self.active)), encoding="utf-8")
            self.assertEqual(main(cmd), 1)
            self.assertEqual(len(journal.records(reg.path, kind="run")), 4)

    def test_repeated_import_keeps_one_version_and_one_note_per_fund(self):
        cases = [_case(fund) for fund in self.public.values()]
        self.assertEqual(store.register(self.home, self.public, cases, local=True), 2)
        pilot = store.Registry(self.home, public_only=True)
        before = journal.records(pilot.path)
        self.assertEqual(store.register(self.home, self.public, deepcopy(cases), local=True), 0)
        self.assertEqual(before, journal.records(pilot.path))
        self.assertEqual(len(journal.records(pilot.path, kind="run")), 8)
        self.assertEqual(len(journal.records(pilot.path, kind="note")), 2)
        with closing(sqlite3.connect(pilot.uri, uri=True)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM replays").fetchone()[0], 2)
        for case in cases:
            ticker = case["fund_id"]
            self.assertEqual(pilot.evidence(ticker), self.public[ticker])
            last = pilot.stage(ticker, "post")
            self.assertEqual(last["strategy"], case["strategy"])
            self.assertEqual([n["id"] for n in last["notes"]], [case["note"]["id"]])
            self.assertEqual([r["stage"] for r in last["timeline"]], list(_STAGES))
        with self.assertRaises(ValueError):
            pilot.stage("unknown", "forecast")

    def test_private_incremental_replay_preserves_each_frozen_stage(self):
        stages = {}
        for count, phase in enumerate(_STAGES, 1):
            case = _case(self.active, count, private=True)
            self.assertEqual(store.register(self.desk, self.public, [case], local=False), 1)
            self.assertEqual(store.register(self.desk, self.public, [case], local=False), 0)
            desk = store.Registry(self.desk)
            self.assertEqual(desk.scope, "historical")
            for name, saved in stages.items():
                self.assertEqual(desk.stage(_ACTIVE, name), saved)
            view = stages[phase] = desk.stage(_ACTIVE, phase)
            self.assertEqual(len(view["timeline"]), count)
            self.assertEqual(view["run_id"], case["runs"][-1]["run_id"])
            self.assertEqual(len(journal.records(desk.path, kind="run")), count)
            self.assertEqual(len(view["notes"]), 1)
            for later in _STAGES[count:]:
                with self.assertRaises(ValueError):
                    desk.stage(_ACTIVE, later)
        self.assertEqual(set(stages["forecast"]["result"]["index"]["sources"]), {"prior_drifted", "forecast"})
        self.assertNotIn("corrected", stages["announcement"]["result"]["index"]["sources"])
        self.assertNotIn("tracking", stages["implementation"]["result"])
        self.assertIn("tracking", stages["post"]["result"])
        with closing(sqlite3.connect(desk.uri, uri=True)) as db:
            versions = db.execute("SELECT id FROM replays ORDER BY rowid").fetchall()
        self.assertEqual(versions, [(s["run_id"],) for s in stages.values()])

    def test_frozen_case_rejects_rewritten_inputs_notes_evidence_and_truncation(self):
        first = _case(self.passive, 2)
        store.register(self.home, self.public, [first], local=True)
        pilot = store.Registry(self.home)
        saved = pilot.stage(_PASSIVE, "announcement")
        rerun = _case(self.passive)
        rerun["runs"][0]["context"]["input_ref"] = "different-opening-input"
        revised = _case(self.passive)
        revised["note"]["hypothesis"] = "Different manager explanation"
        other = deepcopy(self.public)
        fund = other[_PASSIVE]
        fund["run_id"] = "different-capture"
        fund["evidence_sha256"] = _digest({k: v for k, v in fund.items() if k != "evidence_sha256"})
        for data, case in ((self.public, rerun), (self.public, revised), (self.public, _case(self.passive, 1)),
                           (other, _case(self.passive))):
            with self.assertRaisesRegex(ValueError, "Frozen"):
                store.register(self.home, data, [case], local=True)
            self.assertEqual(pilot.stage(_PASSIVE, "announcement"), saved)
            with self.assertRaises(ValueError):
                pilot.stage(_PASSIVE, "implementation")

    def test_second_fund_journal_failure_rolls_back_whole_cohort(self):
        store.register(self.home, self.public, [_case(self.passive, 1)], local=True)
        pilot = store.Registry(self.home)
        saved = journal.records(pilot.path)
        bad = _case(self.active)
        bad["note"]["source_refs"] = ["not-in-this-run"]
        with self.assertRaisesRegex(ValueError, "cite sources"):
            store.register(self.home, self.public, [_case(self.passive), bad], local=True)
        self.assertEqual(journal.records(pilot.path), saved)
        self.assertEqual(store.Registry(self.home).tickers, [_PASSIVE])
        with self.assertRaises(ValueError):
            pilot.stage(_PASSIVE, "post")
        self.assertEqual(store.register(self.home, self.public, [_case(self.passive), _case(self.active)], local=True), 2)

    def test_notes_and_independent_reviews_are_separate_from_frozen_results(self):
        case = _case(self.active)
        store.register(self.home, self.public, [case], local=True)
        pilot = store.Registry(self.home)
        before = pilot.stage(_ACTIVE, "forecast")
        note = case["note"]
        review = {"id": "review-1", "kind": "review", "target_id": note["id"], "owner": "other-reviewer",
                  "outcome": "revise", "comment": "Check the opening evidence"}
        with self.assertRaisesRegex(ValueError, "independent"):
            journal.record(pilot.path, {**review, "owner": " " + note["owner"].upper() + " "})
        self.assertTrue(journal.record(pilot.path, review))
        self.assertFalse(journal.record(pilot.path, review))
        last = case["runs"][-1]
        followup = {**note, "id": "new-note", "run_id": last["run_id"], "finding": "Examine simulated fills",
                    "source_refs": [last["context"]["input_ref"]]}
        journal.record(pilot.path, followup)
        for key, target in (("review-2", followup["id"]), ("review-3", last["run_id"])):
            journal.record(pilot.path, {**review, "id": key, "target_id": target})
        self.assertEqual(store.register(self.home, self.public, [case], local=True), 0)
        early = pilot.stage(_ACTIVE, "forecast")
        self.assertEqual(early["result"], before["result"])
        self.assertEqual(early["notes"], before["notes"])
        self.assertEqual([r["id"] for r in early["reviews"]], ["review-1"])
        post = pilot.stage(_ACTIVE, "post")
        self.assertEqual([n["id"] for n in post["notes"]], [note["id"], followup["id"]])
        self.assertEqual([r["id"] for r in post["reviews"]], ["review-1", "review-2", "review-3"])

    def test_public_and_private_scopes_cannot_mix(self):
        public = _case(self.passive, 1)
        private = _case(self.active, 1, private=True)
        for dest, case, local in ((self.home, private, True), (self.desk, public, False),
                                  (self.home / "child", private, False)):
            with self.assertRaises(ValueError):
                store.register(dest, self.public, [case], local=local)
        store.register(self.desk, self.public, [private], local=False)
        with self.assertRaises(ValueError):
            store.Registry(self.desk, public_only=True)
        with self.assertRaises(ValueError):
            store.register(self.desk, self.public, [public], local=True)
        self.assertEqual(store.Registry(self.desk).tickers, [_ACTIVE])
        for change in ({"fund_id": _ACTIVE}, {"data_kind": "synthetic"}, {"retrospective_only": False}):
            with self.assertRaises(ValueError):
                store.register(self.home, {_PASSIVE: {**self.passive, **change}}, [public], local=True)

    def test_manager_only_monitor_supplies_no_event_timing_or_index_target(self):
        case = _case(self.active, 1, private=True)
        case.pop("note")
        run, = case["runs"]
        run.pop("index")
        run["run_id"] = "manager-monitor"
        ctx = run["context"]
        ctx["phase"] = "monitor"
        ctx.pop("announcement_at")
        ctx.pop("effective_at")
        store.register(self.desk, self.public, [case], local=False)
        desk = store.Registry(self.desk)
        data = desk.stage(_ACTIVE, "monitor")
        self.assertIsNone(data["timeline"][0]["index_target"])
        self.assertIsNone(data["timeline"][0]["turnover"])
        self.assertFalse({"announcement_at", "effective_at"} & data["result"]["context"].keys())
        self.assertAlmostEqual(data["result"]["portfolio"]["summary"]["target_turnover"], .19)
        with self.assertRaises(ValueError):
            desk.stage(_ACTIVE, "forecast")

    def test_no_late_evidence_or_misplaced_note_at_first_import(self):
        late = _case(self.passive)
        late["runs"][0]["index"]["announced"] = late["runs"][1]["index"]["announced"]
        wrong = _case(self.passive)
        wrong["note"]["run_id"] = wrong["runs"][1]["run_id"]
        for cases in ([], [late], [wrong], [_case(self.active), _case(self.active)]):
            with self.assertRaises(ValueError):
                store.register(self.home, self.public, cases, local=True)
        self.assertFalse(self.home.exists())

    def test_damaged_latest_payload_prevents_read_and_extension(self):
        case = _case(self.passive, 1)
        store.register(self.home, self.public, [case], local=True)
        pilot = store.Registry(self.home)
        for payload in ('{"case":', '{"case":{}}'):
            with closing(sqlite3.connect(pilot.path)) as db, db:
                db.execute("UPDATE replays SET payload=?", (payload,))
            with self.assertRaises(ValueError):
                pilot.evidence(_PASSIVE)
            with self.assertRaises(ValueError):
                pilot.stage(_PASSIVE, "forecast")
            with self.assertRaises(ValueError):
                store.register(self.home, self.public, [_case(self.passive, 2)], local=True)
        self.assertEqual(len(journal.records(pilot.path, kind="run")), 1)
