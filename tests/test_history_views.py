"""Exercise the same historical projections FINOS and OpenBB consume."""

import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from history_fixture import END, START, create_snapshot

from tuna_farm.history import register, screen
from tuna_farm.history_views import HistoryViews


class HistoryViewTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "history"
        self.path = self.home.parent / "data" / "history.sqlite"
        self.path.parent.mkdir()
        create_snapshot(self.path)
        self.views = HistoryViews(self.home)

    def change(self, sql, source=None):
        with closing(sqlite3.connect(source or self.path)) as db:
            db.executescript("PRAGMA foreign_keys=ON; " + sql)

    def accept(self, source=None):
        report = register(source or self.path, self.home)
        self.assertFalse(report["failures"])
        return report["audit_id"]

    def get(self, slug, **params):
        data = self.views.get(slug, params)
        text = json.dumps(data, allow_nan=False)
        for private in ("source_file", "prior_source_file", "coverage_exceptions", "withheld_cash_days",
                        "history.sqlite", "secret-release", "failures"):
            self.assertNotIn(private, text)
        self.assertEqual(data["data_kind"], "historical")
        self.assertTrue(data["retrospective_only"])
        return data

    def test_quality_dates_coverage_and_cash_references(self):
        self.change("""
            DELETE FROM prices WHERE listing_id=1 AND trade_date IN ('2026-04-07','2026-04-08');
            UPDATE listings SET row_count=19 WHERE listing_id=1;
            UPDATE etf_master SET price_count=19 WHERE listing_id=1;
            UPDATE prices SET adjustment_factor=NULL WHERE listing_id=1 AND trade_date='2026-04-09';
            DELETE FROM prices WHERE listing_id=3;
            UPDATE listings SET first_date=NULL,last_date=NULL,row_count=0 WHERE listing_id=3;
            UPDATE stock_master SET price_count=0;
            UPDATE metadata SET value='40' WHERE key IN ('etf_price_count','daily_price_count');
            UPDATE metadata SET value='1' WHERE key='kr_final_session_quotes';
            UPDATE metadata SET value='0' WHERE key='stock_price_count';
            UPDATE etf_master SET dividend_status='reported' WHERE listing_id=1;
            UPDATE etf_event_coverage SET result='reported' WHERE event_family='dividend' AND listing_id=1;
            INSERT INTO etf_dividends VALUES (1,1,'000001.XKRX','2026-04-28','KRW',20),
                                             (2,1,'000001.XKRX','2026-04-28','KRW',30);
            INSERT INTO etf_distribution_days VALUES(1, '000001.XKRX', '2026-04-28','KRW',2,NULL,1);
            UPDATE metadata SET value='2' WHERE key='etf_distributions';
        """)
        self.accept()
        quality = self.get("quality")
        self.assertEqual(quality["issue_counts"],
                         {"gap": 2, "unpriced": 1, "adjustment": 1, "etf_cash": 1, "stock_cash": 0})
        self.assertEqual([r["date"] for r in quality["rows"]], ["2026-04-08", "2026-04-07"])
        self.assertEqual(quality["daily_price_count"], 40)
        unpriced = self.get("quality", issue="unpriced")["rows"][0]
        self.assertEqual((unpriced["listing_id"], unpriced["range_start"], unpriced["range_end"]), (3, START, END))
        self.assertEqual(self.get("quality", issue="adjustment")["rows"][0]["incomplete_adjustment_pairs"], 1)
        cash = self.get("quality", issue="etf_cash")["rows"][0]
        self.assertEqual((cash["identifier"], cash["date"], cash["components"]), ("000001.XKRX", "2026-04-28", 2))
        item = self.get("security", listing="1")["item"]
        self.assertIsNone(item["cash_events"][0]["cash_per_share"])
        self.assertEqual(item["status"], "unresolved")
        self.assertIsNone(item["vs_prior_mean"])
        self.assertIsNone(self.get("security", listing="3")["item"]["current_volume"])

    def test_market_matches_inspector_and_dated_cli_screen(self):
        self.change("""
            UPDATE prices SET volume=0,flags=1 WHERE listing_id=1 AND trade_date>='2026-04-29';
            ALTER TABLE listings ADD COLUMN name TEXT;
            UPDATE listings SET name='My Fund' WHERE listing_id=1;
        """)
        chosen = self.accept()
        market = self.get("market", filter="zero", search="my fun")
        self.assertEqual(market["audit_id"], chosen)
        self.assertEqual(market["counts"], {"ok": 0, "review": 1, "unresolved": 0})
        self.assertEqual((market["zero_count"], market["zero_today_count"], market["recurring_zero_count"]), (1, 1, 1))
        row = market["rows"][0]
        self.assertEqual(row["name"], "My Fund")
        self.assertEqual(row["current_volume"], 0)
        item = self.get("security", listing="000001.XKRX")["item"]
        self.assertEqual(len(row["trace"]), 21)
        self.assertEqual(row["trace"], [{k: obs[k] for k in ("trade_date", "volume", "source_id", "status", "flags")}
                                        for obs in item["observations"]])
        cli = screen(home=self.home, market="KR", day=END)["items"][0]
        self.assertNotIn("trace", cli)
        self.assertEqual(row["session_status"], cli["session_status"])
        self.assertEqual(row["vs_prior_mean"], item["vs_prior_mean"])
        self.assertEqual(self.get("market", filter="ok")["filtered_count"], 0)
        self.assertEqual(self.get("market", market="US", filter="all")["rows"][0]["identifier"], "TEST.ARCX")
        early = self.get("market", date="2026-04-28", filter="all")
        self.assertEqual(early["zero_today_count"], 0)
        self.assertEqual(early["rows"][0]["trace"][-1]["trade_date"], "2026-04-28")
        self.assertEqual(early["rows"][0]["status"], "unresolved")

    def test_ranking_pagination_and_mutable_client_are_isolated(self):
        self.change("""
            INSERT INTO listings VALUES(4,'MORE.XKRX','MORE','XKRX','KR','KRW','ETF','matched',
                                        '2026-04-01','2026-04-30','2026-04-01','2026-04-30',21,1);
            INSERT INTO etf_master VALUES(4,'MORE.XKRX','KR','KRW',21,'none_reported','none_reported',
                                          NULL,NULL,NULL,NULL,NULL);
            INSERT INTO etf_event_coverage SELECT 4,event_family,start_date,end_date,result
                FROM etf_event_coverage WHERE listing_id=1;
            INSERT INTO prices SELECT 4,trade_date,open,high,low,close,volume,adjusted_close,adjustment_factor,
                                      flags,source_id FROM prices WHERE listing_id=1;
            UPDATE prices SET volume=400 WHERE listing_id=4 AND trade_date='2026-04-30';
            UPDATE metadata SET value='84' WHERE key='daily_price_count';
            UPDATE metadata SET value='63' WHERE key='etf_price_count';
            UPDATE metadata SET value='3' WHERE key IN ('etf_listings','kr_final_session_quotes');
        """)
        self.accept()
        with patch("tuna_farm.history_views._PAGE_SIZE", 1):
            first = self.get("market", filter="high")
            self.assertEqual((first["pages"], first["rows"][0]["listing_id"]), (2, 4))
            first["rows"][0]["issues"].append("client changed this")
            first["rows"][0]["trace"].clear()
            last = self.get("market", filter="high", page="7")
            self.assertEqual((last["page"], last["rows"][0]["listing_id"]), (2, 1))
            low = self.get("market", filter="low", page="2")["rows"][0]
            self.assertEqual(low["listing_id"], 4)
            self.assertFalse(low["issues"])
            self.assertEqual(len(low["trace"]), 21)
            self.assertEqual(self.get("market", filter="all", search="more.")["filtered_count"], 1)
            self.assertEqual(self.get("market", filter="all", search="nothing")["filtered_count"], 0)

    def test_missing_and_conflicted_observations_do_not_qualify(self):
        self.change("""
            UPDATE prices SET flags=64 WHERE listing_id=1 AND trade_date='2026-04-30';
            UPDATE etf_master SET split_status='reported' WHERE listing_id=2;
            UPDATE etf_event_coverage SET result='reported' WHERE listing_id=2 AND event_family='split';
            INSERT INTO etf_splits VALUES(1,2,'TEST.ARCX','2026-04-29',3,1,3);
            UPDATE metadata SET value='1' WHERE key='etf_splits';
        """)
        self.accept()
        row = self.get("market")["rows"][0]
        self.assertIsNone(row["current_volume"])
        self.assertEqual(row["trace"][-1]["status"], "disputed")
        self.assertEqual(self.get("market", filter="high")["filtered_count"], 0)
        security = self.get("security", listing="2")["item"]
        self.assertEqual(security["splits"], [{"ex_date": "2026-04-29", "numerator": 3, "denominator": 1,
                                               "split_ratio": 3}])
        self.assertIsNone(security["vs_prior_mean"])
        self.assertFalse(self.get("security", listing="2", date="2026-04-28")["item"]["splits"])
        self.assertEqual(self.get("security", listing="UNKNOWN.XKRX")["status"], "unresolved")

    def test_warm_cache_respects_failed_and_successful_refresh_and_pinning(self):
        chosen = self.accept()
        original = self.get("market", filter="all")
        failed = register(self.path.parent / "secret-release", self.home)
        self.assertEqual(failed["status"], "failed")
        stale = self.get("market", filter="all")
        self.assertEqual(stale["status"], "review")
        self.assertEqual(stale["audit_id"], chosen)
        self.assertIn(failed["audit_id"], stale["warnings"][0])
        with self.assertRaises(ValueError):
            self.get("quality", audit_id=failed["audit_id"])
        newer = self.path.parent / "new.sqlite"
        newer.write_bytes(self.path.read_bytes())
        self.change("UPDATE prices SET volume=600 WHERE listing_id=1 AND trade_date='2026-04-30'", newer)
        new_id = self.accept(newer)
        current = self.get("market", filter="all")
        self.assertEqual(current["audit_id"], new_id)
        self.assertEqual(current["rows"][0]["current_volume"], 600)
        self.assertFalse(current["warnings"])
        earlier = self.get("market", filter="all", audit_id=chosen)
        self.assertIn("pinned", earlier["warnings"][0])
        self.assertEqual(earlier["rows"], original["rows"])

    def test_warm_cache_rejects_changed_bytes_and_open_sidecars(self):
        self.accept()
        self.get("market")
        self.get("quality")
        sidecar = Path(str(self.path) + "-wal")
        sidecar.touch()
        with self.assertRaisesRegex(ValueError, "sidecars"):
            self.get("market")
        sidecar.unlink()
        self.change("UPDATE prices SET volume=305 WHERE listing_id=1 AND trade_date='2026-04-30'")
        for slug in ("quality", "market", "security"):
            with self.assertRaisesRegex(ValueError, "changed"):
                self.get(slug)

    def test_request_validation(self):
        with self.assertRaisesRegex(ValueError, "no accepted"):
            self.get("market")
        self.accept()
        with self.assertRaises(LookupError):
            self.get("other")
        for slug, params in (
            ("market", {"market": "DE"}), ("market", {"date": "2026-04-06"}),
            ("market", {"filter": "anything"}), ("market", {"page": "-1"}),
            ("security", {"listing": "000001"}),
            ("market", {"search": "x" * 129}), ("quality", {"audit_id": "../outside"}),
            ("quality", {"issue": "outside"}), ("security", {"db": "secret-release"}),
        ):
            with self.subTest(slug=slug, params=params), self.assertRaises(ValueError):
                self.get(slug, **params)

    def test_legacy_quality_audit_does_not_invent_empty_exceptions(self):
        chosen = self.accept()
        path = self.home / "audits" / (chosen + ".json")
        old = json.loads(path.read_text(encoding="utf-8"))
        old.pop("coverage_exceptions")
        path.write_text(json.dumps(old), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "predates"):
            self.get("quality", audit_id=chosen)
