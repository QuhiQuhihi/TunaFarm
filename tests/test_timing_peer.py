"""Synthetic Korean exchange sessions, listed ETF units and requested baskets."""

import sqlite3
import unittest
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from tuna_farm.timing_peer import read_peer


class TimingPeerTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.fsc = self.home / "KR_ETFs_FSC_NAV_test.sqlite"
        self.kr = self.home / "KR_stocks_ETFs_ISIN_MIC_CA_test.sqlite"
        self.fun = self.home / "KR_ETFs_FunETF_constituents_2024-test.sqlite"
        self.change(self.fsc, """
            CREATE TABLE etf_daily(trade_date,symbol,isin,mic,kr_name,currency,listed_shares,nav,net_assets);
            CREATE TABLE daily_checks(trade_date);
            CREATE TABLE nav_checks(isin,trade_date,nav_status);
            CREATE TABLE krx_nav_differences(isin,trade_date,krx_nav,krx_net_assets);
            CREATE TABLE source_anomalies(symbol,trade_date);
        """)
        self.change(self.kr, """
            CREATE TABLE kr_prices(trade_date,listing_id,symbol,isin,mic,currency,asset_type,listed_shares,split_ratio);
            CREATE TABLE ca_events(old_isin,new_isin,action_type,event_date);
        """)
        self.change(self.fun, """
            CREATE TABLE products(etf_code,etf_isin,category);
            INSERT INTO products VALUES('0161Z0','KR70161Z0000','해외주식');
            CREATE TABLE baskets(basket_id,status,row_count,review_reason,etf_code,request_date);
            INSERT INTO baskets VALUES(1,'requested',2,NULL,'0161Z0','2024-02-29');
            CREATE TABLE basket_items(basket_id);
            INSERT INTO basket_items VALUES(1),(1);
        """)
        with closing(sqlite3.connect(self.fsc)) as nav, closing(sqlite3.connect(self.kr)) as kr:
            for n in range(36):
                day = date(2024, 1, 29) + timedelta(n)
                if day.weekday() > 4 or day == date(2024, 3, 1):
                    continue
                units = 100 if n < 3 else 105 if n < 30 else 95
                price = 10 if n < 30 else 11.05
                nav.execute("INSERT INTO daily_checks VALUES(?)", (day.isoformat(),))
                nav.execute("""INSERT INTO etf_daily
                              VALUES(?,'0161Z0','KR70161Z0000','XKRX','테스트 주식','KRW',?,?,?)""",
                            (day.isoformat(), units, price, round(price*units)))
                kr.execute("""INSERT INTO kr_prices
                              VALUES(?,1,'0161Z0','KR70161Z0000','XKRX','KRW','ETF',?,NULL)""",
                           (day.isoformat(), units))
            nav.commit()
            kr.commit()

    def change(self, path, sql):
        with closing(sqlite3.connect(path)) as db:
            db.executescript(sql)

    def read(self):
        return read_peer("0161Z0", ["2024-03-01"], self.home)["points"][0]

    def test_anchor_holiday_signed_unit_changes_and_requested_basket(self):
        before = [path.read_bytes() for path in (self.fsc, self.kr, self.fun)]
        result = read_peer("0161Z0", ["2024-02-27", "2024-03-01"], self.home)
        self.assertEqual(result["name"], "테스트 주식")
        self.assertEqual(len(result["sources"]), 3)
        first, point = result["points"]
        self.assertIsNone(first["flow"])
        self.assertEqual(point["date"], "2024-02-29")
        self.assertEqual(point["start"], "2024-01-29")
        self.assertEqual(point["flow"], -60.50)  # +5 × 10 and -10 × 11.05
        self.assertEqual(point["requested"], "2024-02-29")
        self.assertEqual(point["status"], "requested")
        self.assertEqual(point["components"], 2)
        self.assertEqual(before, [path.read_bytes() for path in (self.fsc, self.kr, self.fun)])

    def test_date_missing_or_unit_conflict_or_split_blocks_whole_month(self):
        for change in ("UPDATE kr_prices SET split_ratio=2", "UPDATE kr_prices SET listed_shares=99",
                       "UPDATE kr_prices SET isin='UNCONFIRMED'", "DELETE FROM kr_prices"):
            with self.subTest(change=change):
                before = self.kr.read_bytes()
                self.change(self.kr, change + " WHERE trade_date='2024-02-08'")
                point = self.read()
                self.assertIsNone(point["flow"])
                self.assertTrue(point["reason"])
                self.assertEqual(point["components"], 2)
                self.kr.write_bytes(before)

    def test_source_conflict_and_no_implicit_comparison(self):
        self.change(self.fsc, "INSERT INTO krx_nav_differences VALUES('KR70161Z0000','2024-02-29',11,0)")
        result = read_peer("0161Z0", ["2024-03-01"], self.home)
        self.assertTrue(result["issues"])
        self.assertEqual(result["points"][0]["flow"], -60.50)
        self.change(self.fsc, "UPDATE krx_nav_differences SET krx_net_assets=1000")
        self.assertIsNone(self.read()["flow"])
        with self.assertRaises(ValueError):
            read_peer("", ["2024-03-01"], self.home)
        with self.assertRaises(ValueError):
            read_peer("../123", ["2024-03-01"], self.home)

    def test_basket_not_used_as_holdings_or_flow(self):
        self.change(self.fun, "DELETE FROM basket_items")
        point = self.read()
        self.assertEqual(point["status"], "review")
        self.assertIsNone(point["components"])
        self.assertEqual(point["flow"], -60.50)
        self.change(self.fun, "DELETE FROM baskets")
        self.assertEqual(self.read()["status"], "missing")
        self.assertEqual(self.read()["flow"], -60.50)
        self.change(self.fun, "UPDATE products SET category='레버리지/인버스'")
        self.assertIsNone(self.read()["flow"])

    def test_anomalies_and_class_change_are_withheld(self):
        self.change(self.fsc, "INSERT INTO source_anomalies VALUES('0161Z0','2024-02-15')")
        self.assertIsNone(self.read()["flow"])
        self.change(self.fsc, "DELETE FROM source_anomalies")
        self.change(self.kr, "INSERT INTO ca_events VALUES('KR70161Z0000','ANOTHER','conversion','2024-02-05')")
        self.assertIsNone(self.read()["flow"])
