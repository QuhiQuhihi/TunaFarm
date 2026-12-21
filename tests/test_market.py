"""Synthetic examples using one fixed basket across both cutoffs."""

import json
import unittest
from datetime import datetime

from tuna_farm.market import compare_market

BASE = "2026-03-18T20:00:00Z"
CURRENT = "2026-03-19T16:00:00-04:00"
AS_OF = datetime.fromisoformat("2026-03-20T08:00:00+09:00")


def quote(sid, when, **overrides):
    return {
        "security_id": sid, "observed_at": when, "available_at": when,
        "source_ref": f"synthetic:{sid}:{when}", "price": 100, "bid": 99, "ask": 101,
        "daily_value": 20_000_000, "volatility": 0.2, "auction_value": 1_000_000,
    } | overrides


def example():
    return {
        "currency": "USD", "baseline_at": BASE, "current_at": CURRENT,
        "participation_rate": 0.1, "max_age_hours": 12,
        "basket": [
            {"security_id": "A", "weight": 0.6, "trade_value": -15_000_000},
            {"security_id": "B", "weight": 0.4, "trade_value": 5_000_000},
        ],
        "observations": [
            quote("A", BASE),
            quote("B", BASE),
            quote("A", CURRENT, price=110, bid=107.8, ask=112.2,
                  daily_value=10_000_000, volatility=0.35, auction_value=250_000),
            quote("B", CURRENT, price=95, bid=95, ask=95),
        ],
    }


