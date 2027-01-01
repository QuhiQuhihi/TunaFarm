"""Temporary FunETF requests and FSC product identities for the stock screen."""

import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from tuna_farm.timing_coverage import analyze

_A = "US1234567890"
_B = "US9876543210"
_DATE = "2025-05-20"


class TimingCoverageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.fsc = self.root / "KR_ETFs_FSC_NAV_sample.sqlite"
        self.fun = self.root / "KR_ETFs_FunETF_constituents_2025-sample.sqlite"
        self.change(self.fsc, """
            CREATE TABLE etf_daily(trade_date, symbol, isin, kr_name, mic, currency);
            INSERT INTO etf_daily VALUES
                ('2025-05-20','0000J0','KR7000000010','당일 반도체','XKRX','KRW'),
                ('2025-05-20','000002','KR7000000020','당일 혁신','XKRX','KRW'),
                ('2025-05-20','000003','KR7000000030','채권','XKRX','KRW'),
                ('2025-05-20','000004','KR7000000040','분류 미확인','XKRX','KRW'),
                ('2025-05-21','0000J0','KR7000000010','미래 변경 명칭','XKRX','KRW');
        """)
        self.change(self.fun, """
            CREATE TABLE metadata(key,value);
            INSERT INTO metadata VALUES ('source','FunETF'), ('identifier_schema','2'),
                ('plan_start','2025-01-01'), ('plan_end','2025-12-31'), ('universe_snapshot','2026-01-01-a');
            CREATE TABLE products(etf_code, etf_isin, category);
            INSERT INTO products VALUES ('0000J0','KR7000000010','해외주식'),
                ('000002','KR7000000020','국내주식'), ('000003','KR7000000030','채권');
            CREATE TABLE baskets(basket_id, etf_code, request_date, status, row_count,
                                 captured_at, effective_date, review_reason);
            INSERT INTO baskets VALUES
                (1,'0000J0','2025-05-20','requested',1,'2025-05-21T06:00:00Z',NULL,NULL),
                (2,'000002','2025-05-20','requested',1,'2025-05-21T07:00:00Z',NULL,NULL),
                (3,'000003','2025-05-20','requested',1,'2025-05-21T07:00:00Z',NULL,NULL);
            CREATE TABLE rechecks(basket_id, result);
            CREATE TABLE basket_identifiers(basket_id, etf_mic, etf_has_price);
            INSERT INTO basket_identifiers VALUES(1,'XKRX',1),(2,'XKRX',1),(3,'XKRX',1);
            CREATE TABLE basket_items(basket_id, component_id, quantity, valuation, weight_pct);
            INSERT INTO basket_items VALUES (1,1,1,2,11.1),(2,2,2,4,20.5),(3,3,2,5,99.5);
            CREATE TABLE components(component_id, component_code, component_name);
            INSERT INTO components VALUES (1,'US1234567890','가상기업/Test'),(2,'US1234567890','Test'),
                                          (3,'US9876543210','다른 기업');
            CREATE TABLE component_identifiers(request_date, component_id, isin, mic, cusip, match_status,
                                               reference_symbol, ticker_check, us_lookup_ok, us_action_bounded);
            INSERT INTO component_identifiers VALUES
                ('2025-05-20',1,'US1234567890','XNAS','123456789','matched_us','ABC','exact',1,1),
                ('2025-05-20',2,'US1234567890','XNAS','123456789','matched_us','ABC','us_suffix',1,1),
                ('2025-05-20',3,'US9876543210','XNAS','987654321','matched_us','XYZ','exact',1,1);
        """)

    def change(self, path, sql):
        with closing(sqlite3.connect(path)) as db:
            db.executescript(sql)

    def report(self, day=_DATE):
        return analyze([_A, _B, _A], day, self.root)

    def test_counts_equity_baskets_and_keeps_original_percentage_and_dated_name(self):
        originals = [p.read_bytes() for p in (self.fsc, self.fun)]
        result = self.report()
        self.assertEqual((result["checked"], result["total"], result["unclassified"]), (2, 2, 1))
        self.assertEqual(result["catalog_date"], "2026-01-01")
        self.assertEqual(result["captured_through"], "2025-05-21T07:00:00Z")
        direct, absent = (result["stocks"][s] for s in (_A, _B))
        self.assertEqual((direct["count"], direct["status"], direct["name_kr"]), (2, "matched", "가상기업"))
        self.assertEqual(direct["examples"][0], dict(symbol="000002", name="당일 혁신", weight_pct=20.5))
        self.assertEqual((absent["count"], absent["status"]), (0, "not_found"))
        self.assertEqual(originals, [p.read_bytes() for p in (self.fsc, self.fun)])

    def test_conflicting_source_and_reference_and_different_symbol_are_unresolved(self):
        self.change(self.fun, """
            UPDATE components SET component_code='US9876543210' WHERE component_id=1;
            UPDATE component_identifiers SET ticker_check='different' WHERE component_id=2;
        """)
        result = self.report()["stocks"]
        for key, n in ((_A, 2), (_B, 1)):
            self.assertEqual((result[key]["pending"], result[key]["status"]), (n, "partial"))
            self.assertIsNone(result[key]["count"])
            self.assertFalse(result[key]["name_kr"])

    def test_bad_action_or_weight_and_duplicate_security_do_not_create_extra_matches(self):
        self.change(self.fun, "UPDATE component_identifiers SET us_action_bounded=0 WHERE component_id=1;")
        stock = self.report()["stocks"][_A]
        self.assertEqual((stock["status"], stock["count"], stock["pending"]), ("partial", 1, 1))
        self.change(self.fun, "UPDATE basket_items SET weight_pct=0 WHERE basket_id=2;")
        self.assertIsNone(self.report()["stocks"][_A]["count"])
        self.change(self.fun, """
            UPDATE basket_items SET weight_pct=15 WHERE basket_id=2;
            UPDATE baskets SET row_count=2 WHERE basket_id=2;
            INSERT INTO basket_items VALUES(2,2,1,3,10);
        """)
        self.assertIsNone(self.report()["stocks"][_A]["count"])

    def test_missing_product_or_incomplete_basket_blocks_zero(self):
        self.change(self.fun, "DELETE FROM baskets WHERE basket_id=1;")
        report = self.report()
        self.assertEqual((report["checked"], report["unresolved"]), (1, 1))
        self.assertEqual(report["stocks"][_A]["count"], 1)
        self.assertIsNone(report["stocks"][_B]["count"])
        self.change(self.fun, "UPDATE baskets SET row_count=2 WHERE basket_id=2;")
        self.assertEqual(self.report()["stocks"][_B]["status"], "unavailable")

    def test_different_fund_identity_and_recheck_block_request(self):
        self.change(self.fsc, "UPDATE etf_daily SET isin='KR7999999999' WHERE symbol='0000J0';")
        self.change(self.fun, "INSERT INTO rechecks VALUES (2,'changed');")
        self.assertEqual(self.report()["checked"], 0)

    def test_no_date_fallback_or_writable_snapshot(self):
        self.assertEqual(self.report("2025-05-21")["stocks"][_A]["status"], "unavailable")
        self.assertIsNone(self.report("2024-05-20")["stocks"][_A]["count"])
        self.fun.with_name(self.fun.name + "-wal").touch()
        self.assertEqual(self.report()["stocks"][_A]["status"], "unavailable")
        with self.assertRaises(ValueError):
            analyze(["ABC"], _DATE, self.root)
