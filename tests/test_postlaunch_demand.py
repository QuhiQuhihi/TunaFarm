import sqlite3
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from tuna_farm import postlaunch_demand as launch
from tuna_farm.ace_disclosure import _FUNDS


def fund(ticker, listed):
    issuer, isin, strategy, *_ = _FUNDS[ticker]
    return {
        "fund_id": ticker, "issuer_fund_id": issuer, "isin": isin, "strategy": strategy,
        "listing_date": listed, "currency": "KRW", "scope": "public",
        "snapshot_date": "2024-11-01", "creation_unit": 50_000, "latest": {"nav": 12_500},
    }


class LaunchSeedTest(unittest.TestCase):
    def test_all_ten_kind_notices_match_listing_and_published_nav_precision(self):
        listings = {
            "446770": ("2022-11-15", 800_000), "469150": ("2023-10-17", 800_000),
            "483320": ("2024-06-11", 800_000), "483330": ("2024-06-11", 800_000),
            "483340": ("2024-06-11", 800_000), "494330": ("2024-10-15", 800_000),
            "0127P0": ("2025-11-11", 27_900_000), "0221Z0": ("2026-07-21", 2_000_000),
            "0252V0": ("2026-10-20", 800_000), "0279G0": ("2026-12-01", 1_000_000),
        }
        documents = set()
        for ticker, (day, units) in listings.items():
            with self.subTest(ticker=ticker):
                seed = launch.seed(fund(ticker, day))
                self.assertEqual(seed["date"], day)
                self.assertEqual(date.fromisoformat(day) - date.fromisoformat(seed["announced"]), timedelta(days=1))
                self.assertEqual(seed["shares"], units)
                self.assertGreater(seed["aum"], 0)
                self.assertLessEqual(abs(Decimal(seed["aum"]) / units - Decimal(str(seed["nav"]))), Decimal(".005"))
                self.assertIn("https://kind.krx.co.kr/external/" + seed["announced"].replace("-", "/"), seed["url"])
                self.assertRegex(seed["digest"], "^[a-f0-9]{64}$")
                documents.add(seed["digest"])
        self.assertEqual(len(documents), 10)

    def test_changed_listing_or_irreconcilable_total_is_rejected(self):
        with self.assertRaises(ValueError):
            launch.seed(fund("469150", "2023-10-16"))
        record = list(launch._SEEDS["469150"])
        record[4] += 1_000_000
        with patch.dict(launch._SEEDS, {"469150": tuple(record)}), self.assertRaises(ValueError):
            launch.seed(fund("469150", "2023-10-17"))


