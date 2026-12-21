import json
import unittest
from copy import deepcopy
from datetime import datetime

from tuna_farm.execution import evaluate_execution

CUTOFF = datetime.fromisoformat("2026-03-20T20:00:00Z")


def sample():
    def fill(fill_id, order_id, quantity, price, fees):
        return {
            "fill_id": fill_id, "order_id": order_id, "quantity": quantity,
            "price": price, "fees": fees, "executed_at": "2026-03-20T15:58:00-04:00",
            "available_at": "2026-03-20T15:59:00-04:00",
        }

    return {
        "currency": "USD", "nav": 100_000, "benchmark": "decision price",
        "estimate_frozen_at": "2026-03-20T12:00:00Z",
        "reference_available_at": "2026-03-20T11:45:00Z",
        "orders": [
            {"order_id": "B", "security_id": "X", "side": "buy", "quantity": 10,
             "reference_price": 100, "estimated_cost_bps": 10},
            {"order_id": "S", "security_id": "Y", "side": "sell", "quantity": 20,
             "reference_price": 50, "estimated_cost_bps": 20},
        ],
        "fills": [fill("1", "B", 6, 101, 0.6), fill("2", "B", 4, 99, 0.4),
                  fill("3", "S", 20, 49.5, 2)],
        "fills_complete": True,
    }


class ExecutionTests(unittest.TestCase):
    def test_signed_cost_fees_and_notional_weighting(self):
        data = sample()
        result = evaluate_execution(data, CUTOFF)
        self.assertEqual(data, sample())
        json.dumps(result, allow_nan=False)
        self.assertEqual(result["status"], "complete")
        buy, sell = result["orders"]
        self.assertEqual(buy["realized_cost"], 3)
        self.assertEqual(sell["realized_cost"], 12)
        self.assertEqual(sell["unfilled_quantity"], 0)
        totals = result["totals"]
        self.assertEqual(totals["reference_notional"], 2000)
        self.assertEqual(totals["coverage_pct"], 100)
        self.assertEqual(totals["slippage"], 12)
        self.assertEqual(totals["fees"], 3)
        self.assertEqual(totals["realized_cost_nav_bps"], 1.5)
        self.assertEqual(totals["matched_estimated_cost"], 3)
        self.assertEqual(totals["estimated_cost_nav_bps"], 0.3)
        self.assertEqual(totals["cost_variance"], 12)
        self.assertEqual(totals["cost_variance_nav_bps"], 1.2)
        self.assertEqual(totals["reconciliation_residual"], 0)

    def test_partial_compares_only_matched_notional_and_keeps_improvement(self):
        data = sample()
        data["fills"] = data["fills"][1:2]
        result = evaluate_execution(data, CUTOFF)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["orders"][0]["unfilled_quantity"], 6)
        self.assertEqual(result["orders"][1]["unfilled_quantity"], 20)
        self.assertIsNone(result["orders"][1]["realized_cost"])
        totals = result["totals"]
        self.assertEqual(totals["coverage_pct"], 20)
        self.assertEqual(totals["estimated_cost"], 3)
        self.assertEqual(totals["matched_estimated_cost"], 0.4)
        self.assertEqual(totals["realized_cost"], -3.6)
        self.assertEqual(totals["cost_variance"], -4)

    def test_late_fill_and_time_zone_boundary(self):
        data = sample()
        data["fills"][1]["available_at"] = "2026-03-21T05:00:00+09:00"
        data["fills"][2]["available_at"] = "2026-03-21T05:00:01+09:00"
        result = evaluate_execution(data, CUTOFF)
        self.assertEqual(result["status"], "unverified")
        self.assertFalse(result["fills_complete"])
        self.assertEqual(result["excluded_fills"], 1)
        self.assertEqual(result["totals"]["coverage_pct"], 50)
        self.assertEqual(result["totals"]["realized_cost"], 3)
        self.assertIsNone(result["orders"][1]["filled_quantity"])
        self.assertIsNone(result["orders"][1]["unfilled_quantity"])

    def test_absent_evidence_and_confirmed_no_fills_are_different(self):
        data = sample()
        data["fills"] = []
        data["fills_complete"] = False
        unknown = evaluate_execution(data, CUTOFF)
        self.assertEqual(unknown["status"], "unverified")
        self.assertIsNone(unknown["totals"]["coverage_pct"])
        self.assertIsNone(unknown["totals"]["realized_cost"])
        self.assertIsNone(unknown["orders"][0]["unfilled_quantity"])
        data["fills_complete"] = True
        empty = evaluate_execution(data, CUTOFF)
        self.assertEqual(empty["status"], "partial")
        self.assertEqual(empty["totals"]["coverage_pct"], 0)
        self.assertIsNone(empty["totals"]["cost_variance"])
        self.assertEqual(empty["orders"][0]["unfilled_quantity"], 10)
        data["orders"] = []
        no_orders = evaluate_execution(data, CUTOFF)
        self.assertEqual(no_orders["status"], "no_orders")
        self.assertIsNone(no_orders["totals"]["coverage_pct"])

    def test_fractional_units_reconcile(self):
        data = sample()
        data["orders"][0]["quantity"] = 0.3
        data["fills"][0]["quantity"] = 0.1
        data["fills"][1]["quantity"] = 0.2
        result = evaluate_execution(data, CUTOFF)
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["orders"][0]["slippage"], -0.1)

    def test_invalid_inputs_fail_closed(self):
        cases = [
            ("root", "nav", 0), ("root", "nav", float("inf")), ("root", "currency", "usd"),
            ("root", "estimate_frozen_at", "2026-03-20T19:58:00Z"),
            ("root", "reference_available_at", "2026-03-20T20:01:00Z"),
            ("root", "fills_complete", 1), ("root", "fills", None), ("root", "orders", [1]),
            ("orders", "order_id", "S"), ("orders", "security_id", ""),
            ("orders", "side", "hold"), ("orders", "reference_price", None),
            ("orders", "estimated_cost_bps", float("nan")), ("orders", "currency", "EUR"),
            ("fills", "quantity", 7), ("fills", "quantity", 0), ("fills", "price", True),
            ("fills", "fees", -1), ("fills", "currency", "EUR"), ("fills", "side", "sell"),
            ("fills", "order_id", "other"), ("fills", "fill_id", "2"),
            ("fills", "executed_at", "2026-03-20T15:58:00"),
            ("fills", "available_at", "2026-03-20T15:57:00-04:00"),
        ]
        data = sample()
        for section, field, value in cases:
            with self.subTest(section=section, field=field, value=value):
                modified = deepcopy(data)
                (modified if section == "root" else modified[section][0])[field] = value
                with self.assertRaises(ValueError):
                    evaluate_execution(modified, CUTOFF)
        with self.assertRaises(ValueError):
            evaluate_execution(data, CUTOFF.replace(tzinfo=None))
