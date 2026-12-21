import json
import unittest
from copy import deepcopy
from datetime import datetime

from tuna_farm.attribution import attribute


def holding(key, sector, fund, benchmark, total_return):
    return {
        "security_id": key, "name": f"Synthetic {key}", "sector": sector, "fund_weight": fund,
        "benchmark_weight": benchmark, "total_return": total_return,
    }


class AttributionTests(unittest.TestCase):
    cutoff = datetime.fromisoformat("2026-08-31T12:00:00Z")

    def setUp(self):
        self.data = {
            "currency": "KRW", "benchmark_id": "BENCH-TR", "source_ref": "synthetic-1",
            "basis": "KRW total return", "start_at": "2026-07-31T15:30:00+09:00",
            "end_at": "2026-08-31T15:30:00+09:00", "available_at": "2026-08-31T21:00:00+09:00",
            "nav_return": 0.0431, "benchmark_return": 0.0162,
            "rows": [holding("A", "Tech", .5, .3, .1), holding("B", "Tech", .2, .4, -.05),
                     holding("C", "Health", .2, .3, .02), holding("CASH", "Cash", .1, 0, .001)],
        }

    def test_contributions_and_both_residuals(self):
        original = deepcopy(self.data)
        result = attribute(self.data, self.cutoff)
        self.assertEqual(self.data, original)
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
        summary = result["summary"]
        self.assertEqual(summary["fund_coverage"], 1)
        self.assertEqual(summary["benchmark_coverage"], 1)
        self.assertEqual(summary["fund_modeled_return"], .0441)
        self.assertEqual(summary["benchmark_modeled_return"], .016)
        self.assertEqual([r["active_contribution_bps"] for r in result["rows"]], [200, 100, -20, 1])
        self.assertEqual({s["sector"]: s["active_contribution_bps"] for s in result["sectors"]},
                         {"Cash": 1, "Tech": 300, "Health": -20})
        self.assertEqual(summary["explained_bps"], 281)
        self.assertEqual(summary["fund_residual_bps"], -10)
        self.assertEqual(summary["benchmark_residual_bps"], 2)
        self.assertEqual(summary["residual_bps"], -12)
        self.assertEqual(summary["excess_bps"], 269)
        self.assertTrue(result["warnings"])

    def test_offsetting_residuals_still_require_review(self):
        self.data.update(nav_return=.0451, benchmark_return=.017)
        result = attribute(self.data, self.cutoff)
        self.assertEqual(result["summary"]["residual_bps"], 0)
        self.assertTrue(result["warnings"])

    def test_explicit_zeros_and_loss(self):
        self.data.update(nav_return=-1, benchmark_return=.01, rows=[
            holding("A", "Tech", 1, 0, -1), holding("B", "Health", 0, 1, .01),
            holding("CASH", "Cash", 0, 0, 0),
        ])
        result = attribute(self.data, self.cutoff)
        self.assertEqual(result["summary"]["explained_bps"], -10100)
        self.assertFalse(result["warnings"])
        self.data["rows"].pop()
        with self.assertRaisesRegex(ValueError, "CASH"):
            attribute(self.data, self.cutoff)

    def test_missing_or_invalid_holdings_are_never_imputed(self):
        for changes in (
            {"fund_weight": .49}, {"benchmark_weight": .31}, {"fund_weight": -0.1},
            {"fund_weight": None}, {"benchmark_weight": True}, {"total_return": None},
            {"total_return": -1.01}, {"total_return": float("nan")}, {"security_id": "B"},
            {"sector": ""}, {"currency": "USD"}, {"end_at": "2026-08-30T15:30:00+09:00"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                data = deepcopy(self.data)
                data["rows"][0].update(changes)
                attribute(data, self.cutoff)
        del self.data["rows"][0]["benchmark_weight"]
        with self.assertRaisesRegex(ValueError, "benchmark_weight"):
            attribute(self.data, self.cutoff)

    def test_invalid_period_provenance_or_return(self):
        for changes in (
            {"source_ref": " "}, {"basis": None}, {"benchmark_id": ""}, {"currency": "krw"},
            {"start_at": self.data["end_at"]}, {"available_at": self.data["start_at"]},
            {"end_at": "2026-08-31T15:30:00"}, {"available_at": "2026-08-31T21:00:01+09:00"},
            {"nav_return": -1.01}, {"benchmark_return": float("inf")}, {"rows": []},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                attribute(self.data | changes, self.cutoff)
        with self.assertRaises(ValueError):
            attribute(self.data, self.cutoff.replace(tzinfo=None))
