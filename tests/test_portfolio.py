"""Synthetic passive drift and active scenario checks."""

import json
import unittest
from copy import deepcopy
from datetime import datetime

from tuna_farm.portfolio import analyze_portfolio

CUTOFF = datetime.fromisoformat("2026-04-03T12:00:00+09:00")


def portfolio():
    holdings = [
        ("A1", "A", "Tech", .25, .30),
        ("A2", "A", "Tech", .20, 0),
        ("B", "B", "Banks", .35, .45),
        ("C", "C", "Tech", 0, .25),
        ("USD", "CASH", "Cash", .20, 0),
    ]
    return {
        "currency": "USD", "benchmark_id": "SYNTH-NTR", "source_ref": "synthetic:v1",
        "observed_at": "2026-04-02T20:00:00Z", "available_at": "2026-04-03T03:00:00Z",
        "rows": [
            {"security_id": sid, "name": f"Demo {sid}", "issuer_id": issuer,
             "sector": sector, "is_cash": issuer == "CASH",
             "fund_weight": fund, "benchmark_weight": benchmark}
            for sid, issuer, sector, fund, benchmark in holdings
        ],
    }


class PortfolioTests(unittest.TestCase):
    def test_passive_drift_cash_share_classes_and_benchmark_only_row(self):
        data = portfolio()
        frozen = deepcopy(data)
        report = analyze_portfolio(data, CUTOFF, "passive")
        self.assertEqual(data, frozen)
        json.dumps(report, allow_nan=False)
        self.assertEqual(report["source_ref"], data["source_ref"])
        self.assertEqual(report["warnings"], [])
        self.assertEqual(report["summary"], {
            "holding_count": 3, "top_issuer_weight": .45, "top_issuer_id": "A",
            "cash_weight": .20, "benchmark_cash_weight": 0,
            "active_share": .40, "overlap": .60, "target_turnover": None,
        })
        self.assertEqual([r["active_weight"] for r in report["rows"]], [-.05, .20, -.10, -.25, .20])
        self.assertTrue(all(row["target_gap"] is None for row in report["rows"]))
        self.assertEqual([r["issuer_id"] for r in report["issuers"]], ["A", "B", "C"])
        self.assertEqual(report["issuers"][0]["active_weight"], .15)
        self.assertEqual(report["sectors"][0], {
            "sector": "Tech", "fund_weight": .45, "benchmark_weight": .55, "active_weight": -.10,
        })
        self.assertAlmostEqual(sum(r["fund_weight"] for r in report["sectors"]), 1)
        self.assertAlmostEqual(sum(r["active_weight"] for r in report["sectors"]), 0)

    def test_target_change_includes_cash_and_preserves_rationale(self):
        data = portfolio()
        for row, target in zip(data["rows"], [.30, .10, .30, .20, .10], strict=True):
            row.update(target_weight=target, rationale="Synthetic research hypothesis")
        data["rows"][3]["rationale"] = " "
        result = analyze_portfolio(data, CUTOFF, "active")
        self.assertEqual(result["summary"]["target_turnover"], .25)
        self.assertEqual([r["target_gap"] for r in result["rows"]], [.05, -.10, -.05, .20, -.10])
        self.assertEqual(result["rows"][1]["rationale"], data["rows"][1]["rationale"])
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("C:", result["warnings"][0])

    def test_target_optional_and_no_implicit_threshold(self):
        data = portfolio()
        for row in data["rows"]:
            row["fund_weight"] = row["benchmark_weight"]
        data["rows"][0]["fund_weight"] -= 1e-8
        data["rows"][-1]["fund_weight"] = 1e-8
        result = analyze_portfolio(data, CUTOFF, "active")
        self.assertIsNone(result["summary"]["target_turnover"])
        self.assertEqual(len(result["warnings"]), 2)

    def test_target_only_tilt_and_explicit_zero_cash(self):
        data = portfolio()
        for row in data["rows"]:
            row["fund_weight"] = row["target_weight"] = row["benchmark_weight"]
        data["rows"][0]["target_weight"] = .20
        data["rows"][1]["target_weight"] = .10
        result = analyze_portfolio(data, CUTOFF, "active")
        self.assertEqual(result["summary"]["active_share"], 0)
        self.assertEqual(result["summary"]["overlap"], 1)
        self.assertEqual(result["summary"]["target_turnover"], .10)
        self.assertEqual(len(result["warnings"]), 2)

    def test_all_cash_has_no_top_issuer(self):
        data = portfolio()
        for row in data["rows"]:
            row["fund_weight"] = int(row["is_cash"])
        summary = analyze_portfolio(data, CUTOFF, "passive")["summary"]
        self.assertEqual(summary["holding_count"], 0)
        self.assertEqual(summary["active_share"], 1)
        self.assertIsNone(summary["top_issuer_id"])
        self.assertIsNone(summary["top_issuer_weight"])

    def test_weight_vectors_must_be_complete_and_reconcile(self):
        for field in ("fund_weight", "benchmark_weight", "target_weight"):
            for value in (None, False, "0.3", float("nan"), float("inf"), -.01, 1.01, .1):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    data = portfolio()
                    for row in data["rows"]:
                        row["target_weight"] = row["fund_weight"]
                    data["rows"][0][field] = value
                    analyze_portfolio(data, CUTOFF, "active")
            with self.subTest(missing=field), self.assertRaisesRegex(ValueError, field):
                data = portfolio()
                for row in data["rows"]:
                    row["target_weight"] = row["fund_weight"]
                del data["rows"][-1][field]
                analyze_portfolio(data, CUTOFF, "active")

    def test_missing_cash_duplicate_or_malformed_row(self):
        for patch in ({"is_cash": 0}, {"issuer_id": ""}, {"security_id": "B"},
                      {"sector": None}, {"rationale": []}, {"target_weight": .25}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                data = portfolio()
                data["rows"][0].update(patch)
                analyze_portfolio(data, CUTOFF, "passive")
        data = portfolio()
        data["rows"][-1]["is_cash"] = False
        with self.assertRaisesRegex(ValueError, "cash row"):
            analyze_portfolio(data, CUTOFF, "passive")

    def test_cutoff_and_identity(self):
        for patch in (
            {"available_at": "2026-04-03T03:00:01Z"}, {"observed_at": "2026-04-03T04:00:00Z"},
            {"available_at": "2026-04-03T02:00:00"}, {"source_ref": " "}, {"currency": "EUR/USD"},
            {"benchmark_id": ""}, {"rows": []}, {"rows": [None]},
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                analyze_portfolio(portfolio() | patch, CUTOFF, "passive")
        with self.assertRaises(ValueError):
            analyze_portfolio(portfolio(), CUTOFF.replace(tzinfo=None), "active")
        with self.assertRaises(ValueError):
            analyze_portfolio(portfolio(), CUTOFF, "other")


if __name__ == "__main__":
    unittest.main()
