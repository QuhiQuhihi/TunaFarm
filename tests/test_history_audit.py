"""Check the full release against independently altered synthetic records."""

import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from history_fixture import create_snapshot

from tuna_farm.history_audit import audit


def inspect_release(change=""):
    with TemporaryDirectory() as temp:
        path = Path(temp) / "snapshot.sqlite"
        create_snapshot(path)
        if change:
            with closing(sqlite3.connect(path)) as db:
                # Allow the tests to simulate a release with broken references.
                db.executescript("PRAGMA foreign_keys = OFF; " + change)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only = ON")
            return audit(db, dict(db.execute("SELECT key, value FROM metadata")))


class HistoryAuditTests(unittest.TestCase):
    def test_valid_snapshot_with_distinct_exchange_calendars(self):
        report = inspect_release()
        self.assertFalse(report["failures"])
        self.assertEqual({r["country"]: r["prices"] for r in report["markets"]}, {"KR": 42, "US": 21})
        self.assertEqual({(r["country"], r["asset_type"]): r["prices"] for r in report["coverage"]},
                         {("KR", "Stock"): 21, ("KR", "ETF"): 21, ("US", "ETF"): 21})
        self.assertFalse(sum(r["missing_internal_sessions"] for r in report["coverage"]))
        json.dumps(report, allow_nan=False)

    def test_disclosed_price_warnings_are_counted_separately(self):
        report = inspect_release("""
            UPDATE prices SET volume=0, flags=1 WHERE listing_id=1 AND trade_date='2026-04-02';
            UPDATE prices SET volume=NULL, flags=1 WHERE listing_id=1 AND trade_date='2026-04-03';
            UPDATE prices SET high=NULL, flags=2 WHERE listing_id=2 AND trade_date='2026-04-02';
            UPDATE prices SET adjusted_close=NULL, adjustment_factor=NULL, flags=4
                WHERE listing_id=3 AND trade_date='2026-04-02';
        """)
        self.assertFalse(report["failures"])
        self.assertTrue(report["warnings"])
        self.assertEqual([report["flags"][bit] for bit in ("1", "2", "4")], [2, 1, 1])
        self.assertEqual(sum(r["zero_volume"] for r in report["coverage"]), 1)
        self.assertEqual(sum(r["missing_volume"] for r in report["coverage"]), 1)

    def test_missing_session_even_when_all_totals_match(self):
        report = inspect_release("""
            DELETE FROM prices WHERE listing_id=1 AND trade_date='2026-04-02';
            UPDATE listings SET row_count=20 WHERE listing_id=1;
            UPDATE etf_master SET price_count=20 WHERE listing_id=1;
            UPDATE metadata SET value='62' WHERE key='daily_price_count';
            UPDATE metadata SET value='41' WHERE key='etf_price_count';
        """)
        self.assertFalse(report["failures"])
        self.assertTrue(report["warnings"])
        self.assertEqual(sum(r["missing_internal_sessions"] for r in report["coverage"]), 1)

    def test_metadata_and_listing_claims_cannot_mask_mismatches(self):
        for statement in (
            "UPDATE metadata SET value='1' WHERE key='daily_price_count'",
            "UPDATE metadata SET value='3' WHERE key='kr_final_session_quotes'",
            "UPDATE metadata SET value='99' WHERE key='stock_price_count'",
            "UPDATE listings SET row_count=99 WHERE listing_id=1",
            "UPDATE listings SET range_end='2026-04-29' WHERE listing_id=1",
            "UPDATE listings SET first_date='2026-04-02' WHERE listing_id=1",
            "UPDATE listings SET asset_type=NULL WHERE listing_id=1",
            "UPDATE listings SET country=NULL WHERE listing_id=1",
            "UPDATE listings SET currency='USD' WHERE listing_id=1",
        ):
            with self.subTest(statement=statement):
                self.assertTrue(inspect_release(statement)["failures"])

    def test_reject_unmarked_errors_and_false_flags(self):
        for assignment in (
            "volume=0", "volume=-1", "volume=NULL", "flags=1", "close=103", "high=NULL",
            "adjusted_close=NULL", "flags=4", "flags=256", "adjustment_factor=1e999",
        ):
            with self.subTest(assignment=assignment):
                report = inspect_release(f"""
                    UPDATE prices SET {assignment} WHERE listing_id=1 AND trade_date='2026-04-02'
                """)
                self.assertTrue(report["failures"])
                self.assertTrue(all(r["zero_volume"] >= 0 for r in report["coverage"]))

    def test_prices_cannot_validate_a_malformed_calendar_date(self):
        report = inspect_release("""
            UPDATE trading_calendar SET trade_date='2026-04-00' WHERE trade_date='2026-04-01';
            UPDATE prices SET trade_date='2026-04-00' WHERE trade_date='2026-04-01';
        """)
        self.assertGreater(report["checks"]["invalid_calendar_session"], 0)

    def test_duplicate_session_replacing_another_session_preserves_counts(self):
        report = inspect_release("""
            CREATE TABLE imported AS SELECT * FROM prices;
            DROP TABLE prices;
            ALTER TABLE imported RENAME TO prices;
            UPDATE prices SET trade_date='2026-04-02' WHERE listing_id=1 AND trade_date='2026-04-03';
        """)
        self.assertEqual(report["daily_price_count"], 63)
        self.assertEqual(report["checks"]["duplicate_dates"], 1)
        self.assertTrue(report["failures"])

    def test_invalid_references_and_wrong_market_calendar(self):
        for statement in (
            "UPDATE prices SET source_id=99 WHERE listing_id=1",
            "UPDATE prices SET listing_id=99 WHERE listing_id=1",
            "UPDATE prices SET trade_date='2026-04-06' WHERE listing_id=1 AND trade_date='2026-04-03'",
        ):
            with self.subTest(statement=statement):
                self.assertTrue(inspect_release(statement)["failures"])
