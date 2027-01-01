"""Verify optional market candles against a temporary audited history release."""

import sqlite3
import unittest
from contextlib import closing, contextmanager
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from history_fixture import END, START, create_snapshot

from tuna_farm import explorer_quotes as quotes
from tuna_farm.history import register


class ExplorerQuotesTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.home = folder / "history"
        self.db = folder / "quotes.sqlite"
        create_snapshot(self.db)
        self.change("""
            ALTER TABLE etf_master ADD COLUMN symbol TEXT;
            ALTER TABLE etf_master ADD COLUMN isin TEXT;
            UPDATE etf_master SET symbol='000001',isin='KR7000001000' WHERE listing_id=1;
        """)

    def change(self, sql):
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript(sql)

    def fund(self, *days):
        report = register(self.db, self.home)
        self.assertFalse(report["failures"])
        return {"id": "000001", "isin": "KR7000001000", "listing_id": 1, "currency": "KRW",
                "date": END, "listing_date": START, "stale": False, "history_stale": False,
                "audit_id": report["audit_id"], "market_snapshot_id": report["release"]["snapshot_id"],
                "nav": [{"date": day, "nav": 99, "close": 101} for day in days or [END]]}

    def assert_withheld(self, row):
        for key in ("open", "high", "low", "volume"):
            self.assertIsNone(row[key])
        self.assertEqual(row["nav"], 99)

    def test_only_verified_raw_closes_on_the_same_day(self):
        self.change("""
            UPDATE prices SET flags=36,adjusted_close=NULL,adjustment_factor=NULL
                WHERE listing_id=1 AND trade_date='2026-04-01';
            UPDATE prices SET flags=2 WHERE listing_id=1 AND trade_date='2026-04-02';
            UPDATE prices SET flags=1,volume=0 WHERE listing_id=1 AND trade_date='2026-04-03';
            UPDATE prices SET flags=8 WHERE listing_id=1 AND trade_date='2026-04-07';
            UPDATE prices SET flags=16 WHERE listing_id=1 AND trade_date='2026-04-08';
            UPDATE prices SET flags=64 WHERE listing_id=1 AND trade_date='2026-04-09';
        """)
        fund = self.fund(*(f"2026-04-{day:02d}" for day in range(1, 12)), END)
        rows = fund["nav"]
        rows[9]["close"] = None
        rows[-1]["close"] = 102
        quotes.enrich([fund], self.home)
        self.assertEqual(rows[0], {"date": START, "nav": 99, "close": 101,
                                   "open": 100, "high": 102, "low": 98, "volume": 100})
        for row in rows[1:]:
            self.assert_withheld(row)
        self.assertIsNone(rows[9]["close"])
        self.assertEqual(rows[-1]["close"], 102)

    def test_zero_volume_is_not_a_missing_count_or_a_traded_candle(self):
        self.change("UPDATE prices SET flags=1,volume=0 WHERE listing_id=1 AND trade_date='2026-04-03'")
        fund = self.fund("2026-04-03")
        row = fund["nav"][0]
        row["close"] = None
        quotes.enrich([fund], self.home)
        self.assertEqual(row["volume"], 0)
        self.assertTrue(all(row[k] is None for k in ("open", "high", "low", "close")))

    def test_one_release_and_distinct_identity_checks(self):
        good = self.fund()
        others = [{**deepcopy(good), k: v} for k, v in (
            ("isin", "other"), ("listing_id", 2), ("id", "000003"), ("currency", "USD"),
            ("market_snapshot_id", "other"), ("audit_id", "other"), ("stale", True), ("history_stale", True),
            ("date", "2026-05-01"), ("listing_date", "2026-05-01"))]
        with patch.object(quotes, "snapshot", wraps=quotes.snapshot) as opened:
            quotes.enrich([good, *others], self.home)
            opened.assert_called_once()
        self.assertEqual(good["nav"][0]["volume"], 300)
        for fund in others:
            self.assert_withheld(fund["nav"][0])

    def test_unadjusted_prices_do_not_bridge_a_split(self):
        self.change("""
            INSERT INTO etf_splits VALUES(1,1,'000001.XKRX','2026-04-30',2,1,2);
            UPDATE metadata SET value='1' WHERE key='etf_splits';
            UPDATE etf_event_coverage SET result='reported' WHERE listing_id=1 AND event_family='split';
            UPDATE etf_master SET split_status='reported' WHERE listing_id=1;
        """)
        fund = self.fund("2026-04-29", END)
        quotes.enrich([fund], self.home)
        self.assert_withheld(fund["nav"][0])
        self.assertEqual(fund["nav"][1]["volume"], 300)

    def test_stale_missing_or_replaced_release_clears_previous_candles(self):
        fund = self.fund()
        quotes.enrich([fund], self.home)
        self.assertEqual(fund["nav"][0]["open"], 100)
        self.change("UPDATE prices SET volume=17 WHERE listing_id=1")
        quotes.enrich([fund], self.home)
        self.assert_withheld(fund["nav"][0])
        fund = self.fund()
        self.assertTrue(register(self.db.parent / "missing.sqlite", self.home)["failures"])
        quotes.enrich([fund], self.home)
        self.assert_withheld(fund["nav"][0])
        quotes.enrich([fund], self.home / "missing")
        self.assert_withheld(fund["nav"][0])

    def test_snapshot_exit_must_pass_before_publication(self):
        fund = self.fund()
        original = quotes.snapshot

        @contextmanager
        def changed(*args):
            with original(*args) as data:
                yield data
            raise ValueError("release changed during read")

        with patch.object(quotes, "snapshot", changed):
            quotes.enrich([fund], self.home)
        self.assert_withheld(fund["nav"][0])