class MarketTests(unittest.TestCase):
    def test_matched_basket_and_liquidity_stress(self):
        result = compare_market(example(), AS_OF)
        self.assertFalse(result["exceptions"])
        row = result["rows"][0]
        self.assertAlmostEqual(row["price_return"], 0.1)
        self.assertAlmostEqual(row["volatility_change"], 0.15)
        self.assertAlmostEqual(row["spread_change_bps"], 200)
        self.assertAlmostEqual(row["daily_value_change"], -0.5)
        self.assertAlmostEqual(row["auction_value_change"], -0.75)
        self.assertAlmostEqual(row["baseline"]["days_to_trade"], 7.5)
        self.assertAlmostEqual(row["days_to_trade_change"], 7.5)
        summary = result["summary"]
        self.assertEqual(summary["covered_weight"], 1)
        self.assertEqual(summary["gross_trade_value"], 20_000_000)
        self.assertEqual(summary["covered_trade_value"], 20_000_000)
        self.assertEqual(summary["trade_coverage"], 1)
        self.assertEqual(summary["days_trade_coverage"], 1)
        self.assertAlmostEqual(summary["weighted_price_return"], 0.04)
        self.assertAlmostEqual(summary["weighted_spread_change_bps"], 40)
        self.assertAlmostEqual(summary["max_days_to_trade"], 15)
        self.assertAlmostEqual(summary["stress_max_days_to_trade"], 30)
        json.dumps(result, allow_nan=False)

    def test_late_corrections_and_newer_observations(self):
        data = example()
        data["observations"].extend([
            quote("A", BASE, available_at="2026-03-18T20:01:00Z", price=120),
            quote("A", BASE, available_at=CURRENT, price=130),
            quote("A", CURRENT, available_at="2026-03-19T20:01:00Z", price=900),
        ])
        data["observations"].reverse()
        row = compare_market(data, AS_OF)["rows"][0]
        self.assertEqual(row["baseline"]["price"], 100)
        self.assertEqual(row["current"]["price"], 110)

    def test_revision_available_at_cutoff(self):
        data = example()
        data["baseline_at"] = "2026-03-18T21:00:00Z"
        data["observations"].append(quote("B", BASE, available_at=data["baseline_at"], price=99))
        row = compare_market(data, AS_OF)["rows"][1]
        self.assertEqual(row["baseline"]["price"], 99)

    def test_duplicate_vs_conflict(self):
        data = example()
        data["observations"].extend([quote("A", BASE), quote("B", BASE, price=80)])
        result = compare_market(data, AS_OF)
        self.assertIn("duplicate", str(result["exceptions"]))
        self.assertIn("conflicting", str(result["exceptions"]))
        self.assertIsNone(result["rows"][1]["baseline"])
        self.assertAlmostEqual(result["summary"]["covered_weight"], 0.6)
        self.assertAlmostEqual(result["summary"]["trade_coverage"], 0.75)
        self.assertAlmostEqual(result["summary"]["weighted_price_return"], 0.1)
        self.assertEqual(result["summary"]["days_trade_coverage"], 1)

    def test_stale_missing_and_unmapped_records(self):
        data = example()
        data["observations"] = [quote("A", BASE), quote("X", CURRENT)]
        result = compare_market(data, AS_OF)
        self.assertIn("outside basket", str(result["exceptions"]))
        self.assertIn("stale", str(result["exceptions"]))
        self.assertIn("missing observation", str(result["exceptions"]))
        self.assertEqual(result["summary"]["covered_weight"], 0)
        self.assertEqual(result["summary"]["trade_coverage"], 0)
        self.assertIsNone(result["summary"]["weighted_price_return"])
        self.assertIsNone(result["summary"]["max_days_to_trade"])

    def test_single_observation_cannot_establish_zero_move(self):
        data = example()
        data["max_age_hours"] = 24
        data["observations"] = [quote("A", BASE)]
        result = compare_market(data, AS_OF)
        self.assertIsNone(result["rows"][0]["price_return"])
        self.assertIsNotNone(result["rows"][0]["current"])
        self.assertEqual(result["summary"]["covered_weight"], 0)
        self.assertEqual(result["summary"]["days_trade_coverage"], 0.75)

    def test_missing_metrics_and_zero_volume(self):
        data = example()
        data["observations"][2].update(auction_value=None, volatility=None, daily_value=0)
        data["observations"][3].pop("ask")
        result = compare_market(data, AS_OF)
        row = result["rows"][0]
        self.assertIsNone(row["current"]["days_to_trade"])
        self.assertIsNone(row["days_to_trade_change"])
        self.assertIsNone(row["auction_value_change"])
        self.assertIsNone(row["volatility_change"])
        self.assertEqual(row["daily_value_change"], -1)
        self.assertAlmostEqual(row["price_return"], 0.1)
        self.assertEqual(result["summary"]["days_trade_coverage"], 0)
        self.assertIn("missing ask", str(result["exceptions"]))
        self.assertIsNone(result["summary"]["max_days_to_trade"])

    def test_zero_trade_denominator_and_zero_auction_baseline(self):
        data = example()
        for item in data["basket"]:
            item["trade_value"] = 0
        data["observations"][0]["auction_value"] = 0
        result = compare_market(data, AS_OF)
        self.assertIsNone(result["rows"][0]["auction_value_change"])
        self.assertEqual(result["rows"][0]["current"]["days_to_trade"], 0)
        self.assertIsNone(result["summary"]["trade_coverage"])
        self.assertIsNone(result["summary"]["max_days_to_trade"])

    def test_invalid_basket_or_controls(self):
        data = example()
        for patch in (
            {"baseline_at": CURRENT}, {"baseline_at": "2026-03-18T20:00:00"},
            {"current_at": "2026-03-22T00:00:00Z"},
            {"basket": data["basket"][:1]}, {"basket": data["basket"] * 2},
            {"participation_rate": 0}, {"participation_rate": 1.1},
            {"max_age_hours": -1}, {"observations": None}, {"currency": "usd"},
            {"basket": [dict(data["basket"][0], currency="EUR"), data["basket"][1]]},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                compare_market(data | patch, AS_OF)
        data["basket"][0]["weight"] = -0.1
        data["basket"][1]["weight"] = 1.1
        with self.assertRaises(ValueError):
            compare_market(data, AS_OF)

    def test_invalid_observations(self):
        for patch in (
            {"available_at": BASE}, {"observed_at": "2026-03-19T19:00:00"},
            {"source_ref": ""}, {"price": float("inf")}, {"daily_value": False},
            {"bid": 120}, {"volatility": -0.1}, {"auction_value": float("nan")}, {"currency": "EUR"},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                data = example()
                data["observations"][2].update(patch)
                compare_market(data, AS_OF)


if __name__ == "__main__":
    unittest.main()
