"""Synthetic local Trading-R1 v0.1.3 session records, no upstream process."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tuna_farm.trading_r1 import read_evidence, read_note

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "trading-r1"


class TradingR1SessionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "picked.jsonl"
        text = (EXAMPLE / "desk-review.jsonl").read_text(encoding="utf-8")
        self.events = [json.loads(line) for line in text.splitlines()]
        self.artifact = self.events[3]
        self.record = json.loads(self.artifact["data"]["content"])
        self.end = self.events[-1]
        self.answer = json.loads(self.end["data"]["trajectory"]["text"])

    def write(self, events):
        rows = [json.dumps(dict(row, seq=i, id=f"e{i}"), ensure_ascii=False)
                for i, row in enumerate(events)]
        self.path.write_text("\n".join(rows) + "\n", encoding="utf-8")

    def test_selected_demo_round_trip(self):
        self.assertEqual(read_note(EXAMPLE, "desk-review", "t1"), self.answer)
        self.assertEqual(self.answer["fund_id"], "KR-A100")
        self.assertEqual(self.answer["run_id"], "demo-active-v1")
        self.assertEqual(self.answer["source_refs"], ["active-attribution-v1"])
        ref = read_evidence(EXAMPLE, "desk-review", "e1", turn_id="t1")
        self.assertEqual(ref, {
            "session_id": "desk-review", "id": "e1", "tool": "calc",
            "inputs": [], "run": "ac71ae01", "recorded_at": "2026-12-15T09:05:03+00:00",
        })
        for key, turn in (("e3", "t1"), ("e1", "t2"), ("e1", 1), ("#1", "t1")):
            with self.subTest(key=key, turn=turn), self.assertRaises(ValueError):
                read_evidence(EXAMPLE, "desk-review", key, turn_id=turn)

    def test_split_evidence_selects_only_metadata_and_never_writes(self):
        self.record.update(payload={"private": "a" * 270000}, output="not for import")
        full = json.dumps(self.record)
        a, b = self.chunks(full)
        self.write(self.events[:3] + [a, b] + self.events[4:])
        before = self.path.read_bytes()
        ref = read_evidence(self.root, "picked", "e1")
        self.assertNotIn("private", json.dumps(ref))
        self.assertNotIn("not for import", json.dumps(ref))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def chunks(self, full, kind="evidence", key="e1"):
        split = min(len(full) // 2, 256 * 1024)
        return [dict(self.artifact, data=dict(self.artifact["data"], kind=kind, artifact_id=key,
                                             content=piece, part=i, parts=2))
                for i, piece in enumerate((full[:split], full[split:]))]

    def test_incomplete_conflicting_or_misbound_evidence_fails(self):
        a, b = self.chunks(json.dumps(self.record))
        for parts in ([a], [a, a, b], [a, dict(b, run="other")], [a, dict(b, turn="t2")],
                      [dict(a, data=dict(a["data"], part=False)), b],
                      [a, dict(b, data=dict(b["data"], parts=3))]):
            self.write(self.events[:3] + parts)
            with self.assertRaises(ValueError):
                read_evidence(self.root, "picked", "e1")
        for changes in ({"id": "e2"}, {"inputs": ["e2"]}, {"run": "other"},
                        {"recorded_at": "private"}, {"tool": "untrusted text"}):
            self.artifact["data"]["content"] = json.dumps(self.record | changes)
            self.write(self.events)
            with self.subTest(changes=changes), self.assertRaises(ValueError) as raised:
                read_evidence(self.root, "picked", "e1")
            self.assertNotIn("private", str(raised.exception))

    def test_spilled_turn_is_bound_to_its_parts(self):
        spill = self.chunks(json.dumps(self.end["data"]), "spill", "spill-e5")
        stub = dict(self.end, data={"spilled": True, "artifact": "spill-e5"})
        self.write(self.events[:-1] + spill + [stub])
        self.assertEqual(read_note(self.root, "picked", "t1"), self.answer)
        for parts in ([], spill[:1], spill + spill):
            self.write(self.events[:-1] + parts + [stub])
            with self.assertRaises(ValueError):
                read_note(self.root, "picked", "t1")

    def test_only_the_named_completed_turn_can_supply_the_note(self):
        other = dict(self.end, turn="t2", data=dict(self.end["data"], status="failed"))
        self.write(self.events + [other])
        self.assertEqual(read_note(self.root, "picked", "t1"), self.answer)
        for turn in ("t2", "t3", "t0", "t01", "t1.jsonl", 1):
            with self.subTest(turn=turn), self.assertRaises(ValueError):
                read_note(self.root, "picked", turn)
        self.write(self.events + [self.end])
        with self.assertRaises(ValueError):
            read_note(self.root, "picked", "t1")
        self.end["data"]["termination"] = "length"
        self.write(self.events)
        with self.assertRaises(ValueError):
            read_note(self.root, "picked", "t1")

    def test_no_transcript_fallback_or_added_model_authority(self):
        for text in (
            None, "Simple prose", "{}", json.dumps(dict(self.answer, owner="manager")),
            json.dumps(dict(self.answer, source_refs=[])), json.dumps(dict(self.answer, fund_id=" ")),
            json.dumps(dict(self.answer, run_id="../elsewhere")), json.dumps(dict(self.answer, finding="x" * 4097)),
            '{"fund_id":"other",' + json.dumps(self.answer)[1:],
        ):
            self.end["data"]["trajectory"]["text"] = text
            self.write(self.events)
            with self.assertRaises(ValueError):
                read_note(self.root, "picked", "t1")

    def test_reject_clarification_and_accept_the_following_seven_field_draft(self):
        question = "어느 실행의 근거 ID를 사용해야 하나요?"
        clarification = dict(self.end["data"], messages=[{"role": "assistant", "content": question}],
                             trajectory={"text": question, "termination": "answer"})
        self.write([
            self.events[0],
            dict(self.events[1], data={"text": "운용 메모를 작성해 주세요."}),
            dict(self.end, data=clarification),
            *(dict(event, turn="t2") for event in self.events[1:]),
        ])
        with self.assertRaises(ValueError):
            read_note(self.root, "picked", "t1")
        draft = read_note(self.root, "picked", "t2")
        self.assertEqual(set(draft), {"fund_id", "run_id", "finding", "hypothesis", "counterargument",
                                      "next_check", "source_refs"})
        self.assertEqual(draft, self.answer)

    def test_incomplete_drafts_cannot_borrow_missing_fields_from_messages(self):
        for field in self.answer:
            for missing in (True, False):
                draft = self.answer.copy()
                if missing:
                    del draft[field]
                else:
                    draft[field] = [" "] if field == "source_refs" else " "
                self.end["data"]["trajectory"]["text"] = json.dumps(draft, ensure_ascii=False)
                self.write(self.events)
                with self.subTest(field=field, missing=missing), self.assertRaises(ValueError):
                    read_note(self.root, "picked", "t1")

    def test_invalid_paths_and_oversized_inputs(self):
        self.write(self.events)
        for path in ("", "..", "../picked", "picked.jsonl", "A", "a" * 65, "nul", "prn.test"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                read_note(self.root, path, "t1")
        for limit in ("_MAX_SESSION", "_MAX_LINE", "_MAX_ARTIFACT"):
            with self.subTest(limit=limit), patch("tuna_farm.trading_r1." + limit, 8), self.assertRaises(ValueError):
                read_evidence(self.root, "picked", "e1")
        for attr in ("is_symlink", "is_junction"):
            with self.subTest(attr=attr), patch.object(Path, attr, return_value=True), self.assertRaises(ValueError):
                read_note(self.root, "picked", "t1")
        with self.assertRaises(ValueError) as caught:
            read_note(self.root, "unknown", "t1")
        self.assertNotIn(str(self.root), str(caught.exception))

    def test_unrecognized_or_torn_log_fails_closed(self):
        self.write(self.events)
        full = self.path.read_bytes()
        for blob in (full.rstrip(), full + b"{}\n", full.replace(b"0.1.3", b"0.2.0"),
                     full.replace(b"tauric.agent-session/1", b"unknown-format"),
                     full.replace(b'"seq": 3', b'"seq": 8')):
            self.path.write_bytes(blob)
            with self.assertRaises(ValueError):
                read_note(self.root, "picked", "t1")
