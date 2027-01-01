"""No live accounts, market paths or external requests."""

import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from history_fixture import END, START, create_snapshot

from tuna_farm import history
from tuna_farm import theme_market as market


class ThemeMarketTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.home, self.db = root / "audit", root / "quotes.sqlite"
        create_snapshot(self.db)
        self.change("""
            ALTER TABLE listings ADD COLUMN name TEXT;
            ALTER TABLE listings ADD COLUMN reference_name TEXT;
            ALTER TABLE etf_master ADD COLUMN provider TEXT;
            UPDATE listings SET name='Test Semiconductor',reference_name='예시 반도체' WHERE listing_id=1;
            UPDATE listings SET name='Overseas Equity' WHERE listing_id=2;
            UPDATE listings SET name='New Stock',identifier='ABC.XNAS',mic='XNAS',symbol='ABC',country='US',
                                currency='USD' WHERE listing_id=3;
            UPDATE stock_master SET identifier='ABC.XNAS',country='US',currency='USD' WHERE listing_id=3;
            UPDATE prices SET trade_date='2026-04-06' WHERE trade_date='2026-04-03' AND listing_id=3;
            UPDATE metadata SET value='1' WHERE key='kr_final_session_quotes';
            UPDATE metadata SET value='2' WHERE key='us_final_session_quotes';
            UPDATE etf_master SET provider=CASE WHEN country='US' THEN 'Foreign provider' ELSE '국내 타사' END;
        """)

    def change(self, sql):
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript(sql)

    def accept(self):
        report = history.register(self.db, self.home)
        self.assertFalse(report["failures"])
        return report["audit_id"]

    def read(self, ids=(1, 2, 3), start=START, end=None, **kwargs):
        return market.read(ids, start, end, home=self.home, **kwargs)

    def test_search_listing_identity_and_korean_names(self):
        self.accept()
        kr, = market.inventory(home=self.home, query="반도체", country="KR", asset_type="ETF")
        self.assertEqual((kr["name"], kr["raw_name"]), ("예시 반도체", "Test Semiconductor"))
        self.assertEqual(kr["identifier"], "000001.XKRX")
        us = market.inventory(home=self.home, symbols=["abc", "Test.Arcx"], country="US")
        self.assertEqual([i["listing_id"] for i in us], [2, 3])
        self.assertEqual(market.inventory(home=self.home, symbols="00000"), [])

    def test_one_verified_read_distinct_calendars_raw_values_and_no_publication_assumption(self):
        audit = self.accept()
        before = self.db.read_bytes()
        with patch.object(market, "snapshot", wraps=market.snapshot) as opened:
            data = self.read(audit_id=audit)
            opened.assert_called_once()
        self.assertEqual(before, self.db.read_bytes())
        self.assertEqual(data["audit_id"], audit)
        self.assertTrue(data["retrospective_only"])
        self.assertIn("2026-04-03", data["calendars"]["KR"])
        self.assertNotIn("2026-04-03", data["calendars"]["US"])
        self.assertEqual(data["items"][3]["asset_type"], "Stock")
        for item in data["items"].values():
            self.assertEqual(item["usable_count"], 21)
            self.assertEqual([x["trade_date"] for x in item["observations"]], data["calendars"][item["country"]])
            first = item["observations"][0]
            self.assertEqual((first["close"], first["adjusted_close"], first["volume"], first["value"]),
                             (101, 101, 100, 10100))
            self.assertIsNone(first["available_at"])
            self.assertIsNone(first["split_ratio"])

    def test_missing_and_bad_adjustment_are_not_dropped_or_repaired(self):
        self.change("""
            DELETE FROM prices WHERE listing_id=1 AND trade_date='2026-04-09';
            UPDATE etf_master SET price_count=20 WHERE listing_id=1;
            UPDATE listings SET row_count=20 WHERE listing_id=1;
            UPDATE metadata SET value='41' WHERE key='etf_price_count';
            UPDATE metadata SET value='62' WHERE key='daily_price_count';
            UPDATE prices SET adjusted_close=NULL,flags=4 WHERE listing_id=2 AND trade_date='2026-04-09';
            UPDATE prices SET flags=1,volume=0 WHERE listing_id=3 AND trade_date='2026-04-09';
        """)
        self.accept()
        rows = self.read(start="2026-04-09", end="2026-04-09")["items"]
        absent, bad, zero = (rows[k]["observations"][0] for k in (1, 2, 3))
        self.assertEqual(absent["status"], "missing")
        self.assertIsNone(absent["close"])
        self.assertIsNone(bad["adjusted_close"])
        self.assertTrue(bad["close_usable"])
        self.assertEqual(zero["volume"], 0)
        self.assertIsNone(zero["value"])
        self.assertFalse(any(r["usable"] for r in (absent, bad, zero)))

    def test_no_house_products_or_unconfirmed_providers(self):
        self.change("""
            UPDATE etf_master SET provider='한국투자신탁운용(주)' WHERE listing_id=1;
            UPDATE etf_master SET provider=NULL WHERE listing_id=2;
        """)
        self.accept()
        self.assertEqual(market.inventory(home=self.home, asset_type="ETF"), [])
        for ids in ((1,), (2,), (2, 3), (), (3, 3), (True,), (999,)):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                self.read(ids)
        self.assertEqual(self.read([3])["items"][3]["usable_count"], 21)

    def test_split_is_disclosed_without_reapplying_and_cash_coverage_is_dated(self):
        self.change("""
            INSERT INTO etf_splits VALUES(1,1,'000001.XKRX','2026-04-24',2,1,2);
            UPDATE metadata SET value='1' WHERE key='etf_splits';
            UPDATE etf_event_coverage SET result='reported' WHERE listing_id=1 AND event_family='split';
            UPDATE etf_master SET split_status='reported' WHERE listing_id=1;
            UPDATE etf_event_coverage SET start_date='2026-04-29' WHERE listing_id=2 AND event_family='dividend';
        """)
        self.accept()
        rows = self.read()["items"]
        event, = [r for r in rows[1]["observations"] if r["split_ratio"] is not None]
        self.assertEqual((event["trade_date"], event["split_ratio"], event["adjusted_close"]), ("2026-04-24", 2, 101))
        self.assertEqual(rows[2]["usable_count"], 2)
        self.assertFalse(rows[2]["observations"][0]["dividend_covered"])

    def test_reject_digest_change_stale_registry_and_out_of_range_dates(self):
        self.accept()
        for start, end in ((END, START), (START, "2026-05-01"), ("2026-04-04", "2026-04-05")):
            with self.assertRaises(ValueError):
                self.read(start=start, end=end)
        self.change("UPDATE prices SET volume=777 WHERE listing_id=1;")
        with self.assertRaises(ValueError):
            self.read()
        self.accept()
        history.register(self.db.parent / "missing.sqlite", self.home)
        with self.assertRaises(ValueError):
            market.inventory(home=self.home)
