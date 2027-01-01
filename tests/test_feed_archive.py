"""A research snapshot is independent of subsequent refreshes and filing corrections."""

import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from tuna_farm import feed_archive, theme_feed_store, theme_universe

_STAMP = "2026-11-17T09:00:00+09:00"
_FACT = {
    "filed": "2026-11-16", "accession": "filing-1", "source_url": "https://example.org/1",
    "metric": "revenue", "concept": "sales", "value": 4500, "unit": "KRW",
    "start": "2026-07-01", "end": "2026-09-30", "period_kind": "quarter",
    "accepted_at": "2026-11-16T15:00:00+09:00", "available_at": None,
}
_KEY = ("000001", "001", "filing-1", "revenue", "sha1", "2026-07-01", "2026-09-30", "KRW")


class FeedArchiveTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(self.enterContext(TemporaryDirectory()))
        self.folder = self.workspace / "feeds"
        self.current = self.folder / "current.sqlite"
        self.db = self.workspace / "research_inputs" / "feeds.sqlite"

    def publish(self, revision="1", extra=()):
        roster = [
            {"role": role, "symbol": symbol, "identifier": symbol + ".XKRX", "country": "KR",
             "listing_id": listing, "layer": "산업재", "statement": {"id": issuer, "name": "기업"}}
            for role, symbol, listing, issuer in (("candidate", "000001", 11, "001"),
                                                  ("comparison", "000002", 12, "002"))
        ]
        case = {"source_date": "2026-11-16", "source_version": "map-" + revision,
                "source_url": "https://example.org/map", "roster": roster}
        view = {"updated_at": _STAMP, "sources": {}, "cases": {"T01": {
            **case, "kr": {}, "us": "ETF", "us_name": "Reference"}}}
        universe = {"audit_id": "audit", "snapshot": "snapshot", "first_seen": _STAMP, "cases": {
            "T01": {**case, "source_time": _STAMP, "observations": {}, "us_prices": []}}}
        ytd = {**_FACT, "period_kind": "nine_month", "value": 8000, "start": "2026-01-01"}
        facts = [("000001", "001", "DART", [_FACT, ytd, *extra], _STAMP, "sha1")]
        version = theme_universe.archive(self.folder / "views", view)
        theme_feed_store.publish(self.folder, version, view, universe, facts, {}, [])
        theme_universe.save(self.folder / "published.json", {"version": version})
        return version

    def test_replay_preserves_map_original_values_and_unknown_availability(self):
        version = self.publish()
        source = self.current.read_bytes()
        counts = feed_archive.capture(self.workspace, version)
        self.assertEqual(counts, {"version": version, "members": 2, "facts": 2})
        first = self.db.read_bytes()
        self.assertEqual(feed_archive.capture(self.workspace, version), counts)
        self.assertEqual(first, self.db.read_bytes())
        self.assertEqual(source, self.current.read_bytes())
        with feed_archive.open_release(self.workspace, version) as release:
            candidate, excluded = release.members("T01")
            self.assertEqual((candidate["role"], excluded["role"]), ("candidate", "comparison"))
            self.assertEqual((candidate["identifier"], candidate["listing_id"]), ("000001.XKRX", 11))
            self.assertEqual(candidate["source_time"], _STAMP)
            self.assertEqual(release.members("T02"), [])
            row = release.fact(*_KEY)
            self.assertEqual(row["value"], 4500)
            self.assertEqual(row["acquired_at"], _STAMP)
            self.assertIsNone(row["available_at"])
            self.assertEqual(json.loads(row["original_fields"]), _FACT)
            self.assertEqual(release.fact(*_KEY[:5], "2026-01-01", *_KEY[6:])["value"], 8000)

    def test_amendments_and_exact_quarter_selection(self):
        original = self.publish()
        feed_archive.capture(self.workspace, original)
        new = self.publish("2", [
            {**_FACT, "value": 4600, "accession": "update", "filed": "2026-11-17", "available_at": _STAMP},
            {**_FACT, "metric": "net_income"}, {**_FACT, "metric": "operating_income"},
            {**_FACT, "metric": "eps"}, {**_FACT, "unit": "USD"},
        ])
        feed_archive.capture(self.workspace, new)
        with feed_archive.open_release(self.workspace, original) as release:
            self.assertEqual(release.members("T01")[0]["source_revision"], "map-1")
            self.assertEqual(release.quarters("000001", "001", "KRW"), [release.fact(*_KEY)])
        with feed_archive.open_release(self.workspace, new) as release:
            self.assertEqual(release.members("T01")[0]["source_revision"], "map-2")
            self.assertEqual(release.fact(*_KEY[:2], "update", *_KEY[3:])["available_at"], _STAMP)
            self.assertCountEqual([r["metric"] for r in release.quarters("000001", "001", "KRW")],
                                  ["revenue", "revenue", "net_income", "operating_income"])
            self.assertEqual(release.quarters("000001", "002", "KRW"), [])
            self.assertEqual(release.quarters("000001", "001", "EUR"), [])

    def test_unknown_or_ambiguous_facts_withheld(self):
        version = self.publish(extra=[{**_FACT, "concept": "other", "value": 1}])
        feed_archive.capture(self.workspace, version)
        with feed_archive.open_release(self.workspace, version) as release:
            with self.assertRaises(ValueError):
                release.fact(*_KEY)
            for i in range(len(_KEY)):
                key = (*_KEY[:i], "other", *_KEY[i + 1:])
                with self.subTest(i=i), self.assertRaises(ValueError):
                    release.fact(*key)

    def test_changed_content_under_same_version_is_atomic(self):
        version = self.publish()
        feed_archive.capture(self.workspace, version)
        original = self.db.read_bytes()
        for sql in ("UPDATE roster SET role='candidate'", "UPDATE fact SET value=1",
                    "UPDATE provenance SET market_snapshot='other'"):
            self.assertEqual(self.publish(), version)
            with closing(sqlite3.connect(self.current)) as db, db:
                db.execute(sql)
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                feed_archive.capture(self.workspace, version)
            self.assertEqual(original, self.db.read_bytes())
        with feed_archive.open_release(self.workspace, version) as release:
            self.assertEqual(release.fact(*_KEY)["value"], 4500)

    def test_require_pointer_view_and_unique_provenance(self):
        version = self.publish()
        for bad in (None, "../other", "0" * 64):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                feed_archive.capture(self.workspace, bad)
        for sql in ("UPDATE provenance SET dashboard_version='other'", "UPDATE provenance SET generated_at='other'",
                    "UPDATE provenance SET refresh_status='[]'",
                    "INSERT INTO provenance SELECT * FROM provenance", "DELETE FROM provenance"):
            version = self.publish()
            with closing(sqlite3.connect(self.current)) as db, db:
                db.execute(sql)
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                feed_archive.capture(self.workspace, version)
            with self.assertRaises(ValueError), feed_archive.open_release(self.workspace, version):
                self.fail()
        version = self.publish()
        theme_universe.save(self.folder / "views" / (version + ".json"), {"modified": True})
        with self.assertRaises(ValueError):
            feed_archive.capture(self.workspace, version)

    def test_reuses_unchanged_facts_across_map_revisions(self):
        for revision in ("1", "2"):
            feed_archive.capture(self.workspace, self.publish(revision))
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM fact").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM releases").fetchone()[0], 2)

    def test_private_paths_and_modified_archive(self):
        version = self.publish()
        with self.assertRaises(ValueError), feed_archive.open_release(self.workspace, version):
            self.fail()
        self.assertFalse(self.db.exists())
        feed_archive.capture(self.workspace, version)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE fact SET available_at=acquired_at")
        with self.assertRaises(ValueError), feed_archive.open_release(self.workspace, version):
            self.fail()
        (self.workspace / ".git").mkdir()
        with self.assertRaises(ValueError):
            feed_archive.capture(self.workspace, version)