class DemandTest(unittest.TestCase):
    def setUp(self):
        self.fund = fund("469150", "2023-10-17")
        self.sessions = ["2023-10-17", "2024-01-30", "2024-01-31", "2024-04-30", "2024-10-31", "2024-11-01"]
        self.performance = {"issuer": {"nav": 55}, "horizons": {
            "3": {"status": "ok", "return": 6.5},
            "6": {"status": "ok", "return": -2},
            "12": {"status": "short", "return": 55},
        }}
        self.archive = {"status": "valid", "horizons": {
            "3": {"aum": 9_500_000_000, "return_pct": 8},
            "6": {"return_pct": 0}, "12": {"aum": 0, "return_pct": 3},
        }}
        self.reports = [
            {"months": months, "peer_date": day, "peer_aum": aum, "peer_digest": str(months) * 32,
             "peer_captured": "2024-11-01T13:00:00+09:00", "peer_note": "보고서",
             "base": 99, "low": 1, "high": 120, "required": 10}
            for months, day, aum in [(3, "2024-01-31", 9_200_000_000), (6, None, None),
                                     (12, "2024-10-31", 12_500_000_000)]
        ]

    def assess(self, *, shares=1_000_000, error=None):
        now = {"date": self.fund["snapshot_date"], "aum": shares * 12_500 if shares else None, "shares": shares,
               "source": "issuer", "report_url": "reports", "scenarios": self.reports,
               "seed": 123, "flow": 444, "delta_shares": 777}
        with patch.object(launch.demand, "assess", return_value=now), \
             patch.object(launch.demand, "_sessions", return_value=self.sessions, side_effect=error) as check:
            result = launch.assess("history", Path("home"), "captures", self.fund, self.performance, self.archive)
        check.assert_called_once_with("history", self.fund, self.fund["listing_date"], self.fund["snapshot_date"])
        return result

    def test_current_nav_splits_fixed_units_from_incremental_units_for_both_mandates(self):
        for product, shares, change in [(self.fund, 1_000_000, 200_000), (fund("483340", "2024-06-11"), 600_000, -200_000)]:
            with self.subTest(ticker=product["fund_id"]):
                self.fund = product
                self.sessions = [product["listing_date"], self.fund["snapshot_date"]]
                result = self.assess(shares=shares)
                self.assertEqual(result["unit_change"], change)
                self.assertEqual(result["unit_pct"], change / 800_000 * 100)
                self.assertEqual(result["fixed_aum"], 10_000_000_000)
                self.assertEqual(result["unit_value"], change * 12_500)
                self.assertEqual(result["fixed_aum"] + result["unit_value"], result["aum"])
                self.assertNotEqual(result["unit_value"], result["aum"] - result["seed"]["aum"])
                self.assertNotIn("flow", result)

    def test_only_verified_endpoints_support_changes_in_units(self):
        for error in (ValueError("분할 자료 없음"), sqlite3.DatabaseError(), OSError()):
            result = self.assess(error=error)
            for key in ("shares", "unit_change", "unit_pct", "unit_value", "fixed_aum"):
                self.assertIsNone(result[key])
            self.assertTrue(all(row["aum_gap"] is None for row in result["rows"]))
            self.assertEqual(result["rows"][0]["return_gap"], -1.5)
        self.assertIsNone(self.assess(shares=None)["unit_change"])
        for dates in (self.sessions[1:], self.sessions[:-1], []):
            self.sessions = dates
            self.assertIsNone(self.assess()["unit_change"])

    def test_signed_gaps_use_only_matching_period_metrics_and_preserve_zero_forecasts(self):
        direct = launch.compare(self.reports, self.performance, self.archive)
        self.assertTrue(all(row["aum_gap"] is None for row in direct))
        three, six, twelve = self.assess()["rows"]
        self.assertEqual(three["aum_gap"], -300_000_000)
        self.assertEqual(three["return_gap"], -1.5)
        self.assertEqual(three["digest"], self.reports[0]["peer_digest"])
        self.assertEqual(six["return_gap"], -2)
        self.assertIsNone(six["aum_gap"])
        self.assertEqual(twelve["aum_gap"], 12_500_000_000)
        self.assertIsNone(twelve["return"])
        self.assertIsNone(twelve["return_gap"])

    def test_missing_or_invalid_archive_never_uses_phase_ten_scenario_assumptions(self):
        for status in ("missing", "invalid"):
            self.archive["status"] = status
            rows = self.assess()["rows"]
            self.assertEqual(rows[0]["aum"], 9_200_000_000)
            self.assertEqual(rows[0]["return"], 6.5)
            for row in rows:
                for key in ("expected_aum", "expected_return", "aum_gap", "return_gap"):
                    self.assertIsNone(row[key])
                self.assertFalse(row.keys() & {"base", "low", "high", "required"})

    def test_non_month_end_or_absent_calendar_month_blocks_only_affected_aum_gap(self):
        for day in ("2024-01-30", "2024-04-30"):
            self.reports[0]["peer_date"] = day
            three, _, twelve = self.assess()["rows"]
            self.assertIsNone(three["aum_gap"])
            self.assertIn("월말", three["note"])
            self.assertEqual(three["return_gap"], -1.5)
            self.assertEqual(twelve["aum_gap"], 12_500_000_000)
        self.sessions = ["2023-10-17", "2024-11-01"]
        self.assertIsNone(self.assess()["rows"][2]["aum_gap"])

    def test_unverified_daily_nav_blocks_unit_inference(self):
        with (
            patch.object(launch.demand, "_facts", return_value=(12_500_000_000, 0.3)),
            patch.object(launch.demand, "_raw", side_effect=ValueError),
            patch.object(launch.demand, "_sessions", return_value=["2023-10-17", "2024-11-01"]),
        ):
            result = launch.assess("history", Path("home"), "captures", self.fund, self.performance, self.archive)
        self.assertIsNone(result["shares"])
        self.assertIsNone(result["unit_change"])

    def test_partial_current_month_cannot_be_a_month_end_report(self):
        self.fund["snapshot_date"] = "2024-01-17"
        nav = [{"date": "2024-01-17", "nav": 12_500}]
        with (
            patch.object(launch.demand, "_facts", return_value=(12_500_000_000, 0.3)),
            patch.object(launch.demand, "_raw", return_value={}),
            patch.object(launch.demand, "_nav", return_value=(nav, None)),
            patch.object(launch.demand, "_report", side_effect=FileNotFoundError) as reports,
            patch.object(launch.demand, "_sessions", return_value=["2023-10-17", "2024-01-17"]),
        ):
            result = launch.assess("history", Path("home"), "captures", self.fund, self.performance, self.archive)
        self.assertEqual([c.args[1] for c in reports.call_args_list], ["202312"])
        self.assertEqual(result["shares"], 1_000_000)
        first = result["rows"][0]
        self.assertEqual(first["expected_aum"], 9_500_000_000)
        self.assertIsNone(first["aum"])
        self.assertIsNone(first["aum_gap"])
        self.assertEqual(first["return_gap"], -1.5)
