"""Check the basket optimizer against exhaustive supports on small fixtures."""

import unittest
from unittest.mock import patch

try:
    import numpy as np
except ImportError:
    np = None
else:
    from tuna_farm import theme_rebalance
    from tuna_farm.theme_weights import optimize


@unittest.skipIf(np is None, "NumPy is required for stock comparisons")
class ThemeWeightTests(unittest.TestCase):
    def test_removing_one_seed_converges_even_when_improvement_is_near_roundoff(self):
        dates = np.busday_offset("2021-01-04", np.arange(700)).astype(str).tolist()[-253:]
        x = np.random.default_rng(19).normal(0, .018, size=(8, 252))
        target = theme_rebalance.series(dates, x[:3], np.ones(3) / 3).daily
        for pair in ([0, 2], [0, 1], [1, 2], [3, 4]):
            with self.subTest(pair=pair):
                w, te, effective, baseline = optimize(x, target, pair, [0, 1, 2], 60, days=dates)
                self.assertEqual(effective, 100 if pair[0] < 3 else 0)
                self.assertAlmostEqual(sum(w), 1.)
                self.assertLess(te, baseline)
                replay = theme_rebalance.series(dates, x[pair], w).daily
                self.assertAlmostEqual(te, (replay-target).std(ddof=1) * np.sqrt(252), places=12)
                for delta in (-1e-6, 1e-6):
                    nearby = theme_rebalance.series(dates, x[pair], [w[0]+delta, w[1]-delta]).daily
                    self.assertLess(te, (nearby-target).std(ddof=1) * np.sqrt(252))
                reversed_w, *_ = optimize(x, target, pair[::-1], [0, 1, 2], 60, days=dates)
                self.assertEqual(reversed_w, w[::-1])

    def test_two_names_with_fixed_or_redundant_choices(self):
        dates = np.busday_offset("2024-01-02", np.arange(253)).astype(str).tolist()
        x = np.random.default_rng(42).normal(0, .02, (5, 252))
        x[4] = x[3]
        target = theme_rebalance.series(dates, x[:3], np.ones(3) / 3).daily
        for pct in (0, 1, 60, 99, 100):
            w, te, _, baseline = optimize(x, target, [3, 0], [0, 1, 2], pct, days=dates)
            self.assertEqual(w, [(100-pct) / 100, pct / 100])
            self.assertEqual(te, baseline)
        w, te, _, baseline = optimize(x, target, [3, 4], [0, 1, 2], 60, days=dates)
        self.assertEqual(w, [.5, .5])
        self.assertEqual(te, baseline)

    def test_quarterly_te_matches_drifted_holdings_and_beats_a_dense_grid(self):
        days = np.busday_offset("2024-01-08", np.arange(253)).astype(str).tolist()
        raw = np.random.default_rng(60).normal(0., .03, (5, 252))

        def replay(x, weights):
            # Independent position-value simulation for every candidate.
            balances = weights.copy()
            results = []
            for i in range(252):
                previous = balances.sum(axis=1)
                balances *= 1 + x[:, i]
                results.append(balances.sum(axis=1) / previous - 1)
                if days[i+1][5:7] in ("01", "04", "07", "10") and days[i][:7] != days[i+1][:7]:
                    balances = weights.copy()
            return np.array(results)

        selected = [0, 3, 4]
        splits = np.linspace(0., .4, 2001)
        grid = np.column_stack([np.full(len(splits), .6), splits, .4-splits])
        for amplitude in (1., 1e-4):
            x = raw * amplitude
            target = replay(x[:3], np.full((1, 3), 1 / 3))[:, 0]
            w, te, _, baseline = optimize(x, target, selected, [0, 1, 2], 60, days=days)
            self.assertAlmostEqual(w[0], .6)
            observed = replay(x[selected], np.array([w, [.6, .2, .2], *grid]))
            errors = (observed - target[:, None]).std(axis=0, ddof=1) * np.sqrt(252)
            self.assertAlmostEqual(te, errors[0], places=12)
            self.assertAlmostEqual(baseline, errors[1], places=12)
            self.assertLessEqual(te, min(errors[2:]) + 1e-12)

    def test_stalled_nonstationary_iteration_is_withheld(self):
        days = np.busday_offset("2024-01-08", np.arange(253)).astype(str).tolist()
        x = np.random.default_rng(70).normal(0., .03, (5, 252))
        with (patch("tuna_farm.theme_weights._solve", return_value=np.array([.6, .2, .2])),
              self.assertRaisesRegex(ValueError, "최적화")):
            optimize(x, x[0], [0, 3, 4], [0, 1, 2], 60, days=days)

    def test_optimum_matches_enumeration_including_nonnegativity_boundaries(self):
        x = np.random.default_rng(37).normal(0., .02, (7, 252))
        x[6] += 2*x[3]
        target = x[:3].mean(0)
        selected = [0, 1, 3, 4, 5, 6]
        group = np.array(selected) < 3
        covariance = np.cov(x[selected] - target)
        for pct in (10, 60, 93):
            w, te, _, _ = optimize(x, target, selected, [0, 1, 2], pct)
            best = float("inf")
            for active in range(1, 1 << len(selected)):
                keep = [j for j in range(len(selected)) if active & (1 << j)]
                if group[keep].all() or not group[keep].any():
                    continue
                # Each support fixes an equality-constrained quadratic. Reject
                # negative stationary allocations and retain the best feasible face.
                membership = np.array([group[keep], ~group[keep]], float)
                c = covariance[np.ix_(keep, keep)]
                system = np.block([[c, membership.T], [membership, np.zeros((2, 2))]])
                rhs = np.r_[np.zeros(len(keep)), pct/100, 1-pct/100]
                solution = np.linalg.solve(system, rhs)[:-2]
                if (solution >= 0.).all():
                    best = min(best, solution @ c @ solution)
            self.assertAlmostEqual(te**2, best*252, places=12)
            self.assertAlmostEqual(np.asarray(w) @ covariance @ w, best, places=12)

    def test_repeated_return_series_and_constant_offset(self):
        a, b = np.random.default_rng(8).normal(0., .01, (2, 252))
        y = .2*a + .8*b + .03
        x = np.vstack([y, y, y, a, a, b])
        w, te, effective, _ = optimize(x, y, [3, 4, 5], [0, 1, 2], 60)
        self.assertEqual(effective, 0)
        self.assertTrue(all(v >= 0 for v in w))
        self.assertAlmostEqual(w[0]+w[1], .2)
        self.assertAlmostEqual(w[2], .8)
        self.assertAlmostEqual(te, 0., places=12)
        self.assertAlmostEqual((w @ x[3:] - y).mean(), -.03)
