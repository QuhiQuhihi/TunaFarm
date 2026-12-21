import json
import unittest
from datetime import datetime

from tuna_farm.etf import analyze_etf

CUTOFF = datetime.fromisoformat("2026-06-04T08:30:00Z")


def sample():
    return {
        "currency": "KRW", "source_ref": "synthetic-etf-v1", "max_age_hours": 2,
        "snapshots": [
            {"observed_at": "2026-06-03T15:30:00+09:00", "available_at": "2026-06-03T16:00:00+09:00",
             "nav_per_share": 100, "market_price": 101, "bid": 99, "ask": 101,
             "shares_outstanding": 1_000, "daily_value": 15_000},
            {"observed_at": "2026-06-04T15:30:00+09:00", "available_at": "2026-06-04T16:00:00+09:00",
             "nav_per_share": 110, "market_price": 108.9, "bid": 108.8, "ask": 109,
             "shares_outstanding": 1_200, "daily_value": 26_000},
        ],
    }


class EtfTests(unittest.TestCase):
    def test_market_quality_and_assets_bridge(self):
        data = sample()
        result = analyze_etf(data, CUTOFF)
        self.assertEqual(data, sample())
        self.assertEqual(result["warnings"], [])
        json.dumps(result, allow_nan=False)
        first, latest = result["rows"]
        self.assertEqual(first["premium_bps"], 100)
        self.assertEqual(first["spread_bps"], 200)
        self.assertEqual(latest["premium_bps"], -100)
        self.assertAlmostEqual(latest["spread_bps"], 0.2 / 108.9 * 10_000)
        self.assertEqual(latest["daily_value"], 26_000)
        self.assertEqual(latest["net_assets"], 132_000)
        self.assertEqual(latest["shares_change"], 200)
        self.assertEqual(latest["estimated_flow"], 22_000)
        self.assertEqual(latest["nav_effect"], 10_000)
        self.assertEqual(latest["aum_residual"], 0)

    def test_outflow_and_falling_nav_have_negative_signs(self):
        data = sample()
        data["snapshots"][1].update(nav_per_share=98.95, shares_outstanding=900)
        latest = analyze_etf(data, CUTOFF)["rows"][-1]
        self.assertEqual(latest["estimated_flow"], -9_895)
        self.assertEqual(latest["nav_effect"], -1_050)
        self.assertEqual(latest["aum_residual"], 0)

    def test_zero_activity_and_locked_quotes_are_observed(self):
        data = sample()
        data["snapshots"][1].update(
            nav_per_share=100, market_price=100, bid=100, ask=100,
            shares_outstanding=1_000, daily_value=0,
        )
        latest = analyze_etf(data, CUTOFF)["rows"][-1]
        for key in ("daily_value", "premium_bps", "spread_bps", "shares_change",
                    "estimated_flow", "nav_effect", "aum_residual"):
            self.assertEqual(latest[key], 0)

    def test_revisions_use_latest_known_by_observation(self):
        data = sample()
        first, second = data["snapshots"]
        revision = dict(first, available_at="2026-06-04T17:30:00+09:00", shares_outstanding=1_100)
        late = dict(first, available_at="2026-06-04T17:30:01+09:00", shares_outstanding=1_500)
        data["snapshots"] = [late, second, revision, first]
        rows = analyze_etf(data, CUTOFF)["rows"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["shares_outstanding"], 1_100)
        self.assertEqual(rows[1]["estimated_flow"], 11_000)

    def test_no_available_or_only_stale_snapshot(self):
        data = sample()
        earlier = datetime.fromisoformat("2026-06-03T15:59:59+09:00")
        missing = analyze_etf(data, earlier)
        self.assertEqual(missing["rows"], [])
        self.assertTrue(missing["warnings"])
        data["snapshots"].pop()
        stale = analyze_etf(data, CUTOFF)
        self.assertTrue(any("stale" in warning for warning in stale["warnings"]))
        for key in ("shares_change", "estimated_flow", "nav_effect", "aum_residual"):
            self.assertIsNone(stale["rows"][0][key])

    def test_missing_nav_does_not_block_quotes_or_share_counts(self):
        data = sample()
        del data["snapshots"][1]["nav_per_share"]
        result = analyze_etf(data, CUTOFF)
        self.assertTrue(any("nav_per_share" in warning for warning in result["warnings"]))
        latest = result["rows"][-1]
        self.assertIsNone(latest["premium_bps"])
        self.assertIsNone(latest["estimated_flow"])
        self.assertIsNone(latest["aum_residual"])
        self.assertEqual(latest["shares_change"], 200)
        self.assertGreater(latest["spread_bps"], 0)

    def test_identical_and_conflicting_snapshots(self):
        data = sample()
        duplicate = dict(data["snapshots"][1])
        data["snapshots"].append(duplicate)
        result = analyze_etf(data, CUTOFF)
        self.assertEqual(len(result["rows"]), 2)
        self.assertTrue(any("duplicate" in warning for warning in result["warnings"]))
        duplicate["market_price"] = 105
        with self.assertRaisesRegex(ValueError, "conflicting"):
            analyze_etf(data, CUTOFF)

    def test_invalid_inputs(self):
        for key, value in (("currency", "usd"), ("max_age_hours", 0), ("source_ref", " "),
                           ("snapshots", None), ("snapshots", [None])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                analyze_etf({**sample(), key: value}, CUTOFF)
        for key, value in (("currency", "USD"), ("nav_per_share", 0), ("bid", 120),
                           ("shares_outstanding", -1), ("daily_value", True),
                           ("ask", float("nan")), ("observed_at", "2026-06-03T15:30:00"),
                           ("available_at", "2026-06-03T12:00:00+09:00")):
            data = sample()
            data["snapshots"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                analyze_etf(data, CUTOFF)
        with self.assertRaises(ValueError):
            analyze_etf(sample(), CUTOFF.replace(tzinfo=None))
