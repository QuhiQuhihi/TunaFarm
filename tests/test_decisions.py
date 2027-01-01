"""Decision history is independent of the active FINOS connection and its filters."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tuna_farm import decisions, journal


def _run(key, case="event", phase="forecast", fund="P", as_of="2026-11-02T17:00:00+09:00"):
    context = {
        "fund_id": fund, "strategy": "active" if fund == "A" else "passive",
        "owner": "analyst", "reviewer": "reviewer", "benchmark_id": "index-" + fund,
        "phase": phase, "currency": "KRW", "data_kind": "synthetic", "as_of": as_of,
        "input_ref": key + "-input", "evidence": [{"source_ref": key + "-source"}],
    }
    if phase != "monitor":
        context["effective_at"] = "2026-11-05T15:30:00+09:00"
    return {"case_id": case, "run_id": key, "context": context, "input_sha256": key + "-hash",
            "version": "test", "warnings": [], "checks_failed": []}


def _decision(run="early"):
    return {"action": "decision", "run_id": run, "source_refs": run + "-source", "choice": "보류",
            "finding": "자료 확인", "hypothesis": "수주 회복 가능성", "counterargument": "계약 지연",
            "next_check": "분기 실적 확인", "save_record": True}


def _review(key, run="early"):
    return {"action": "review", "target_id": key, "run_id": run, "verdict": "revise", "comment": "근거 추가"}


def _outcome(key, run="late"):
    return {"action": "outcome", "target_id": key, "run_id": run, "source_refs": [run + "-source"],
            "comment": "추가 매수 미체결"}


class DecisionHistoryTests(unittest.TestCase):
    def setUp(self):
        self.db = Path(self.enterContext(TemporaryDirectory())) / "research.sqlite"
        self.later = "2026-11-02T09:00:00+00:00"
        for run in (_run("early"), _run("late", phase="post", as_of=self.later),
                    _run("monitor", "daily", "monitor"), _run("active", "active-case", "monitor", "A"),
                    _run("updated", "active-case", "monitor", "A", self.later)):
            journal.register_run(self.db, run)
        journal.record(self.db, {"kind": "resource", "id": "method-v3", "owner": "pm", "category": "skill",
                                 "title": "거래량 점검", "version": "3", "location_ref": "restricted",
                                 "scope": "team"})

    def save(self, data, owner="pm", fund="P", run=None):
        return decisions.submit(self.db, owner, data, fund_id=fund, run_id=run or data["run_id"])

    def test_bad_form_names_the_field_without_echoing_internal_ids(self):
        for data, label in (({**_decision(), "finding": ""}, "확인한 사실"),
                            ({**_decision(), "resource_ids": ["private-missing"]}, "자료 ID"),
                            (_review("private-missing"), "판단 ID"), (_outcome("private invalid"), "판단 ID")):
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, label) as error:
                self.save(data)
            self.assertNotIn("private", str(error.exception))
        self.assertFalse(decisions.history(self.db, "P"))

    def test_finos_blanks_and_idempotent_retry_preserve_versions_and_source(self):
        form = {**_decision(), "fund_id": "P", "verdict": None, "comment": "  ", "target_id": "",
                "resource_ids": "method-v3", "source_refs": ["early-source", "early-input", "early-source"]}
        before = deepcopy(form)
        entry = self.save(form)
        self.assertEqual(form, before)
        retry = self.save({**_decision(), "source_refs": ["early-input", "early-source"], "resource_ids": ["method-v3"]})
        self.assertEqual(retry["id"], entry["id"])
        self.assertTrue(entry["added"])
        self.assertFalse(retry["added"])
        revision = self.save({**form, "choice": "소액 시험"})
        self.assertNotEqual(revision["id"], entry["id"])
        first, second = decisions.history(Path(str(self.db)), "P")
        self.assertEqual([first["choice"], second["choice"]], ["보류", "소액 시험"])
        self.assertEqual(first["source_refs"], ["early-input", "early-source"])
        self.assertEqual(first["resources"], [{"category": "skill", "title": "거래량 점검",
                                               "id": "method-v3", "version": "3"}])
        self.assertNotIn("restricted", str(first))
        self.assertEqual(first["input_sha256"], "early-hash")
        self.assertEqual(first["as_of"], "2026-11-02T17:00:00+09:00")
        self.assertNotEqual(first["as_of"], first["recorded_at"])
        self.assertEqual(decisions.history(self.db, "P", query="거래량"), [first, second])

    def test_only_current_fund_case_and_at_most_selected_run_are_visible(self):
        key = self.save(_decision())["id"]
        self.save(_decision("late"))
        self.save(_decision("monitor"))
        self.save(_decision("active"), fund="A")
        self.save({**_review(key), "source_refs": [], "resource_ids": None}, owner="qa")
        self.save({**_review(key, "late"), "verdict": "checked", "comment": "사후 확인"}, owner="qa")
        self.save(_outcome(key))
        branch, = decisions.history(self.db, "P", run_id="early")
        self.assertEqual([r["verdict"] for r in branch["reviews"]], ["revise"])
        self.assertEqual(branch["outcomes"], [])
        self.assertFalse(decisions.history(self.db, "P", run_id="early", query="미체결"))
        self.assertFalse(decisions.history(self.db, "P", run_id="early", query="사후 확인"))
        post, other = decisions.history(self.db, "P", run_id="late")
        self.assertEqual([r["verdict"] for r in post["reviews"]], ["revise", "checked"])
        self.assertEqual(post["outcomes"][0]["source_refs"], ["late-source"])
        self.assertEqual(post["outcomes"][0]["as_of"], self.later)
        self.assertEqual(other["reviews"], [])
        self.assertEqual(other["outcomes"], [])
        self.assertEqual(len(decisions.history(self.db, "P")), 3)
        self.assertEqual(len(decisions.history(self.db, "A")), 1)
        with self.assertRaises(ValueError):
            decisions.history(self.db, "A", run_id="early")

    def test_active_monitor_outcome_and_owner_filter(self):
        key = self.save(_decision("active"), fund="A")["id"]
        self.save(_decision("active"), owner="other", fund="A")
        self.save(_review(key, "updated"), owner="qa", fund="A")
        result = self.save(_outcome(key, "updated"), fund="A")
        self.assertFalse(self.save(_outcome(key, "updated"), fund="A")["added"])
        early, = decisions.history(self.db, "A", run_id="active", owner="pm")
        self.assertEqual(early["strategy"], "active")
        self.assertEqual(early["outcomes"], [])
        final, = decisions.history(self.db, "A", run_id="updated", owner="PM", query="미체결")
        self.assertEqual(final["reviews"][0]["owner"], "qa")
        self.assertEqual(final["outcomes"][0]["id"], result["id"])
        self.assertEqual(final["phase"], "monitor")
        self.assertFalse(decisions.history(self.db, "A", owner="qa"))

    def test_independent_recording_cutoff_excludes_retrospective_comments(self):
        with patch("tuna_farm.journal.datetime") as clock:
            clock.now.return_value = datetime.fromisoformat("2026-12-04T00:00:00+00:00")
            key = self.save(_decision())["id"]
            clock.now.return_value = datetime.fromisoformat("2026-12-05T00:00:00+00:00")
            self.save(_review(key), owner="qa")
            self.save(_outcome(key))
        self.assertFalse(decisions.history(self.db, "P", recorded_before="2026-12-03T23:59:59Z"))
        saved, = decisions.history(self.db, "P", recorded_before="2026-12-04T09:00:00+09:00")
        self.assertEqual((saved["reviews"], saved["outcomes"]), ([], []))
        self.assertTrue(decisions.history(self.db, "P", recorded_before="2026-12-05T00:00:00Z")[0]["reviews"])
        with self.assertRaises(ValueError):
            decisions.history(self.db, "P", recorded_before="2026-12-05T09:00:00")

    def test_cross_case_self_review_wrong_run_and_unregistered_evidence_never_write(self):
        key = self.save(_decision())["id"]
        late = self.save(_decision("late"))["id"]
        baseline = journal.records(self.db)
        for attempt, author in [
            (_review(key), "PM"), (_review(key, "monitor"), "qa"), (_review(late), "qa"),
            (_outcome(late, "early"), "pm"), (_outcome(key, "monitor"), "pm"),
            ({**_review(key), "verdict": "approved"}, "qa"), (_review("early"), "qa"),
            ({**_outcome(key), "source_refs": "early-source"}, "pm"),
        ]:
            with self.subTest(attempt=attempt), self.assertRaises(ValueError):
                self.save(attempt, owner=author)
        with self.assertRaises(ValueError):
            self.save(_review(key, "active"), owner="qa", fund="A")
        with self.assertRaises(ValueError):
            self.save(_decision(), fund="A")
        with self.assertRaises(ValueError):
            self.save(_decision(), run="late")
        self.assertEqual(journal.records(self.db), baseline)

    def test_untrusted_payload_fields_and_failed_runs(self):
        journal.register_run(self.db, {**_run("failed"), "checks_failed": ["tracking"]})
        for change in ({"fund_id": "A"}, {"owner": "someone"}, {"case_id": "daily"}, {"id": "chosen"},
                       {"recorded_at": self.later}, {"source_refs": [None]}, {"source_refs": "late-source"},
                       {"source_refs": []}, {"resource_ids": "early"}, {"resource_ids": "missing"},
                       {"verdict": "checked"}, {"action": "authorize"}, {"choice": "  "}, {"save_record": 1},
                       {"finding": "a" * 4097}, {"next_check": "bad\0data"}):
            with self.subTest(fields=list(change)), self.assertRaises(ValueError):
                self.save({**_decision(), **change})
        with self.assertRaises(ValueError):
            self.save(_decision("failed"))
        self.assertEqual(decisions.history(self.db, "P"), [])

    def test_parallel_retries_are_one_record_per_manager(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            attempts = list(pool.map(lambda owner: self.save(_decision(), owner), ("pm", "qa", "pm", "qa")))
        self.assertEqual(sum(r["added"] for r in attempts), 2)
        self.assertEqual({r["owner"] for r in decisions.history(self.db, "P")}, {"pm", "qa"})

    def test_transaction_rollback_removes_links_and_parent(self):
        with self.assertRaisesRegex(ValueError, "independent"), journal.transaction(self.db) as db:
            key = decisions.submit(db, "pm", _decision(), fund_id="P", run_id="early")["id"]
            decisions.submit(db, "qa", _review(key), fund_id="P", run_id="early")
            raise ValueError("independent import failed")
        self.assertEqual(decisions.history(self.db, "P"), [])
