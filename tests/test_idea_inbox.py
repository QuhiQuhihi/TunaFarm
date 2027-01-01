"""The private inbox uses synthetic local files only."""

import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from tuna_farm import idea_inbox as inbox


class IdeaInboxTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.home / "private" / "inbox.sqlite"
        self.task = {"source_id": "task-a", "kind": "task", "작업유형": "리서치",
                     "title": "합성 연구 목록", "edited_at": "2026-12-01T10:00:00+09:00",
                     "url": "https://app.notion.com/p/task-a", "status": "완료"}
        self.theme = {"source_id": "theme-a", "kind": "theme", "parent_id": "task-a",
                      "title": "가상 배당", "edited_at": "2026-12-02T02:00:00Z", "date": "2026-12-01",
                      "url": "https://www.notion.so/theme-a", "summary": "업종 편중", "next": "업종 효과 확인"}
        self.snapshot = {"captured_at": "2026-12-03T09:00:00+09:00", "records": [self.theme, self.task]}

    def ingest(self, *records):
        return inbox.ingest(self.db, dict(self.snapshot, records=list(records)))

    def test_reads_do_not_create_files(self):
        self.assertEqual(inbox.read(self.db), [])
        self.assertEqual(inbox.links(self.db, "idea-a"), [])
        with self.assertRaises(ValueError):
            inbox.select(self.db, "task-a")
        self.assertFalse(self.db.parent.exists())

    def test_local_json_child_first_exact_filter_and_idempotent_refresh(self):
        other = dict(self.task, source_id="other", 작업유형="리서치 외", title="sensitive-out-of-scope")
        private = dict(self.theme, source_id="other-child", title="hidden-child", parent_id="other")
        source = self.home / "input.json"
        data = dict(self.snapshot, records=[private, self.theme, self.task, other])
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8-sig")
        source.write_bytes(raw)
        self.assertEqual(inbox.load_snapshot(self.db, source), {"added": 2, "unchanged": 0, "skipped": 2})
        self.assertEqual(source.read_bytes(), raw)
        self.assertNotIn(b"sensitive-out-of-scope", self.db.read_bytes())
        self.assertNotIn(b"hidden-child", self.db.read_bytes())
        before = inbox.read(self.db)
        self.assertEqual([r["source_id"] for r in before], ["theme-a", "task-a"])
        self.assertEqual(before[1]["status"], "완료")
        self.assertEqual(before[0]["captured_at"], "2026-12-03T00:00:00.000000+00:00")
        self.assertEqual(inbox.read(self.db, "효과"), [before[0]])
        self.assertEqual(inbox.read(self.db, "TASK-A"), before)
        update = dict(self.snapshot, captured_at="2026-12-04T00:00:00Z")
        self.assertEqual(inbox.ingest(self.db, update), {"added": 0, "unchanged": 2, "skipped": 0})
        self.ingest()  # A partial or empty snapshot is not a deletion.
        self.assertEqual(inbox.read(self.db), before)

    def test_revisions_are_pinned_to_each_draft_and_old_snapshots_cannot_roll_back(self):
        self.ingest(self.task, self.theme)
        old = inbox.select(self.db, "task-a")
        args = self.db, "task-a", old["version"], "idea-a", 1
        self.assertTrue(inbox.link(*args))
        self.assertTrue(inbox.link(self.db, "theme-a", inbox.select(self.db, "theme-a")["version"], "idea-a", 1))
        renamed = dict(self.task, title="바뀐 제목", edited_at="2026-12-02T10:00:00+09:00")
        self.ingest(renamed)
        current = inbox.select(self.db, "task-a")
        self.assertNotEqual(old["version"], current["version"])
        self.assertFalse(inbox.link(*args))
        for version in (None, "", "f" * 64, old["version"]):
            with self.assertRaises(ValueError):
                inbox.link(self.db, "task-a", version, "idea-b", 2)
        with self.assertRaises(ValueError):
            inbox.select(self.db, "task-a", old["version"])
        for n in (True, 0, -1, "1"):
            with self.assertRaises(ValueError):
                inbox.link(self.db, "task-a", current["version"], "idea-b", n)
        self.assertTrue(inbox.link(self.db, "task-a", current["version"], "idea-a", 2))
        self.assertTrue(inbox.link(self.db, "task-a", current["version"], "idea-b", 1))
        self.assertEqual([r["title"] for r in inbox.links(self.db, "idea-a", 1)],
                         [self.task["title"], self.theme["title"]])
        self.assertEqual(inbox.links(self.db, "idea-a", 2)[0]["title"], renamed["title"])
        self.assertEqual(len(inbox.links(self.db, "idea-b")), 1)
        self.ingest(dict(self.task, edited_at="2026-11-01T08:00:00Z"))
        self.assertEqual(inbox.select(self.db, "task-a"), current)

    def test_reclassification_hides_children_without_changing_prior_citations(self):
        self.ingest(self.task, self.theme)
        theme = inbox.select(self.db, "theme-a")
        inbox.link(self.db, "theme-a", theme["version"], "idea-a", 1)
        self.ingest(dict(self.task, 작업유형="회의", edited_at="2026-12-02T15:00:00Z"), self.theme)
        self.assertEqual(inbox.read(self.db), [])
        with self.assertRaises(ValueError):
            inbox.select(self.db, "theme-a")
        self.assertEqual(inbox.links(self.db, "idea-a", 1)[0]["version"], theme["version"])

    def test_moving_theme_outside_research_does_not_leave_old_entry_active(self):
        self.ingest(self.task, self.theme)
        other = dict(self.task, source_id="private-parent", 작업유형="모임")
        moved = dict(self.theme, parent_id="private-parent", edited_at="2026-12-02T15:00:00Z")
        self.assertEqual(self.ingest(other, moved)["skipped"], 2)
        self.assertEqual([r["source_id"] for r in inbox.read(self.db)], ["task-a"])
        self.assertNotIn(b"private-parent", self.db.read_bytes())
        with self.assertRaises(ValueError):
            self.ingest(dict(self.task, source_id="theme-a"))

    def test_inconsistent_snapshot_rolls_back_without_echoing_private_text(self):
        self.ingest(self.task)
        invalid = [dict(self.task, title="sensitive"), dict(self.task, edited_at="2026-12-05T00:00:00Z"),
                   dict(self.task, edited_at="2026-12-03T00:00:00"), dict(self.task, date="2026-02-31"),
                   dict(self.task, secret="sensitive"), dict(self.task, title="x" * 513),
                   dict(self.theme, parent_id="unknown"), dict(self.task, url="javascript:alert(1)"),
                   dict(self.task, url="https://app.notion.com@wrong.invalid/p/example")]
        for row in invalid:
            with self.subTest(field_names=list(row)), self.assertRaises(ValueError) as raised:
                self.ingest(dict(self.task, source_id="transient"), row)
            self.assertNotIn("sensitive", str(raised.exception))
            self.assertEqual([r["source_id"] for r in inbox.read(self.db)], ["task-a"])

    def test_git_tree_unrelated_database_duplicate_json_keys_and_corrupt_data(self):
        repo = self.home / "repo"
        (repo / ".git").mkdir(parents=True)
        with self.assertRaises(ValueError):
            inbox.ingest(repo / "copy.sqlite", self.snapshot)
        with self.assertRaises(ValueError):
            inbox.load_snapshot(self.db, repo / "team.json")
        other = self.home / "other.sqlite"
        with closing(sqlite3.connect(other)) as db:
            db.execute("CREATE TABLE unrelated (key TEXT)")
        with self.assertRaises(ValueError):
            inbox.ingest(other, self.snapshot)
        source = self.home / "bad.json"
        source.write_text('{"records":[],"records":[],"captured_at":"2026-12-03T00:00:00Z"}', encoding="utf-8")
        with self.assertRaises(ValueError):
            inbox.load_snapshot(self.db, source)
        self.ingest(self.task)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE source_versions SET payload='{}'")
        with self.assertRaises(ValueError):
            inbox.read(self.db)
