"""Dated eligibility, calendars and liquidity on a small offline market release."""

import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from history_fixture import END, START, create_snapshot

from tuna_farm import index_prices
from tuna_farm.history import register


def _basket(*codes):
    return {"basket": [{"security_id": code, "name": name} for code, name in codes]}


class IndexPriceTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.home, self.path = folder / "history", folder / "sample.sqlite"
        create_snapshot(self.path)
        self.fund = {"fund_id": "000001", "scope": "public", "snapshot_date": END,
                     "history_stale": False, "stale": False}
        self.baskets = {START: _basket(("000003", "보통주"))}

    def change(self, sql):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(sql)

    def accept(self):
        report = register(self.path, self.home)
        self.assertFalse(report["failures"])
        self.fund["market_check"] = {"listing_id": 1, "audit_id": report["audit_id"],
                                     "market_snapshot_id": report["release"]["snapshot_id"]}

    def read(self, **fx):
        return index_prices.read(self.home, self.fund, self.baskets, fx)

    def test_local_adv_uses_raw_prices_and_does_not_read_tomorrow(self):
        self.change("""
            INSERT INTO stock_splits VALUES(1,3,'000003.XKRX','2026-04-30',2,1,2);
            UPDATE stock_event_coverage SET result='reported' WHERE listing_id=3 AND event_family='split';
            UPDATE stock_master SET split_status='reported' WHERE listing_id=3;
            UPDATE metadata SET value='1' WHERE key='stock_splits';
            UPDATE prices SET adjusted_close=50.5, adjustment_factor=.5
                WHERE listing_id=3 AND trade_date<'2026-04-30';
            UPDATE prices SET open=50,low=49,high=51,close=50.5,adjusted_close=50.5,volume=400
                WHERE listing_id=3 AND trade_date='2026-04-30';
        """)
        self.accept()
        result = self.read()
        row = result["rows"]["000003"]
        self.assertEqual(len(result["dates"]), 21)
        self.assertEqual(result["ace"][START], 101)
        self.assertEqual(row["prices"][START], row["prices"][END])
        self.assertEqual(row["amounts"][END], 50.5 * 400)
        self.assertEqual(row["adv"], {"2026-04-29": 101 * 195, END: (101 * 200 * 19 + 50.5 * 400) / 20})

    def test_missing_adjustment_identity_and_zero_volume_are_different(self):
        self.change("""
            UPDATE prices SET volume=0,flags=1 WHERE listing_id=3 AND trade_date='2026-04-24';
            UPDATE prices SET adjusted_close=NULL,flags=36 WHERE listing_id=3 AND trade_date='2026-04-27';
            UPDATE prices SET flags=8 WHERE listing_id=3 AND trade_date='2026-04-30';
        """)
        self.accept()
        data = self.read()
        row = data["rows"]["000003"]
        self.assertFalse(row["issue"])
        self.assertEqual(row["prices"]["2026-04-24"], 101)
        self.assertEqual(row["amounts"]["2026-04-24"], 0)
        self.assertIn("평가 전용", row["gaps"]["2026-04-24"])
        self.assertNotIn("2026-04-27", row["prices"])
        self.assertIn("2026-04-27", row["amounts"])
        self.assertIn("2026-04-29", row["adv"])
        self.assertIn(END, data["dates"])
        self.assertNotIn(END, row["prices"])
        self.assertNotIn(END, row["amounts"])
        self.assertNotIn(END, row["adv"])

    def test_event_coverage_is_checked_on_each_observation(self):
        self.change("""
            UPDATE stock_event_coverage SET start_date='2026-04-07' WHERE event_family='dividend';
        """)
        self.accept()
        row = self.read()["rows"]["000003"]
        self.assertNotIn(START, row["prices"])
        self.assertIn("배당", row["gaps"][START])
        self.assertIn("2026-04-07", row["prices"])
        self.assertIn(END, row["prices"])

    def test_us_local_liquidity_in_krw_and_common_dates_without_fx_fill(self):
        self.accept()
        self.baskets[START] = _basket(("TEST US", "외국 ETF"), ("000003", "보통주"))
        rates = {f"2026-04-{i:02}": 1000 for i in range(1, 31)}
        rates[END] = 1100
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            sessions = [r[0] for r in db.execute(
                "SELECT trade_date FROM trading_calendar WHERE country='US' ORDER BY trade_date")]
            item = db.execute("SELECT * FROM listings WHERE listing_id=2").fetchone()
            row = index_prices._series(db, item, sessions, rates)
            self.assertEqual(row["prices"][END], 1100 * 101)
            self.assertEqual(row["adv"][END], (1000 * 101 * 200 * 19 + 1100 * 101 * 300) / 20)
            del rates["2026-04-07"]
            row = index_prices._series(db, item, sessions, rates)
            self.assertNotIn("2026-04-07", row["prices"])
            self.assertNotIn(END, row["adv"])
        data = self.read(**rates)
        self.assertEqual(len(data["dates"]), 19)
        for holiday in ("2026-04-03", "2026-04-06", "2026-04-07"):
            self.assertNotIn(holiday, data["dates"])
        self.assertIn("ETF", data["issues"][START]["TEST US"])
        self.assertFalse(data["rows"]["TEST US"]["prices"])
        for bad in (0, float("nan"), -1, None, True):
            with self.assertRaises(ValueError):
                self.read(**{END: bad})
        with self.assertRaises(ValueError):
            self.read()

    def test_non_equities_and_unknown_symbols_have_dated_reasons(self):
        self.accept()
        self.baskets[END] = _basket(("010010", "원화현금"), ("A50680", "SK하이닉스개별선물"),
                                     ("000001", "국내 ETF"), ("unknown", "기타"))
        data = self.read()
        self.assertFalse(data["issues"][START])
        self.assertEqual(set(data["issues"][END]), {"010010", "A50680", "000001", "unknown"})
        self.assertIn("선물", data["issues"][END]["A50680"])
        self.assertIn("현금", data["issues"][END]["010010"])
        self.assertTrue(all(data["rows"][k]["issue"] for k in data["issues"][END]))

    def test_class_alias_requires_the_name_on_that_date_and_groups_by_issuer(self):
        self.change("""
            ALTER TABLE listings ADD COLUMN name TEXT;
            ALTER TABLE listings ADD COLUMN cik TEXT;
            UPDATE listings SET identifier='005935.XKRX',symbol='005935',asset_type='Preferred',
                name='Samsung Electronics - PRF PERPETUAL KRW 5000',cik='0000879316' WHERE listing_id=3;
            INSERT INTO listings SELECT 4,'005930.XKRX','005930',mic,country,currency,'Stock',identity,
                range_start,range_end,first_date,last_date,row_count,is_active_listing,'Samsung',cik
                FROM listings WHERE listing_id=3;
        """)
        members = ((START, (("005931", "다른 종목"),)),
                   (END, (("005931", "삼성전자우"), ("005930", "삼성전자"))))
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            rows, _, issues, _ = index_prices._resolve(db, members)
        self.assertIn("005931", issues[START])
        self.assertFalse(issues[END])
        self.assertEqual(rows["005931"]["issuer"], rows["005930"]["issuer"])
        self.assertEqual(rows["005931"]["identifier"], "005935.XKRX")
        self.assertEqual(rows["005931"]["name"], "삼성전자우")

    def test_ace_benchmark_gap_keeps_the_underlying_calendar(self):
        self.change("UPDATE prices SET flags=4, adjusted_close=NULL WHERE listing_id=1 AND trade_date='2026-04-01'")
        self.accept()
        data = self.read()
        self.assertNotIn(START, data["ace"])
        self.assertIn(START, data["dates"])
        self.assertIn(START, data["rows"]["000003"]["prices"])

    def test_market_failure_excludes_a_session_only_after_exposure(self):
        self.change("""
            UPDATE listings SET mic='XKOS',identifier='000003.XKOS' WHERE listing_id=3;
            UPDATE prices SET flags=36, adjusted_close=NULL
                WHERE listing_id=3 AND trade_date IN ('2026-04-01','2026-04-29');
        """)
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            _, dates, skipped = index_prices._calendar(db, {"XKOS": "2026-04-07"}, START, END, {})
            self.assertIn(START, dates)
            self.assertNotIn("2026-04-29", dates)
            self.assertEqual(set(skipped), {"2026-04-29"})
            _, dates, skipped = index_prices._calendar(db, {}, START, END, {})
            self.assertFalse(skipped)
            self.assertEqual(len(dates), 21)

    def test_other_markets_added_later_do_not_change_early_dates(self):
        self.accept()
        self.baskets[END] = _basket(("TEST US", "미국 ETF"), ("000003", "보통주"))
        self.assertEqual(len(self.read(**{END: 1100})["dates"]), 21)

    def test_cache_never_bypasses_current_source_or_fund_identity(self):
        self.accept()
        first = self.read()
        first["rows"]["000003"]["prices"][END] = 0
        self.assertEqual(self.read()["rows"]["000003"]["prices"][END], 101)
        for extra in ({"fund_id": "000003"}, {"history_stale": True}, {"scope": "team"},
                      {"market_check": {**self.fund["market_check"], "market_snapshot_id": "wrong"}}):
            with patch.dict(self.fund, extra), self.assertRaises(ValueError):
                self.read()
        self.change("UPDATE prices SET volume=101 WHERE listing_id=3")
        with self.assertRaises(ValueError):
            self.read()
