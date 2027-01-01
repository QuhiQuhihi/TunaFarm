"""Dated ACE assets, inferred units and explicitly conditional new-product scenarios."""

import sqlite3
import unittest
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tuna_farm import incubation_demand as demand
from tuna_farm import lab_log


class DemandTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.folder = self.home / "469150"
        self.folder.mkdir()
        code, isin, style = demand._FUNDS["469150"][:3]
        self.fund = {"fund_id": "469150", "scope": "public", "issuer_fund_id": code, "isin": isin,
                     "currency": "KRW", "strategy": style, "listing_date": "2024-01-03",
                     "snapshot_date": "2024-05-02", "as_of": "2024-05-02T14:00:00+00:00",
                     "latest": {"nav": 11000}, "stale": False, "history_stale": False, "sources": [],
                     "market_check": {"audit_id": "a", "market_snapshot_id": "m", "listing_id": 1},
                     "creation_unit": 50000}
        self.raw("product", {"nastAmt": 11_000_000_000, "total_FEE": .35, "set_UNIT": 50000,
                             "listingDate": "20240103"})
        self.raw("overview", {"stockCd": isin, "fundCd": code, "stpr": 11000,
                              "stdDt": 20240502, "nastAmt": 11_000_000_000})
        self.raw("nav", {"page": {"page": 1, "totalElements": 3}, "priceList": [
            {"std_DT": "20240103", "fundPrice": 10000}, {"std_DT": "20240430", "fundPrice": 10000},
            {"std_DT": "20240502", "fundPrice": 11000}]})
        self.monthly()
        self.db = self.home / "sample.sqlite"
        with closing(sqlite3.connect(self.db)) as db, db:
            db.executescript("""
                CREATE TABLE listings(listing_id, identifier, asset_type, country, currency, range_start, range_end);
                INSERT INTO listings VALUES(1, '469150.XKRX','ETF','KR','KRW','2024-01-03','2024-05-02');
                CREATE TABLE etf_event_coverage(listing_id, event_family, result, start_date, end_date);
                INSERT INTO etf_event_coverage VALUES(1,'split','none_reported','2024-01-03','2024-05-02');
                CREATE TABLE etf_splits(listing_id, ex_date);
                CREATE TABLE etf_distribution_days(listing_id, ex_date, currency, cash_per_share, conflicting_amounts);
                CREATE TABLE trading_calendar(country, trade_date);
                INSERT INTO trading_calendar VALUES('KR','2024-04-30'), ('KR','2024-05-02');
            """)
        self.enterContext(patch.object(demand, "_verify"))
        self.enterContext(patch.object(demand, "_state", return_value={"current": "a", "last_attempt": "a"}))
        self.enterContext(patch.object(demand, "_accepted_report", return_value={
            "release": {"snapshot_id": "m", "sha256": "test", "source_file": str(self.db)}}))

    def raw(self, role, body):
        raw = lab_log.encode(body).encode()
        (self.folder / f"{role}.json").write_bytes(raw)
        self.fund["sources"].append({"role": role, "sha256": sha256(raw).hexdigest(),
                                     "retrieved_at": "2024-05-02T12:00:00+00:00"})

    def monthly(self, aum=9_000_000_000, nav=10000):
        raw = b"test monthly factsheet"
        (self.folder / "202404.pdf").write_bytes(raw)
        row = {"ticker": "469150", "url": demand._listing(self.fund), "digest": sha256(raw).hexdigest(),
               "captured": "2024-05-02T05:00:00+00:00", "date": "2024-04-30", "aum": aum, "nav": nav}
        (self.folder / "202404.json").write_text(lab_log.encode({**row, "checksum": lab_log.digest(row)}),
                                               encoding="utf-8")

    def assess(self, **args):
        return demand.assess(self.fund, captures=self.home, reports=self.home, history=self.home, **args)

    def test_price_gain_is_not_a_flow_and_only_eligible_months_are_visible(self):
        d = self.assess()
        self.assertEqual(d["aum"], 11_000_000_000)
        self.assertEqual(d["shares"], 1_000_000)
        self.assertEqual(d["delta_shares"], 100_000)
        self.assertEqual(d["direction"], "설정 우위 추정")
        self.assertEqual((d["flow"], d["flow_days"]), (1_100_000_000, 1))
        self.assertEqual(d["flow_start"], "2024-04-30")
        self.assertEqual(d["fee_pct"], .35)
        self.assertEqual([r["peer_aum"] for r in d["scenarios"]], [9_000_000_000, None, None])
        self.assertIsNone(d["timing"])
        self.assertIsNone(d["probability"])
        self.monthly(aum=10_000_000_000)
        self.assertEqual(self.assess()["flow"], 0)
        self.monthly(aum=11_000_000_000)
        redemptions = self.assess()
        self.assertEqual(redemptions["flow"], -1_100_000_000)
        self.assertEqual(redemptions["direction"], "환매 우위 추정")

    def test_scenarios_are_flat_nav_monthly_sensitivities_with_floor_and_required_ceiling(self):
        d = self.assess(seed=100, monthly=10, target=201)
        self.assertEqual([(r["months"], r["low"], r["base"], r["high"], r["required"]) for r in d["scenarios"]],
                         [(3, 115, 130, 145, 34), (6, 130, 160, 190, 17), (12, 160, 220, 280, 9)])
        out = self.assess(seed=100, monthly=-10, target=90)["scenarios"][-1]
        self.assertEqual((out["low"], out["base"], out["high"], out["required"]), (0, 0, 40, 0))
        zero = self.assess(monthly=0)["scenarios"][0]
        self.assertEqual((zero["low"], zero["base"], zero["high"]), (10_000_000_000,)*3)
        for fields in ({"seed": 0}, {"monthly": True}, {"monthly": 1.2}, {"target": -2}, {"seed": 10**16}):
            with self.assertRaises(ValueError):
                self.assess(**fields)

    def test_uncertain_units_and_mismatched_sources_withhold_real_amounts(self):
        for aum in (10_200_000_000, 0, -1):
            with self.assertRaises(ValueError):
                demand._unit_count(aum, 10000, 50000, 50_000_000)
        with self.assertRaises(ValueError):
            demand._unit_count(100_000_000, 1000, 50000, 50_000_000)
        self.monthly(nav=10001)
        d = self.assess()
        self.assertIsNone(d["flow"])
        self.assertIsNone(d["scenarios"][0]["peer_aum"])
        self.assertIn("불일치", d["scenarios"][0]["peer_note"])
        self.monthly()
        (self.folder / "202404.pdf").write_bytes(b"tampered")
        self.assertIsNone(self.assess()["flow"])
        (self.folder / "product.json").write_bytes(b"tampered")
        d = self.assess()
        self.assertIsNone(d["aum"])
        self.assertEqual(d["scenarios"][0]["base"], 11_500_000_000)

    def test_split_calendar_and_staleness_checks_are_independent_of_issuer_assets(self):
        self.fund["history_stale"] = True
        self.assertIsNone(self.assess()["flow"])
        self.fund["history_stale"] = False
        for sql in ("INSERT INTO etf_splits VALUES (1,'2024-05-02')",
                    "INSERT INTO trading_calendar VALUES ('KR','2024-05-01')",
                    "DELETE FROM etf_event_coverage"):
            with closing(sqlite3.connect(self.db)) as db, db:
                db.execute("DELETE FROM etf_splits")
                db.execute("DELETE FROM trading_calendar WHERE trade_date='2024-05-01'")
                db.execute(sql)
            result = self.assess()
            self.assertIsNone(result["flow"])
            self.assertEqual(result["aum"], 11_000_000_000)

    def test_nonpublic_or_misidentified_fund_is_rejected(self):
        for change in ({"scope": "team"}, {"fund_id": "../files"}, {"currency": "USD"}, {"isin": "unknown"}):
            with self.assertRaises(ValueError):
                demand.assess({**self.fund, **change})
