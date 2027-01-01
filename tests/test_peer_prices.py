"""The date range is fixed to the ACE snapshot even when the two venues have different holidays."""

import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from history_fixture import END, create_snapshot

from tuna_farm import peer_prices
from tuna_farm.history import register

_KR, _US = "000001.XKRX", "TEST.ARCX"


class PeerPriceTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.home = folder / "history"
        self.db = folder / "quotes.sqlite"
        create_snapshot(self.db)

    def change(self, sql):
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript(sql)

    def accept(self):
        report = register(self.db, self.home)
        self.assertFalse(report["failures"])
        self.check = {"audit_id": report["audit_id"], "market_snapshot_id": report["release"]["snapshot_id"]}

    def read(self, n=10, day=END, ids=(_KR, _US)):
        return peer_prices.read(self.home, self.check, day, ids, n)

    def test_cache_and_dated_fee_metadata(self):
        self.change("""
            ALTER TABLE etf_master ADD COLUMN fee_pct REAL;
            ALTER TABLE etf_master ADD COLUMN fee_type TEXT;
            UPDATE etf_master SET fee_pct=0.3,fee_type='총보수';
            UPDATE etf_master SET fee_as_of='2026-05-01' WHERE listing_id=2;
        """)
        self.accept()
        with patch.object(peer_prices, "snapshot", wraps=peer_prices.snapshot) as opened:
            kr = self.read()[_KR]
            self.assertEqual((kr["fee_pct"], kr["fee_as_of"], kr["fee_type"]), (0.3, END, "총보수"))
            kr["prices"][0] = 0
            self.assertEqual(self.read(ids=[_US, _KR, _KR])[_KR]["prices"][0], 101)
            full = self.read(20)
            self.assertEqual(opened.call_count, 1)
        self.assertIsNone(full[_US]["fee_pct"])
        self.assertIsNone(full[_US]["fee_type"])
        self.assertIn("2026-04-03", full[_KR]["dates"])
        self.assertNotIn("2026-04-03", full[_US]["dates"])
        self.assertEqual(full[_US]["dates"][0], full[_KR]["dates"][0])
        self.assertEqual(full[_US]["dates"][-1], full[_KR]["dates"][-1])

    def test_short_periods_and_holidays_never_shift_the_window(self):
        self.accept()
        short = self.read(60)[_KR]
        self.assertEqual((short["count"], short["prices"], short["dates"]), (21, [], []))
        self.assertIn("부족", short["issue"])
        april = self.read(10, day="2026-04-20")
        self.assertEqual(april[_KR]["dates"][0], "2026-04-03")
        self.assertEqual(april[_KR]["count"], 11)
        self.assertIn("불일치", april[_US]["issue"])
        self.assertFalse(april[_US]["prices"])
        self.assertFalse(april[_US]["dates"])

    def test_missing_adjustment_and_invalid_listing(self):
        self.change("""
            UPDATE prices SET adjusted_close=NULL,flags=4 WHERE listing_id=1 AND trade_date='2026-04-22';
            UPDATE prices SET flags=1,volume=0 WHERE listing_id=1 AND trade_date='2026-04-29';
        """)
        self.accept()
        data = self.read(ids=[_KR, _US, "000003.XKRX", "ABCD.XNAS"])
        self.assertEqual(data[_KR]["count"], 9)
        self.assertEqual(data[_US]["count"], 11)
        for key in (_KR, "000003.XKRX", "ABCD.XNAS"):
            self.assertTrue(data[key]["issue"])
            self.assertEqual((data[key]["dates"], data[key]["prices"]), ([], []))
        self.assertEqual(data[_US]["issue"], "")
        self.assertEqual(data[_KR]["listing_id"], 1)
        self.assertIsNone(data["000003.XKRX"]["listing_id"])

    def test_a_young_fund_can_use_its_short_window_without_splicing(self):
        self.change("""
            DELETE FROM prices WHERE listing_id=1 AND trade_date<'2026-04-09';
            UPDATE listings SET first_date='2026-04-09', range_start='2026-04-09',row_count=16 WHERE listing_id=1;
            UPDATE etf_master SET price_count=16 WHERE listing_id=1;
            UPDATE metadata SET value='37' WHERE key='etf_price_count';
            UPDATE metadata SET value='58' WHERE key='daily_price_count';
            UPDATE etf_event_coverage SET start_date='2026-04-09' WHERE listing_id=1;
        """)
        self.accept()
        self.assertEqual(self.read(10)[_KR]["count"], 11)
        self.assertEqual(self.read(10)[_KR]["issue"], "")
        short = self.read(20)[_KR]
        self.assertEqual((short["count"], short["prices"], short["dates"]), (16, [], []))
        self.assertIn("부족", short["issue"])

    def test_split_not_applied_twice_and_incomplete_event_history_blocked(self):
        self.change("""
            INSERT INTO etf_splits VALUES(1,1,'000001.XKRX','2026-04-24',2,1,2);
            UPDATE metadata SET value='1' WHERE key='etf_splits';
            UPDATE etf_event_coverage SET result='reported' WHERE listing_id=1 AND event_family='split';
            UPDATE etf_master SET split_status='reported' WHERE listing_id=1;
            UPDATE etf_event_coverage SET start_date='2026-04-29' WHERE listing_id=2 AND event_family='dividend';
        """)
        self.accept()
        rows = self.read()
        self.assertEqual(rows[_KR]["prices"], [101] * 11)
        self.assertIn("분배금", rows[_US]["issue"])
        self.assertFalse(rows[_US]["prices"])

    def test_registry_digest_and_cache_cannot_be_bypassed(self):
        self.accept()
        self.assertEqual(self.read()[_KR]["issue"], "")
        with patch.dict(self.check, market_snapshot_id="different"), self.assertRaises(ValueError):
            self.read()
        with self.assertRaises(ValueError):
            self.read(7)
        with self.assertRaises(ValueError):
            self.read(day="2026-04-06")
        self.change("UPDATE prices SET volume=99 WHERE listing_id=1")
        with self.assertRaises(ValueError):
            self.read()
        self.accept()
        self.assertTrue(register(self.home.parent / "missing.sqlite", self.home)["failures"])
        with self.assertRaises(ValueError):
            self.read()
