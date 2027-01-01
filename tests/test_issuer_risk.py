"""ACE constituent risk against a small registered release. No provider or network required."""

import math
import sqlite3
import statistics
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from history_fixture import END, START, create_snapshot

from tuna_farm import issuer_risk as risk
from tuna_farm.history import register


def _item(code, weight, name=None):
    return {"security_id": code, "name": name or code, "weight": weight}


class ComponentTests(unittest.TestCase):
    def test_covariance_sign_and_weights_are_not_rescaled(self):
        # Two perfectly anticorrelated series. The smaller position offsets the first.
        rows = {"a": {"currency": "KRW", "weight": .4}, "b": {"currency": "KRW", "weight": .1}}
        paths = {"a": {"d1": 100, "d2": 110, "d3": 99}, "b": {"d1": 100, "d2": 90, "d3": 99}}
        g = risk._group(rows, paths)
        sigma = 100 * math.sqrt(252) * statistics.stdev([.1, -.1])
        self.assertAlmostEqual(g["weight"], .5)
        self.assertAlmostEqual(g["volatility"], .3 * sigma)
        self.assertAlmostEqual(rows["a"]["volatility"], sigma)
        self.assertAlmostEqual(rows["a"]["contribution"], .4 * sigma)
        self.assertAlmostEqual(rows["b"]["contribution"], -.1 * sigma)
        self.assertAlmostEqual(rows["a"]["share"] + rows["b"]["share"], 100)
        self.assertAlmostEqual(g["residual"], 0)

    def test_zero_volatility_has_no_euler_shares(self):
        rows = {"a": {"currency": "KRW", "weight": .3}}
        self.assertIsNone(risk._group(rows, {"a": {"d1": 100, "d2": 100, "d3": 100}}))
        self.assertNotIn("share", rows["a"])
        self.assertTrue(rows["a"]["issue"])

    def test_fx_is_applied_to_levels_before_common_date_returns(self):
        rows = {"a": {"currency": "KRW", "weight": .4}, "b": {"currency": "USD", "weight": .2}}
        paths = {"a": {"d1": 100, "d2": 10000, "d3": 110, "d4": 1, "d5": 99},
                 "b": {"d1": 10, "d3": 11, "d4": 5000, "d5": 9}}
        fx = {"d1": 1000, "d2": 900, "d3": 1050, "d5": 990}
        group = risk._group(rows, paths, combined=True, fx=fx)
        portfolio = [.4 * .10 + .2 * (11 * 1050 / 10000 - 1),
                     -.4 * .10 + .2 * (9 * 990 / (11 * 1050) - 1)]
        sigma = 100 * math.sqrt(252) * statistics.stdev(portfolio)
        self.assertEqual((group["start"], group["end"], group["n"]), ("d1", "d5", 2))
        self.assertAlmostEqual(group["volatility"], sigma)
        self.assertAlmostEqual(sum(r["krw_contribution"] for r in rows.values()), sigma)
        self.assertAlmostEqual(sum(r["krw_share"] for r in rows.values()), 100)
        for missing in (None, {}, {"d1": 1000, "d3": 1050, "d4": 1200}, {**fx, "d3": 0},
                        {**fx, "d1": float("nan")}, {"d3": 100, "d5": 101}):
            self.assertIsNone(risk._group(rows, paths, combined=True, fx=missing))


class RegisteredRiskTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.home, self.path = folder / "registry", folder / "sample.sqlite"
        create_snapshot(self.path)
        self.change("UPDATE prices SET close=100,adjusted_close=100 WHERE trade_date<'2026-04-30';")
        self.fund = {"scope": "public", "snapshot_date": END, "stale": False, "history_stale": False,
                     "basket": [_item("000003", .4), _item("TEST US", .2)], "basket_weight_total": .6}

    def change(self, sql):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(sql)

    def accept(self):
        report = register(self.path, self.home)
        self.assertFalse(report["failures"])
        self.fund["market_check"] = {"audit_id": report["audit_id"],
                                     "market_snapshot_id": report["release"]["snapshot_id"]}

    def read(self, days=20, fx=None):
        return risk.read(self.home, self.fund, days, fx=fx)

    def test_local_holidays_are_not_filled_or_converted_implicitly(self):
        self.accept()
        result = self.read()
        self.assertIsNone(result["combined"])
        self.assertEqual(set(result["groups"]), {"KRW", "USD"})
        for g in result["groups"].values():
            self.assertEqual((g["start"], g["end"], g["n"]), (START, END, 20))
            self.assertAlmostEqual(g["volatility"], g["weight"] * math.sqrt(252 / 20))
        self.assertEqual(result["rows"]["000003"]["split_from"], START)
        self.assertIsNone(result["rows"]["TEST US"]["krw_share"])
        fx = {f"2026-04-{i:02d}": 1300 for i in range(1, 31)}
        result = self.read(fx=fx)
        self.assertEqual(result["combined"]["n"], 19)
        self.assertAlmostEqual(result["combined"]["volatility"], .6 * math.sqrt(252 / 19))
        self.assertAlmostEqual(result["rows"]["TEST US"]["krw_share"], 100 / 3)
        del fx[END]
        self.assertIsNone(self.read(fx=fx)["combined"])

    def test_non_equities_and_unknowns_remain_explicit(self):
        self.accept()
        self.fund.update(basket=[_item("000003", .7), _item("010010", .1, "원화현금"),
                                 _item("A11710", .1), _item("9984 JP", .05), _item("UNKNOWN", .08)],
                         basket_weight_total=1.03)
        data = self.read()
        self.assertEqual(data["rows"]["010010"]["asset_type"], "Cash")
        self.assertEqual(data["rows"]["A11710"]["asset_type"], "Future")
        self.assertEqual(data["rows"]["9984 JP"]["currency"], "JPY")
        self.assertEqual(data["groups"]["KRW"], data["combined"])
        self.assertAlmostEqual(data["covered_weight"], .7)
        self.assertAlmostEqual(data["missing_weight"], .33)
        self.assertEqual(data["combined"]["count"], 1)
        for key, row in data["rows"].items():
            if key != "000003":
                self.assertTrue(row["issue"])
                self.assertIsNone(row["contribution"])

    def test_short_series_or_past_gap_can_supply_only_todays_unadjusted_close(self):
        self.change("UPDATE prices SET flags=1,volume=0 WHERE listing_id=3 AND trade_date='2026-04-21'")
        self.accept()
        for window in (10, 20, 60):
            row = self.read(window)["rows"]["000003"]
            self.assertIsNone(row["volatility"])
            self.assertEqual(row["close"], 101)
            self.assertTrue(row["issue"])
        self.assertFalse(self.read(10)["groups"])
        self.assertEqual(self.read()["rows"]["000003"]["count"], 20)
        self.assertAlmostEqual(self.read()["missing_weight"], .4)

    def test_missing_adjustment_and_disputed_identity_are_distinct(self):
        self.change("""
            UPDATE prices SET flags=4,adjusted_close=NULL WHERE listing_id=3 AND trade_date='2026-04-30';
            UPDATE prices SET flags=8 WHERE listing_id=2 AND trade_date='2026-04-30';
        """)
        self.accept()
        data = self.read()
        self.assertEqual(data["rows"]["000003"]["close"], 101)
        self.assertIsNone(data["rows"]["TEST US"]["close"])
        self.assertFalse(data["groups"])

    def test_split_history_is_dated_and_no_double_adjustment(self):
        self.change("""
            INSERT INTO stock_splits VALUES(1,3,'000003.XKRX','2026-04-08',2,1,2);
            INSERT INTO stock_splits VALUES(2,3,'000003.XKRX','2026-04-30',2,1,2);
            UPDATE stock_event_coverage SET result='reported' WHERE listing_id=3 AND event_family='split';
            UPDATE stock_master SET split_status='reported' WHERE listing_id=3;
            UPDATE metadata SET value='2' WHERE key='stock_splits';
            UPDATE etf_event_coverage SET start_date='2026-04-07' WHERE listing_id=2 AND event_family='dividend';
        """)
        self.accept()
        result = self.read()
        self.assertEqual(result["rows"]["000003"]["last_split"], END)
        self.assertAlmostEqual(result["rows"]["000003"]["volatility"], math.sqrt(252 / 20))
        self.assertIsNone(result["rows"]["TEST US"]["volatility"])
        self.fund["snapshot_date"] = "2026-04-29"
        self.assertEqual(self.read()["rows"]["000003"]["last_split"], "2026-04-08")

    def test_preferred_alias_requires_the_declared_name_and_exact_share_class(self):
        self.change("""
            ALTER TABLE listings ADD COLUMN name TEXT;
            UPDATE listings SET identifier='005935.XKRX',symbol='005935',asset_type='Preferred',
                name='Samsung Electronics - PRF PERPETUAL KRW 5000' WHERE listing_id=3;
            CREATE TABLE preferred_event_coverage AS SELECT * FROM stock_event_coverage;
            CREATE TABLE preferred_splits AS SELECT * FROM stock_splits;
            CREATE TABLE preferred_distribution_days AS SELECT * FROM stock_distribution_days;
        """)
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            row = {}
            self.assertIsNone(risk._listing(db, END, "005931", "삼성전자", row))
            item = risk._listing(db, END, "005931", "삼성전자우", row)
            self.assertEqual(item["identifier"], "005935.XKRX")
            prices = risk._series(db, item, row, risk._dates(db, "KR", END, 20), 20)
            self.assertEqual(prices[END], 101)
            db.execute("UPDATE listings SET asset_type='Stock' WHERE listing_id=3")
            self.assertIsNone(risk._listing(db, END, "005931", "삼성전자우", row))

    def test_reject_invalid_or_unverified_inputs(self):
        self.accept()
        for window in (True, 10.0, 30):
            with self.assertRaises(ValueError):
                self.read(window)
        for extra in ({"stale": True}, {"history_stale": True}, {"scope": "private"},
                      {"basket_weight_total": 1}, {"basket": [_item("TEST US", .3)] * 2},
                      {"basket": [_item("TEST US", float("nan"))]},
                      {"market_check": {**self.fund["market_check"], "market_snapshot_id": "other"}}):
            with patch.dict(self.fund, extra), self.assertRaises(ValueError):
                self.read()
        self.read()
        register(self.path.parent / "unavailable.sqlite", self.home)
        with self.assertRaises(ValueError):
            self.read()

    def test_cache_rechecks_version_and_never_retains_risk_weights(self):
        self.accept()
        with patch.object(risk, "snapshot", wraps=risk.snapshot) as checked:
            original = self.read()
            original["rows"]["000003"]["close"] = 0
            self.fund["basket"][0]["weight"] = .5
            self.fund["basket_weight_total"] = .7
            updated = self.read()
            self.assertEqual(updated["rows"]["000003"]["close"], 101)
            self.assertEqual(updated["groups"]["KRW"]["weight"], .5)
            self.assertEqual(checked.call_count, 1)
            self.change("UPDATE prices SET volume=11 WHERE listing_id=3")
            with self.assertRaises(ValueError):
                self.read()
