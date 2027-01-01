"""The timing reader uses only a synthetic copy of the delivery schema in these tests."""

import hashlib
import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tuna_farm import timing_data as data


DAYS = ["2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05"]


class TimingDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.home / "US_stocks_ETFs_CUSIP_ISIN_MIC_CA_2024-01-02_2024-01-05.sqlite"
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE periods(listing_id PRIMARY KEY,symbol,mic,country,currency,asset_type,isin,cusip);
                CREATE TABLE identifier_periods(period_id PRIMARY KEY,listing_id,symbol,mic,currency,
                                                asset_type,isin,cusip,first_session,last_session);
                CREATE TABLE prices(listing_id,period_id,trade_date,open,high,low,close,adjusted_close,
                                    adjustment_factor,lookup_ok,action_bounded);
                CREATE INDEX dates ON prices(trade_date);
            """)
            for i, s in enumerate((*data.EQUITY, "DBC", "OTHER"), start=1):
                mic = "XNAS" if s == "QQQ" else "ARCX"
                cusip = f"FAKE{i:05}"
                code = "US" + cusip + "0"
                if s == "DBC":
                    cusip, code = None, None
                identity = (s, mic, "USD", "Commodity ETP" if s == "DBC" else "ETF", code, cusip)
                db.execute("INSERT INTO periods VALUES(?,?,?,'US',?,?,?,?)", (i, *identity))
                db.execute("INSERT INTO identifier_periods VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (i, i, *identity, DAYS[0], DAYS[-1]))
                db.executemany("INSERT INTO prices VALUES(?,?,?,100,102,99,100,50,2,1,1)",
                               ((i, i, day) for day in DAYS))
            db.commit()

    def change(self, sql):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(sql)

    def test_env_override_readonly_and_digest_cache_invalidation(self):
        original = self.path.read_bytes()
        with patch.dict(os.environ, {"TUNA_FARM_DELIVERY": str(self.home)}):
            panel = data.load_panel()
            self.assertEqual(panel["snapshot"], hashlib.sha256(original).hexdigest())
            self.assertEqual(panel["source"], self.path.name)
            self.assertTrue(panel["retrospective_only"])
            self.assertIsNone(panel["available_at"])
            self.assertEqual(panel["dates"], DAYS)
            self.assertEqual(panel["coverage"]["strict"], 4)
            self.assertEqual(panel["coverage"]["returns"], 3)
            self.assertEqual(panel["prices"]["SPY"], [50] * 4)
            self.assertEqual(panel["prices"]["DBC"], [None] * 4)
            self.assertTrue(any("DBC" in m and "CUSIP" in m for m in panel["issues"]))
            panel["prices"]["SPY"][0] = -1
            self.assertEqual(data.load_panel()["prices"]["SPY"][0], 50)
            self.assertEqual(original, self.path.read_bytes())
            self.change("UPDATE prices SET adjusted_close=0 WHERE listing_id=1 AND trade_date='2024-01-02'")
            changed = data.load_panel()
            self.assertNotEqual(changed["snapshot"], panel["snapshot"])
            self.assertIsNone(changed["prices"]["SPY"][0])

    def test_shared_bad_date_and_separate_corporate_action_review(self):
        self.change("""
            UPDATE prices SET open=103 WHERE trade_date='2024-01-03' AND listing_id IN (1,2);
            UPDATE prices SET action_bounded=0 WHERE trade_date='2024-01-05' AND listing_id=3;
        """)
        panel = data.load_panel(self.home)
        self.assertEqual(panel["coverage"]["basic"], 3)
        self.assertEqual(panel["coverage"]["strict"], 2)
        self.assertEqual(panel["coverage"]["returns"], 0)
        self.assertEqual(panel["prices"]["SPY"], [50, None, 50, 50])
        self.assertEqual(panel["prices"]["QQQ"], [50, 50, 50, None])
        self.assertEqual(panel["prices"]["IWM"], [50] * 4)

    def test_all_selected_missing_no_compressed_calendar(self):
        self.change("DELETE FROM prices WHERE trade_date='2024-01-04' AND listing_id<=15")
        panel = data.load_panel(self.home)
        self.assertEqual(panel["dates"], DAYS)
        self.assertEqual(panel["prices"]["SPY"], [50, 50, None, 50])
        self.assertEqual(panel["coverage"]["returns"], 1)

    def test_dated_identifier_mic_interval_and_adjustment_checks(self):
        self.change("""
            UPDATE identifier_periods SET mic='XNAS' WHERE symbol='SPY';
            UPDATE identifier_periods SET first_session='2024-01-03' WHERE symbol='RSP';
            UPDATE identifier_periods SET cusip='XXXXXXXXX' WHERE symbol='QQQ';
            UPDATE prices SET lookup_ok=NULL WHERE listing_id=4 AND trade_date='2024-01-03';
            UPDATE prices SET adjustment_factor=1 WHERE listing_id=4 AND trade_date='2024-01-04';
            UPDATE prices SET period_id=1 WHERE listing_id=4 AND trade_date='2024-01-05';
        """)
        values = data.load_panel(self.home)["prices"]
        self.assertEqual(values["SPY"], [None] * 4)
        self.assertEqual(values["QQQ"], [None] * 4)
        self.assertEqual(values["RSP"], [None, 50, 50, 50])
        self.assertEqual(values["IWM"], [50, None, None, None])

    def test_duplicated_listing_and_quote_withheld_per_symbol(self):
        self.change("""
            INSERT INTO periods SELECT 100,symbol,mic,country,currency,asset_type,isin,cusip
            FROM periods WHERE symbol='SPY';
            INSERT INTO prices SELECT * FROM prices WHERE listing_id=2 AND trade_date='2024-01-02';
        """)
        panel = data.load_panel(self.home)
        self.assertEqual(panel["prices"]["SPY"], [None] * 4)
        self.assertEqual(panel["prices"]["RSP"], [None] * 4)
        self.assertEqual(panel["prices"]["IWM"], [50] * 4)

    def test_only_one_closed_local_source_and_no_fallback(self):
        with self.assertRaises(ValueError):
            data.load_panel(self.home / "missing")
        other = self.home / "US_stocks_ETFs_CUSIP_ISIN_MIC_CA_other.sqlite"
        other.touch()
        with self.assertRaises(ValueError):
            data.load_panel(self.home)
        other.unlink()
        data.load_panel(self.home)
        self.path.with_name(self.path.name + "-wal").touch()
        with self.assertRaises(ValueError):
            data.load_panel(self.home)
