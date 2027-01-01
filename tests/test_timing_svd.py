"""Offline checks for market-timing SVD, including independent correlation PCA."""

import json
import unittest

from tuna_farm.timing_data import EQUITY, SECTORS

try:
    import numpy as np
except ImportError:
    np = None
else:
    from tuna_farm import timing_svd as svd


def _sample(n=390):
    days = np.busday_offset("2021-01-01", np.arange(n)).astype(str).tolist()
    rng = np.random.default_rng(1313)
    common, style = rng.normal(size=(2, n, 1))
    noise = rng.normal(size=(n, len(EQUITY)))
    changes = .008 * common + .006 * style * np.linspace(-1, 1, len(EQUITY)) + .004 * noise
    levels = 100 * np.cumprod(1 + changes, axis=0)
    return days, {s: levels[:, j].tolist() for j, s in enumerate(EQUITY)}


@unittest.skipIf(np is None, "NumPy is required for market timing")
class TimingSVDTests(unittest.TestCase):
    def test_week_fixed_columns_and_scores_use_the_prior_fit(self):
        days, prices = _sample()
        prices["XLRE"][-3] = None
        prices["XLRE"][-4] = None
        point = svd.analyze(days, prices, 5)[-1]
        self.assertEqual((point["n"], point["excluded"]), (5, ["XLRE"]))
        self.assertNotIn("XLRE", point["factors"][0]["loadings"])
        self.assertEqual(point["residual_bp"], {})
        scores = svd.market_scores(days, prices, 5)
        self.assertEqual(len(scores), 131)
        base = list(scores.values())[:-5]
        self.assertAlmostEqual(np.mean(base), 0.)
        self.assertAlmostEqual(np.std(base, ddof=1), 1.)
        prices["SPY"][-1] *= 2
        changed = svd.market_scores(days, prices, 5)
        np.testing.assert_allclose(list(changed.values())[:-1], list(scores.values())[:-1])
        self.assertNotEqual(changed[days[-1]], scores[days[-1]])

    def test_stock_scores_never_span_missing_sessions(self):
        days, prices = _sample()
        prices["XLF"][-10] = None
        scores = svd.market_scores(days, prices, 21)
        self.assertNotIn(days[-10], scores)
        self.assertNotIn(days[-9], scores)
        self.assertIn(days[-8], scores)
        self.assertEqual(len(scores), 145)
        self.assertFalse(svd.analyze(days, prices, 21)[-1]["residual_bp"])
        self.assertEqual(svd.market_scores(days[:30], prices, 21), {})

    def test_variance_shares_loadings_and_scores_by_independent_eigendecomposition(self):
        days, prices = _sample()
        basket = dict(currency="USD", dates=days, levels=prices["SPY"])
        results = svd.analyze(days, prices, 126, basket)
        self.assertEqual([p["month"] for p in results], [-3, -1, 0])
        for point in results:
            self.assertEqual(point["n"], 126)
            i = days.index(point["date"])
            self.assertEqual(point["start"], days[i-126])
            self.assertEqual(point["change_from"], days[i-20])
            self.assertEqual(point["move_from"], days[i-20])
            levels = np.column_stack([prices[k][i-126:i+1] for k in EQUITY])
            x = levels[1:] / levels[:-1] - 1
            corr = np.corrcoef(x.T)
            eigenvalues, eigenvectors = np.linalg.eigh(corr)
            self.assertAlmostEqual(point["sector_share"],
                                   np.linalg.eigvalsh(corr[4:, 4:])[-1] / len(SECTORS))
            self.assertGreater(point["factors"][0]["loadings"]["SPY"], 0)
            centered = x - x.mean(axis=0)
            z = centered / x.std(axis=0, ddof=1)
            principal = z @ eigenvectors[:, -1]
            fit = np.outer(principal, principal @ centered / (principal @ principal))
            np.testing.assert_allclose(list(point["residual_bp"].values()),
                                       (centered - fit)[-20:].mean(axis=0)*10_000, atol=1e-9)
            for j, factor in enumerate(point["factors"]):
                self.assertAlmostEqual(factor["share"], eigenvalues[-j-1] / len(EQUITY))
                coeffs = eigenvectors[:, -j-1]
                scores = ((x - x.mean(axis=0)) / x.std(axis=0, ddof=1)) @ coeffs
                scores /= scores.std(ddof=1)
                observed = np.array([factor["loadings"][k] for k in EQUITY])
                if coeffs @ observed < 0:
                    scores *= -1
                correlations = [np.corrcoef(v, scores)[0, 1] for v in x.T]
                np.testing.assert_allclose(observed, correlations, atol=1e-10)
                self.assertAlmostEqual(factor["move"], scores[-20:].mean())
                if point["month"] == 0:
                    self.assertAlmostEqual(point["exposure"]["correlations"][j],
                                           factor["loadings"]["SPY"])
                else:
                    self.assertEqual(point["exposure"], {})
        json.dumps(results, allow_nan=False)

    def test_missing_sessions_remove_both_pairs_and_enforce_coverage_boundary(self):
        days, prices = _sample(64)
        # 63 candidate daily returns, of which 12 are unusable. 51/63 passes.
        for j in range(5, 35, 5):
            prices["XLK"][j] = None
        accepted = svd.analyze(days, prices, 63)[-1]
        self.assertEqual(accepted["n"], 51)
        self.assertEqual(len(accepted["factors"]), 3)
        prices["XLB"][0] = None
        withheld = svd.analyze(days, prices, 63)[-1]
        self.assertEqual(withheld["n"], 50)
        self.assertFalse(withheld["factors"])
        self.assertIn("80%", withheld["reason"])
        # A missing latest return cannot be replaced with an older one.
        days, prices = _sample(64)
        prices["XLK"][-2] = None
        latest = svd.analyze(days, prices, 63)[-1]
        self.assertEqual(latest["n"], 61)
        self.assertFalse(latest["factors"])
        self.assertIn("기준일", latest["reason"])
        self.assertIn(f"정보기술 (XLK) {days[-2]}", latest["reason"])

    def test_recent_moves_use_common_pairs_and_breadth_uses_only_complete_histories(self):
        days, prices = _sample()
        point = svd.analyze(days, prices)[-1]
        market = prices["SPY"][-1] / prices["SPY"][-21] - 1
        equal = prices["RSP"][-1] / prices["RSP"][-21] - 1
        self.assertAlmostEqual(point["cap_gap"], market - equal)
        prices["XLI"][-6] = None
        prices["RSP"][-6] = 0
        partial = svd.analyze(days, prices)[-1]
        self.assertEqual(partial["change_from"], days[-21])
        self.assertEqual(partial["move_from"], days[-23])
        self.assertEqual(partial["n"], 124)
        self.assertIsNone(partial["cap_gap"])
        self.assertIsNone(partial["changes"]["XLI"])
        self.assertEqual(set(partial["leaders"]), set(SECTORS) - {"XLI"})
        returns = [prices[s][-1] / prices[s][-21] - 1 for s in partial["leaders"]]
        self.assertEqual(returns, sorted(returns, reverse=True))
        self.assertEqual(partial["positive"], sum(v > 0 for v in returns))

    def test_unmatched_basket_or_currency_does_not_invalidate_market(self):
        days, prices = _sample(64)
        levels = prices["SPY"].copy()
        basket = dict(currency="KRW", dates=days, levels=levels)
        wrong = svd.analyze(days, prices, 63, basket)[-1]
        self.assertIn("통화", wrong["exposure"]["reason"])
        basket["currency"] = "USD"
        for j in range(5, 35, 5):
            levels[j] = None
        enough = svd.analyze(days, prices, 63, basket)[-1]
        self.assertEqual(enough["exposure"]["n"], 51)
        self.assertIn("correlations", enough["exposure"])
        levels[0] = None
        held = svd.analyze(days, prices, 63, basket)[-1]
        self.assertEqual(held["exposure"]["n"], 50)
        self.assertNotIn("correlations", held["exposure"])
        self.assertEqual(wrong["factors"], held["factors"])
        basket.update(levels=[100.] * len(days))
        self.assertIn("변동", svd.analyze(days, prices, 63, basket)[-1]["exposure"]["reason"])

    def test_earlier_fit_is_unchanged_by_later_prices(self):
        days, prices = _sample()
        earlier = svd.analyze(days, prices, 252)
        cutoff = days.index(earlier[1]["date"])
        for i in range(cutoff + 1, len(days)):
            prices["SPY"][i] *= 1 + .02 * (i-cutoff)
        later = svd.analyze(days, prices, 252)
        self.assertEqual(earlier[:2], later[:2])
        self.assertNotEqual(earlier[2]["factors"], later[2]["factors"])

    def test_nonidentifiable_components_and_short_or_invalid_input(self):
        days, prices = _sample(64)
        one = {k: prices["SPY"] for k in EQUITY}
        short, _, latest = svd.analyze(days, one, 63)
        self.assertFalse(short["factors"])
        self.assertAlmostEqual(latest["factors"][0]["share"], 1)
        for factor in latest["factors"][1:]:
            self.assertEqual(factor["loadings"], {})
            self.assertIsNone(factor["move"])
        one["SPY"] = [1.] * len(days)
        self.assertFalse(svd.analyze(days, one, 63)[-1]["factors"])
        with self.assertRaises(ValueError):
            svd.analyze(days, prices, 42)
        with self.assertRaises(ValueError):
            svd.analyze(days[::-1], prices)
        with self.assertRaises(ValueError):
            svd.analyze(days[:-1], prices)
        self.assertEqual(svd.anniversary("2024-03-31", -1), "2024-02-29")
