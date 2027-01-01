"""Audit only synthetic closed releases in a temporary private workspace."""

import json
import sqlite3
import unittest
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tuna_farm import feed_quality, theme_feed_store, theme_universe
from tuna_farm.analysis import instant

_TIME = "2026-11-30T04:00:00+00:00"
_FACT = """INSERT INTO fact(symbol, issuer_id, period_kind, period_start, period_end, filed,
    metric, unit, accession, value, accepted_at, available_at)
    VALUES('private-symbol', 'issuer', 'quarter', '2026-07-01', '2026-09-30', ?,
           'revenue', ?, ?, ?, '2026-11-20T00:00:00Z', ?)"""
_BASE = ("2026-11-20", "KRW", "v1", 987654321, "2026-11-20T01:00:00Z")


class FeedQualityTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.folder = self.home / "feeds"
        self.db = self.folder / "current.sqlite"
        self.run = self.folder / "run.json"
        self.pointer = self.folder / "published.json"
        self.publish()

    def publish(self, status="ok", notion=("unchanged",), checked_at=_TIME):
        sources = {"private-source": {"status": status, "checked_at": checked_at}}
        cases = {str(i): {"notion": v, "title": "private-title"} for i, v in enumerate(notion)}
        view = {"sources": sources, "cases": cases, "updated_at": _TIME}
        self.version = theme_universe.archive(self.folder / "views", view)
        theme_universe.save(self.pointer, {"version": self.version})
        theme_universe.save(self.run, {"started": _TIME, "finished": _TIME, "sources": sources, "published": True})
        with closing(sqlite3.connect(self.db)) as db, db:
            if not db.execute("SELECT name FROM sqlite_master").fetchone():
                db.executescript(theme_feed_store._SCHEMA + """
                    INSERT INTO roster(theme,market,role,symbol) VALUES
                        ('0','US','candidate','private-symbol'), ('0','KR','comparison','B');
                    INSERT INTO coverage VALUES('0','2026-11-26','private-symbol',1);
                    INSERT INTO peer(symbol,market) VALUES('C','KR'),('D','US');
                    INSERT INTO price(symbol,trade_date,close,nav) VALUES
                        ('C','2026-11-25',12,13), ('D','2026-11-24',45,NULL);
                    INSERT INTO disclosure(symbol,kind,date_basis,as_of) VALUES
                        ('C','pcf','reported','2026-11-29'),('D','holdings','reported','2026-10-31');
                """)
                db.execute(_FACT, _BASE)
            db.execute("DELETE FROM provenance")
            db.execute("INSERT INTO provenance(dashboard_version,generated_at,refresh_status) VALUES(?,?,?)",
                       (self.version, _TIME, json.dumps(sources)))

    def audit(self, now=_TIME):
        result = feed_quality.audit(self.home, now=now)
        text = json.dumps(result, allow_nan=False)
        for secret in ("private-", "987654321", self.home.name):
            self.assertNotIn(secret, text)
        self.assertTrue(set(result["issues"]) <= feed_quality.MESSAGES.keys())
        return result

    def assert_blocked(self, code):
        self.assertEqual(self.audit(), {"status": "blocked", "issues": [code], "version": None, "summary": {}})

    def test_read_only_and_freshness_boundary(self):
        def snapshot():
            return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.home.rglob("*") if p.is_file()}

        before = snapshot()
        limit = instant(_TIME) + timedelta(hours=36)
        result = self.audit(limit)
        self.assertEqual((result["status"], result["version"], result["issues"]), ("ok", self.version, []))
        summary = result["summary"]
        self.assertEqual(summary["facts"]["with_available_at"], 1)
        self.assertEqual(summary["peers"]["KR"]["last"], "2026-11-25")
        self.assertEqual(summary["peers"]["US"]["missing"], 0)
        self.assertEqual(set(summary["markets"]), {"US"})
        self.assertEqual(self.audit(limit + timedelta(microseconds=1))["issues"], ["stale", "source_time"])
        self.assertEqual(self.audit(instant(_TIME) - timedelta(seconds=1))["issues"], ["future_release"])
        self.assertEqual(self.audit(limit.replace(tzinfo=None))["issues"], ["invalid_clock"])
        self.assertEqual(snapshot(), before)

    def test_fresh_view_cannot_hide_old_source_or_future_check(self):
        self.publish(checked_at="2026-11-28T04:00:00Z")
        result = self.audit()
        self.assertEqual(result["issues"], ["source_time"])
        self.assertEqual(result["summary"]["source_times"]["stale"], 1)
        self.assertFalse(result["summary"]["stale"])
        self.publish(checked_at="2026-12-01T01:00:00Z")
        self.assertEqual(self.audit()["summary"]["source_times"]["invalid"], 1)

    def test_partial_release_and_independent_observations(self):
        self.publish("partial", ("local", "pending", "unverified"))
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executescript("""
                UPDATE coverage SET observed=0;
                UPDATE price SET nav=NULL WHERE symbol='C';
                UPDATE disclosure SET date_basis='requested' WHERE kind='pcf';
                INSERT INTO peer(symbol,market) VALUES ('E','US');
            """)
        result = self.audit()
        self.assertEqual(result["status"], "review")
        self.assertCountEqual(result["issues"], ["source_issues", "notion_review", "coverage_gap",
                                                 "price_gap", "disclosure_date"])
        summary = result["summary"]
        self.assertEqual(summary["sources"]["partial"], 1)
        for state in ("local", "pending", "unverified"):
            self.assertEqual(summary["notion"][state], 1)
        self.assertEqual(summary["markets"]["US"]["missing"], 1)
        self.assertEqual(summary["peers"]["KR"]["missing"], 1)
        self.assertEqual(summary["peers"]["US"]["without_rows"], 1)
        self.assertEqual(summary["disclosures"]["pcf"]["requested"], 1)
        self.assertEqual(summary["disclosures"]["holdings"]["reported"], 1)

    def test_accepted_time_is_not_availability_and_later_revisions_are_distinct(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executemany(_FACT, [
                _BASE, (*_BASE[:2], "v2", 4, None),
                ("2026-11-21", "KRW", "v3", 5, "2026-11-22"),
                (_BASE[0], "USD", "v1", 6, "2026-12-01T00:00:00Z"),
            ])
        result = self.audit()
        self.assertEqual(result["status"], "review")
        self.assertCountEqual(result["issues"], ["availability_missing", "duplicate_facts",
                                                 "ambiguous_facts", "conflicting_facts"])
        self.assertEqual(result["summary"]["facts"], {
            "rows": 5, "with_available_at": 2, "missing_available_at": 1,
            "invalid_available_at": 2, "duplicate_groups": 1, "ambiguous_groups": 1, "conflicting_groups": 1,
        })

    def test_last_publication_retained_while_refresh_is_incomplete(self):
        for data, issue in [
            ({"sources": {}, "started": _TIME}, "refresh_pending"),
            ({"sources": {"private-error": {"status": "failed"}}, "finished": _TIME,
              "published": False}, "refresh_failed"),
            ({"sources": {}, "finished": _TIME, "published": True}, "refresh_unknown"),
        ]:
            with self.subTest(issue=issue):
                theme_universe.save(self.run, data)
                result = self.audit()
                self.assertEqual(result["issues"], [issue])
                self.assertEqual(result["version"], self.version)
                self.assertEqual(result["status"], "review")
        self.run.unlink()
        self.assertEqual(self.audit()["issues"], ["refresh_unknown"])

    def test_changed_view_or_invalid_pointer(self):
        (self.folder / "views" / (self.version + ".json")).write_bytes(b"private-raw")
        self.assert_blocked("digest_mismatch")
        theme_universe.save(self.pointer, {"version": "../private-name"})
        self.assert_blocked("release_unavailable")

    def test_provenance_and_integrity(self):
        pending = self.folder / "current.sqlite-wal"
        pending.write_bytes(b"private-pending")
        self.assert_blocked("index_invalid")
        self.assertEqual(pending.read_bytes(), b"private-pending")
        pending.unlink()
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE provenance SET dashboard_version='private-other'")
        self.assert_blocked("release_mismatch")
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("INSERT INTO price(symbol,trade_date) VALUES ('unknown','2026-10-01')")
        self.assert_blocked("index_invalid")
        self.db.write_bytes(b"not sqlite")
        self.assert_blocked("index_invalid")
        self.db.unlink()
        self.assert_blocked("index_invalid")
        self.assertFalse(self.db.exists())

    def test_publication_changed_during_query(self):
        original = feed_quality._index

        def replace(*args):
            theme_universe.save(self.pointer, {"version": "f" * 64})
            return original(*args)

        with patch.object(feed_quality, "_index", replace):
            self.assert_blocked("release_changed")

    def test_refuses_git_workspace(self):
        (self.home / ".git").mkdir()
        self.assert_blocked("release_unavailable")
