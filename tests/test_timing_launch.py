"""Paired launch scenarios use only complete, dated holding periods."""

import json
import unittest
from bisect import bisect_right
from datetime import date

try:
    import numpy as np
except ImportError:
    np = None
else:
    from tuna_farm import timing_launch as model
    from tuna_farm import timing_outlook as outlook


@unittest.skipIf(np is None, "NumPy required")
class LaunchTimingTests(unittest.TestCase):
    def setUp(self):
        self.n = 1420
        self.days = np.busday_offset("2018-01-02", np.arange(self.n)).astype(str).tolist()
        self.calendar = list(map(date.fromisoformat, self.days))
        rng = np.random.default_rng(17)
        self.prices = {k: np.exp(rng.normal(.0005, s, self.n).cumsum())
                       for k, s in [("SPY", .008), ("XLK", .013), ("XLF", .016)]}
        self.levels = 100 * np.exp(rng.normal(.0002, .02, self.n).cumsum())
        count = rng.integers(0, 12, self.n)
        self.participation = np.column_stack((count, count))
        self.spread = rng.normal(size=self.n)

    def basket(self, n=None):
        return dict(dates=self.days[:n], levels=self.levels[:n], currency="USD",
                    basis="수정종가 · 비용 차감 전", hedge_policy="환노출")

    def result(self, sym="XLK", n=None, basket=None, requested=True):
        return model.compare(self.days[:n], {k: v[:n] for k, v in self.prices.items()}, sym,
                             self.participation[:n], self.spread[:n],
                             self.basket(n) if basket is None else basket, requested=requested)

    def test_dates_completed_sample_and_analytic_path(self):
        # A one-day spike halfway through the first holding period is not
        # visible in endpoint returns, but must contribute to maximum drawdown.
        path = next(model._paths(self.calendar))
        self.assertEqual(path.due, date(2019, 7, 2))
        for k, lag in enumerate((0, 1, 3, 6, 12)):
            for j, m in ((path.starts[k], lag), (path.ends[k], lag + 6)):
                target = date(2018 + m//12, m%12+1, 2)
                self.assertLessEqual(self.calendar[j], target)
                self.assertGreater(self.calendar[j+1], target)
        self.assertEqual(self.calendar[path.ends[1]], date(2018, 8, 2))
        self.assertEqual(self.calendar[path.starts[-1]], date(2019, 1, 2))
        x = np.ones(self.n)
        x[5] = 2
        x[path.starts[2]:] = 1.25
        x[path.starts[4]:] = 1
        _, outcome = model._outcomes([path], x, np.ones(self.n), np.ones(self.n))
        np.testing.assert_allclose(outcome[0, 0], [.25, 0, .5, 0, .25])
        np.testing.assert_allclose(outcome[0, 3], [-.2, 1, .2, .25, -.2])
        np.testing.assert_allclose(outcome[0, 4], [0, 0, 0, 0, 0])
        x[12] = np.nan
        self.assertEqual(model._outcomes([path], x, np.ones(self.n), None)[0], [])

    def test_minimum_six_cases_then_real_tie(self):
        self.levels[:] = 100
        paths = [p for p in model._paths(self.calendar) if p.origin >= 63]
        end = bisect_right(self.calendar, paths[5].due)
        if self.calendar[end-1] != paths[5].due:
            end += 1
        before = self.result(n=end-1)["levels"]["combined"]
        self.assertEqual(before["cases"], 5)
        self.assertEqual(before["rows"], [])
        self.assertIsNone(before["best"])
        after = self.result(n=end)["levels"]["combined"]
        self.assertEqual(after["cases"], 6)
        self.assertEqual(after["blocks"], 1)
        self.assertEqual([q["rank"] for q in after["rows"]], [1]*5)
        self.assertIsNone(after["best"])
        self.assertIn("동률", after["reason"])
        self.assertEqual(model._ranks([.02, .02001, .018]), [1, 1, 3])

    def test_alternatives_compare_same_basket_not_a_mixture(self):
        # An origin-dependent outcome changes as the conditioning layer changes.
        a = self.result()
        json.dumps(a, allow_nan=False)
        self.assertEqual(a["focus"], "combined")
        self.assertEqual([w["delay"] for w in a["dates"]], [0, 1, 3, 6, 12])
        b = self.result("XLF")
        self.assertEqual(a["levels"]["market"], b["levels"]["market"])
        self.assertEqual(a["levels"]["basket"], b["levels"]["basket"])
        self.assertNotEqual(a["levels"]["combined"]["rows"], b["levels"]["combined"]["rows"])
        for level in a["levels"].values():
            self.assertIn(level["best"], model.DELAYS)
            self.assertEqual(len(level["rows"]), 5)
            self.assertGreater(level["cases"], level["blocks"])
            self.assertEqual(level["rows"][0]["waiting"], 0)
            for row in level["rows"]:
                self.assertEqual(row["rank"] == 1, row["delay"] == level["best"])
                self.assertAlmostEqual(row["score"], row["gain"] - row["drawdown"])
                self.assertTrue(0 <= row["loss"] <= 1)
                self.assertTrue(0 <= row["drawdown"] <= 1)
                self.assertIsNotNone(row["excess"])
        self.levels[:] = 100
        combined = self.result()["levels"]["combined"]
        self.assertTrue(all(q["score"] == 0 for q in combined["rows"]))
        self.assertEqual(combined["context"], ["market", "sector", "basket"])

    def test_shared_participation_is_counted_once_and_trend_twice(self):
        states = np.array([[0, 0, 0, 0], [2, 0, 0, 0], [0, 1, 0, 0],
                           [0, 0, 1, 0], [0, 0, 0, 1], [0, 0, 0, 0]])
        weights, _ = model._weights(dict(market=states, sector=states, basket=states), range(5), -1)
        np.testing.assert_allclose(weights / weights[0], [1, .25, .5, .5, .5])
        basket = states.copy()
        basket[1, 0] = 0
        weights, _ = model._weights(dict(market=states, basket=basket), range(5), -1)
        self.assertAlmostEqual(weights[1] / weights[0], .5)

    def test_current_and_historical_gaps_and_different_bases(self):
        base = self.result()["levels"]
        alt = self.result(basket={**self.basket(), "currency": "KRW"})["levels"]["combined"]
        self.assertTrue(all(p["excess"] is None for p in alt["rows"]))
        self.assertEqual(base["combined"]["best"], alt["best"])
        stale = self.result(basket=self.basket(-1))
        self.assertIsNone(stale["levels"]["combined"]["best"])
        self.assertEqual(stale["levels"]["market"], base["market"])
        self.assertEqual(stale["focus"], "combined")
        self.assertEqual(self.result(requested=False)["focus"], "market")
        self.prices["XLK"][-2] = np.nan
        reduced = self.result()["levels"]
        self.assertEqual(reduced["sector"]["rows"], [])
        self.assertTrue(reduced["combined"]["reason"])
        self.assertEqual(reduced["combined"]["context"], ["market", "basket"])
        duplicate = self.result("SPY")["levels"]
        self.assertEqual(duplicate["combined"]["rows"], reduced["combined"]["rows"])
        self.levels[560] = np.nan
        partial = self.result()["levels"]
        self.assertLess(partial["basket"]["cases"], base["basket"]["cases"])
        self.assertEqual(partial["market"], base["market"])
        self.levels[-1] = 0
        self.assertEqual(self.result()["levels"]["combined"]["rows"], [])

    def test_walk_forward_matches_rerunning_at_each_past_cutoff(self):
        # Check the complete pipeline at each historical monthly decision:
        # re-estimate on the truncated panel and score the selected window.
        observed = self.result()["levels"]["combined"]["validation"]
        differences = []
        for path in model._paths(self.calendar):
            if path.origin < 63:
                continue
            report = self.result(n=path.origin+1)["levels"]["combined"]
            if report["best"] is None:
                continue

            def realized(i):
                x = self.levels[path.starts[i]:path.ends[i]+1]
                return x[-1] / x[0] - 1 - max(1-x/np.maximum.accumulate(x))

            differences.append(realized(model.DELAYS.index(report["best"])) - realized(0))
        self.assertEqual(len(differences), observed["n"])
        self.assertGreater(observed["blocks"], 0)
        self.assertAlmostEqual(observed["edge"], sum(differences) / len(differences))

    def test_return_and_loss_are_case_weighted_and_immediate_is_eligible(self):
        # Slower absolute returns as the decision is delayed.
        self.levels = 100 + np.arange(self.n)
        report = self.result()["levels"]["combined"]
        self.assertEqual(report["best"], 0)
        self.assertTrue(all(q["loss"] == 0 and q["drawdown"] == 0 for q in report["rows"]))
        self.levels = 1 / self.levels
        report = self.result()["levels"]["combined"]
        for q in report["rows"]:
            self.assertAlmostEqual(q["loss"], 1)
            self.assertAlmostEqual(q["drawdown"], -q["gain"])
