"""End-to-end release registration, point-in-time safety and CLI tests without market data."""
import hashlib
import io
import json
import sqlite3
import unittest
from contextlib import closing, redirect_stdout
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from history_fixture import END, UPDATED, create_snapshot

from tuna_farm.__main__ import main
from tuna_farm.history import register, screen
from tuna_farm.history_source import snapshot


class HistoryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "local"
        self.source = self.home.parent / "release #1"
        self.source.mkdir()
        self.db = self.source / "quotes.sqlite"
        create_snapshot(self.db)

    def mutate(self, sql, path=None):
        with closing(sqlite3.connect(path or self.db)) as con:
            con.executescript("PRAGMA foreign_keys=ON; " + sql)

    def accept(self, path=None):
        report = register(path or self.db, self.home)
        self.assertFalse(report["failures"])
        return report

    def review(self, **options):
        return screen(home=self.home, **options)

    def test_read_only_and_full_digest_including_uri_escaping(self):
        before = self.db.read_bytes()
        stamp = self.db.stat().st_mtime_ns
        with snapshot(self.source) as (db, meta, manifest):
            self.assertEqual(db.execute("PRAGMA query_only").fetchone()[0], 1)
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("DELETE FROM prices")
        self.assertEqual(meta["updated_utc"], UPDATED)
        self.assertEqual(manifest["sha256"], hashlib.sha256(before).hexdigest())
        report = self.accept(self.source)
        self.assertEqual(report["source_validation"], {
            "passed": 1, "current": 1, "other_releases": 1, "failed_tests": [],
        })
        self.assertEqual(self.db.stat().st_mtime_ns, stamp)
        self.assertEqual(list(self.source.iterdir()), [self.db])
        self.assertEqual(self.db.read_bytes(), before)
        with self.assertRaisesRegex(ValueError, "changed during read"), snapshot(self.db), self.db.open("ab") as stream:
            stream.write(b"changed")

    def test_missing_ambiguous_open_or_unrelated_source(self):
        missing = self.source / "unknown.sqlite"
        self.assertEqual(register(missing, self.home)["status"], "failed")
        self.assertFalse(missing.exists())
        missing.write_bytes(b"not a database")
        for path in (self.source, missing):
            self.assertTrue(register(path, self.home)["failures"])
        Path(str(self.db) + "-wal").touch()
        self.assertIn("sidecars", register(self.db, self.home)["failures"][0])
        with self.assertRaisesRegex(ValueError, "no accepted"):
            self.review(listing_ids=[1])

    def test_same_clock_tick_keeps_all_audits_and_last_good_pointer(self):
        now = datetime.now(UTC)
        with patch("tuna_farm.history.datetime") as clock:
            clock.now.return_value = now
            good = self.accept()
            first = register(self.source / "missing.sqlite", self.home)
            second = register(self.source / "missing.sqlite", self.home)
        paths = list((self.home / "audits").glob("*.json"))
        self.assertEqual(len(paths), 3)
        self.assertNotEqual(first["audit_id"], second["audit_id"])
        self.assertEqual(first["checked_at"], good["checked_at"])
        state = json.loads((self.home / "state.json").read_bytes())
        self.assertEqual(state, {"current": good["audit_id"], "last_attempt": second["audit_id"]})
        self.assertEqual(self.review(listing_ids=[1])["audit_id"], good["audit_id"])

    def test_failed_refresh_preserves_prior_release_and_warning(self):
        old = self.accept()
        bad = self.source / "next.sqlite"
        for sql in (
            "DROP TABLE etf_distribution_days",
            "ALTER TABLE prices RENAME TO p; CREATE TABLE prices AS SELECT * FROM p",
            "ALTER TABLE stock_master DROP COLUMN currency",
            "DELETE FROM flag_definitions WHERE bit=64",
            "UPDATE metadata SET value='incomplete' WHERE key='state'",
            "UPDATE metadata SET value='2026-04-26T12:00:00Z' WHERE key='updated_utc'",
            "DELETE FROM validation WHERE test LIKE '2026-04-30%'",
            "UPDATE validation SET result='fail' WHERE test LIKE '2026-04-30%'",
            "UPDATE validation SET observed='63.001' WHERE test LIKE '2026-04-30%'",
            "UPDATE etf_master SET currency='USD' WHERE listing_id=1",
            "UPDATE etf_event_coverage SET end_date='9999'",
            "UPDATE etf_event_coverage SET result='reported' WHERE listing_id=1",
            "UPDATE metadata SET value='2026-04-30T23:00:00Z' WHERE key='updated_utc'",
        ):
            with self.subTest(sql=sql):
                bad.write_bytes(self.db.read_bytes())
                self.mutate(sql, bad)
                result = register(bad, self.home)
                self.assertEqual(result["status"], "failed")
                with self.assertRaisesRegex(ValueError, "passing audit"):
                    self.review(audit_id=result["audit_id"], listing_ids=[1])
        self.assertTrue(register(self.source, self.home)["failures"])
        kept = self.review(listing_ids=[1])
        self.assertEqual(kept["audit_id"], old["audit_id"])
        self.assertIn("failed", kept["warnings"][0])
        self.assertEqual(kept["status"], "review")
        self.accept()
        self.assertEqual(self.review(listing_ids=[1])["warnings"], [])

    def test_new_correction_changes_replay_only_after_explicit_registration(self):
        old = self.accept()
        original_bytes = self.db.read_bytes()
        self.mutate("UPDATE prices SET volume=600 WHERE listing_id=1 AND trade_date='2026-04-30'")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.review(listing_ids=[1])
        new = self.accept()
        self.assertNotEqual(old["release"]["sha256"], new["release"]["sha256"])
        self.assertEqual(new["replaces"], old["audit_id"])
        with self.assertRaisesRegex(ValueError, "not available"):
            self.review(listing_ids=[1], as_of=old["checked_at"])
        with self.assertRaisesRegex(ValueError, "time zone"):
            self.review(listing_ids=[1], as_of="2026-04-30T12:00:00")
        copy = self.source / "archived.sqlite"
        copy.write_bytes(original_bytes)
        restored = self.review(listing_ids=[1], audit_id=old["audit_id"], as_of=old["checked_at"], source=copy)
        self.assertEqual(restored["items"][0]["observations"][-1]["volume"], 300)
        self.assertEqual(self.review(listing_ids=[1])["items"][0]["observations"][-1]["volume"], 600)
        self.assertTrue(restored["retrospective_only"])
        self.assertEqual(new["release"]["first_seen_at"], self.accept()["release"]["first_seen_at"])

    def test_exact_session_no_forward_fill_distinct_holidays(self):
        self.accept()
        self.assertEqual(self.review(day="2026-04-03", listing_ids=[1], lookback=2)["status"], "ok")
        with self.assertRaisesRegex(ValueError, "recorded US session"):
            self.review(day="2026-04-03", listing_ids=[2], lookback=2)
        with self.assertRaisesRegex(ValueError, "outside"):
            self.review(day="2026-05-01", listing_ids=[2])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.review(listing_ids=[1], identifiers=["000001.XKRX"])
        report = self.review(identifiers=["000001.XKRX", "NO-SUCH.XKRX"], listing_ids=[3])
        self.assertEqual(report["counts"], {"ok": 2, "unresolved": 1})
        self.assertEqual(report["items"][0]["asset_type"], "Stock")
        self.assertEqual(report["items"][1]["symbol"], "000001")
        self.assertEqual(report["items"][-1]["observations"], [])
        self.assertEqual(report["items"][1]["observations"][-1]["source_ref"], "prices/1/" + END)

    def test_listing_periods_with_the_same_identifier_never_stitch(self):
        self.mutate("""
            UPDATE listings SET range_start='2026-04-01', identifier='000001.XKRX',
                symbol='000001' WHERE listing_id=3;
            UPDATE stock_master SET identifier='000001.XKRX';
        """)
        report = self.accept()
        self.assertEqual(report["overlapping_identifiers"], 1)
        self.assertEqual(self.review(identifiers=["000001.XKRX"])["items"][0]["candidate_ids"], [1, 3])
        self.mutate("""
            UPDATE listings SET range_end='2026-04-15',last_date='2026-04-15',row_count=10,
                is_active_listing=0 WHERE listing_id=1;
            UPDATE listings SET range_start='2026-04-16',first_date='2026-04-16',row_count=11 WHERE listing_id=3;
            UPDATE etf_master SET price_count=10 WHERE listing_id=1;
            UPDATE stock_master SET price_count=11;
            DELETE FROM prices WHERE (listing_id=1 AND trade_date>'2026-04-15')
                              OR (listing_id=3 AND trade_date<'2026-04-16');
            UPDATE metadata SET value='42' WHERE key='daily_price_count';
            UPDATE metadata SET value='31' WHERE key='etf_price_count';
            UPDATE metadata SET value='11' WHERE key='stock_price_count';
            UPDATE metadata SET value='1' WHERE key='kr_final_session_quotes';
        """)
        self.accept()
        prior = self.review(day="2026-04-15", identifiers=["000001.XKRX"], lookback=5)
        now = self.review(identifiers=["000001.XKRX"])
        self.assertEqual(prior["items"][0]["listing_id"], 1)
        self.assertEqual(now["items"][0]["listing_id"], 3)
        self.assertEqual(len(now["items"][0]["observations"]), 11)
        self.assertIsNone(now["items"][0]["vs_prior_mean"])
        self.assertEqual(self.review(day="2026-04-15", market="KR")["items"][0]["listing_id"], 1)

    def test_gap_reference_and_later_profile(self):
        self.mutate("""
            UPDATE prices SET volume=0,flags=1 WHERE listing_id=1 AND trade_date='2026-04-30';
            UPDATE etf_master SET profile_as_of='2026-05-01' WHERE listing_id=1;
            DELETE FROM prices WHERE listing_id=2 AND trade_date='2026-04-14';
            UPDATE listings SET row_count=20 WHERE listing_id=2;
            UPDATE etf_master SET price_count=20 WHERE listing_id=2;
            UPDATE metadata SET value='62' WHERE key='daily_price_count';
            UPDATE metadata SET value='41' WHERE key='etf_price_count';
        """)
        report = self.accept()
        self.assertEqual(report["later_etf_profiles"], 1)
        self.assertEqual(report["coverage_exceptions"][0]["missing_internal_dates"], ["2026-04-14"])
        reference, missing = self.review(listing_ids=[1, 2])["items"]
        self.assertNotIn("management_flag", reference)
        self.assertEqual(reference["zero_volume_days"], 1)
        self.assertEqual(reference["observations"][-1]["status"], "reference")
        self.assertEqual(reference["vs_prior_mean"], 0)
        gap = next(x for x in missing["observations"] if x["trade_date"] == "2026-04-14")
        self.assertEqual(gap["status"], "missing")
        self.assertIsNone(gap["volume"])
        self.assertIsNone(missing["vs_prior_mean"])
        self.assertEqual(missing["zero_volume_days"], 0)

    def test_split_or_incomplete_coverage_blocks_only_affected_comparison(self):
        self.mutate("""
            UPDATE etf_master SET split_status='reported' WHERE listing_id=1;
            UPDATE etf_event_coverage SET result='reported' WHERE listing_id=1 AND event_family='split';
            INSERT INTO etf_splits VALUES(1,1,'000001.XKRX','2026-04-28',2,1,2);
            UPDATE metadata SET value='1' WHERE key='etf_splits';
            UPDATE etf_event_coverage SET end_date='2026-04-29' WHERE listing_id=2 AND event_family='split';
        """)
        self.accept()
        split, incomplete, good = self.review(listing_ids=[1, 2, 3])["items"]
        self.assertEqual(split["split_dates"], ["2026-04-28"])
        self.assertIsNone(split["vs_prior_median"])
        self.assertFalse(incomplete["split_covered"])
        self.assertIsNone(incomplete["vs_prior_mean"])
        self.assertEqual(good["status"], "ok")
        earlier = self.review(listing_ids=[1], day="2026-04-27", lookback=5)
        self.assertEqual(earlier["status"], "ok")
        self.mutate("UPDATE etf_splits SET split_ratio=0.5")
        self.assertEqual(register(self.db, self.home)["status"], "failed")

    def test_cash_conflict_does_not_duplicate_prices_or_reconstruct_returns(self):
        self.mutate("""
            UPDATE etf_master SET dividend_status='reported' WHERE listing_id=1;
            UPDATE etf_event_coverage SET result='reported' WHERE listing_id=1 AND event_family='dividend';
            INSERT INTO etf_dividends VALUES(1,1,'000001.XKRX','2026-04-28','KRW',10),
                                            (2,1,'000001.XKRX','2026-04-28','KRW',12);
            INSERT INTO etf_distribution_days VALUES(1,'000001.XKRX','2026-04-28','KRW',2,NULL,1);
            UPDATE metadata SET value='2' WHERE key='etf_distributions';
        """)
        actions = self.accept()["actions"]["etf"]
        self.assertEqual(actions["cash_conflicts"], 1)
        self.assertEqual(actions["withheld_cash_days"][0]["ex_date"], "2026-04-28")
        item = self.review(listing_ids=[1])["items"][0]
        self.assertEqual(len(item["observations"]), 21)
        self.assertIsNone(item["cash_events"][0]["cash_per_share"])
        self.assertEqual(item["status"], "review")
        self.mutate("UPDATE etf_distribution_days SET cash_per_share=10, conflicting_amounts=0")
        self.assertTrue(register(self.db, self.home)["failures"])

    def test_adjustment_or_identity_warning_has_scoped_effect(self):
        self.mutate("""
            UPDATE prices SET adjustment_factor=NULL WHERE listing_id=1 AND trade_date='2026-04-30';
            UPDATE prices SET flags=64 WHERE listing_id=2 AND trade_date='2026-04-30';
            UPDATE stock_master SET split_status='no_eligible_events';
            UPDATE stock_event_coverage SET result='no_eligible_events' WHERE event_family='split';
        """)
        report = self.accept()
        self.assertIn("incomplete_adjustment_pairs: 1", report["warnings"])
        self.assertEqual(report["coverage_exceptions"][0]["listing_id"], 1)
        self.assertEqual(report["actions"]["stock"]["split_coverage_for_review"], 1)
        missing, disputed, unknown = self.review(listing_ids=[1, 2, 3])["items"]
        self.assertFalse(missing["observations"][-1]["adjusted_close_usable"])
        self.assertIsNotNone(missing["vs_prior_mean"])
        self.assertEqual(disputed["observations"][-1]["status"], "disputed")
        self.assertIsNone(disputed["vs_prior_mean"])
        self.assertFalse(unknown["split_covered"])
        self.assertIsNone(unknown["vs_prior_mean"])

    def test_cli_exit_codes_and_isolated_reports(self):
        def run(*args):
            with redirect_stdout(io.StringIO()):
                return main(["history", *args, "--out", str(self.home)])

        self.assertEqual(run("audit", "--db", str(self.source)), 0)
        self.assertEqual(run("screen", "--market", "KR", "--asset", "Stock"), 0)
        self.assertEqual(run("screen", "--listing-id", "999"), 2)
        self.assertEqual(len(list((self.home / "screens").glob("*.md"))), 2)
        results = [json.loads(p.read_text(encoding="utf-8")) for p in (self.home / "screens").glob("*.json")]
        self.assertEqual({r["status"] for r in results}, {"ok", "unresolved"})
        self.assertFalse(list(self.home.rglob("*.sqlite")))
        self.assertTrue((self.home / "state.json").is_file())
