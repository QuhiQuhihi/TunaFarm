"""Dimensionless arithmetic identities only. No market series or account inputs."""

import math
import unittest
from datetime import date

from tuna_farm.theme_replay import observe


class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.days = [date.fromordinal(i).isoformat() for i in (1, 2, 3)]

    def check_withheld(self, result):
        self.assertEqual(result["status"], "withheld")
        self.assertTrue(result["diagnostics"])
        for field in ("return_pct", "max_drawdown_pct", "wealth", "members", "residual_pp", "top3_pct"):
            self.assertNotIn(field, result)

    def test_mean_of_initial_price_relatives_without_interim_resets(self):
        prices = {d: {"X": x, "Y": y} for d, x, y in zip(self.days, (1, 3, 1), (1, 1, 2), strict=True)}
        result = observe(self.days, prices, ["X", "Y"])
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["diagnostics"], [])
        self.assertEqual(result["dates"], self.days)
        self.assertEqual((result["start"], result["end"], result["periods"]), (*self.days[::2], 2))
        self.assertEqual(result["wealth"], [1, 2, 1.5])
        self.assertEqual(result["max_drawdown_pct"], -25)
        self.assertEqual(result["return_pct"], 50)
        self.assertEqual([m["return_pct"] for m in result["members"]], [0, 100])
        self.assertEqual([m["contribution_pp"] for m in result["members"]], [0, 50])
        self.assertAlmostEqual(result["members"][0]["end_weight_pct"], 100 / 3)
        self.assertEqual(result["top3_pct"], 100)

    def test_scale_and_permutation_invariance_contributions_and_concentration(self):
        names = ["X", "Y", "Z", "W"]
        prices = {d: {s: i if d == self.days[-1] else 1 for i, s in enumerate(names, 1)} for d in self.days}
        scaled = {d: {s: i * row[s] for i, s in enumerate(names, 1)} for d, row in prices.items()}
        original = observe(self.days, prices, names)
        other = observe(self.days, scaled, names[::-1])
        self.assertEqual(original["wealth"], other["wealth"])
        self.assertEqual(original["members"], other["members"][::-1])
        self.assertEqual(original["return_pct"], 150)
        self.assertEqual(original["max_drawdown_pct"], 0)
        self.assertEqual(original["top3_pct"], 90)
        self.assertAlmostEqual(sum(m["end_weight_pct"] for m in original["members"]), 100)
        contribution = math.fsum(m["contribution_pp"] for m in original["members"])
        self.assertAlmostEqual(contribution + original["residual_pp"], original["return_pct"])
        self.assertAlmostEqual(original["residual_pp"], 0)

    def test_single_series_and_only_requested_sessions(self):
        for key in ("X", "000000.XKRX", "0000X0"):
            with self.subTest(key=key):
                rows = {d: {key: 1} for d in self.days}
                rows[self.days[1]][key] = None
                observed = observe(self.days[::2], rows, [key])
                self.assertEqual(observed["status"], "ok")
                self.assertEqual(observed["periods"], 1)
                self.assertEqual(observed["return_pct"], 0)
                self.assertEqual(observed["top3_pct"], 100)

    def test_one_incomplete_session_withholds_all_performance(self):
        for missing in self.days:
            prices = {d: {"X": 1, "Y": 1} for d in self.days}
            del prices[missing]
            result = observe(self.days, prices, ["X", "Y"])
            self.check_withheld(result)
            self.assertIn(missing, result["diagnostics"][0])
            prices[missing] = {"X": 1}
            result = observe(self.days, prices, ["X", "Y"])
            self.check_withheld(result)
            self.assertIn("Y", result["diagnostics"][0])

    def test_invalid_numbers_and_unrepresentable_relatives_are_withheld(self):
        for value in (None, -1, 0, True, math.inf, math.nan, "1", 10**400, 1e308):
            with self.subTest(value=value):
                rows = {d: {"X": 1} for d in self.days}
                rows[self.days[-1]]["X"] = value
                self.check_withheld(observe(self.days, rows, ["X"]))

    def test_no_implicit_sorting_deduplication_or_cross_market_average(self):
        rows = {d: {"X": 1, "x": 1, "000000": 1, "000001": 1} for d in self.days}
        for days in ([], self.days[:1], self.days[::-1], [self.days[0]] * 2, [self.days[0], "invalid"]):
            self.check_withheld(observe(days, rows, ["X"]))
        for names in ([], ["X", "x"], ["X", "X"], ["X", "000000"], ["000000", "000001"]):
            self.check_withheld(observe(self.days, rows, names))
