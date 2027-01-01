"""Independent checks for local market regime replay, with no accounts or live data."""

import itertools
import json
import math
import unittest

try:
    import numpy as np
except ImportError:
    np = None
else:
    from tuna_farm import timing_regime as regime


def _synthetic(n=1250):
    days = np.busday_offset("2021-01-01", np.arange(n)).astype(str).tolist()
    risk = np.resize(np.repeat([.002, .008, .02], [90, 60, 70]), n)
    values = {}
    for i, name in enumerate(regime.ASSETS):
        r = np.random.default_rng(i + 168).normal(0, risk)
        values[name] = (100 * np.exp(np.cumsum(r))).tolist()
    return days, values


@unittest.skipIf(np is None, "NumPy is required for market timing")
class RegimeMathTests(unittest.TestCase):
    def test_forward_backward_matches_all_paths_and_breaks(self):
        # Enumerate paths independently, including a reset after a missing close.
        p = np.array([[.70, .24, .06], [.15, .80, .05], [.30, .02, .68]])
        emit = np.random.default_rng(61).uniform(size=(5, 3))
        for resets in ({0}, {0, 2}):
            mass, counts = np.zeros_like(emit), np.zeros_like(p)
            for path in itertools.product(range(3), repeat=len(emit)):
                weight = math.prod(emit[t, k] * (1/3 if t in resets else p[path[t-1], k])
                                   for t, k in enumerate(path))
                for t, k in enumerate(path):
                    mass[t, k] += weight
                    if t not in resets:
                        counts[path[t-1], k] += weight
            reset = np.array([[t in resets for t in range(len(emit))]])
            state, pairs = regime._posterior(emit[None], p[None], reset)
            np.testing.assert_allclose(state[0], mass / mass.sum(axis=1, keepdims=True))
            np.testing.assert_allclose(pairs[0], counts / mass[0].sum())

    def test_cross_asset_risk_and_dependence(self):
        r = np.random.default_rng(52).normal(0, .01, size=(64, 8))
        fast = .90 * (r[:63]**2).mean(axis=0) + .10 * r[63]**2
        slow = .97 * r[:63].T @ r[:63] / 63 + .03 * np.outer(r[63], r[63])
        corr = slow[0, 4] / math.sqrt(slow[0, 0] * slow[4, 4])
        expected = [.5 * math.log(x) for x in
                    [fast[:3].mean(), fast[3:5].mean(), fast[5], fast[6:].mean()]]
        np.testing.assert_allclose(regime._features(r)[0], [*expected, math.atanh(corr)])

    def test_forecast_horizon_and_gates_are_independent(self):
        transition = np.array([[.99, .005, .005], [.1, .8, .1], [.10, .01, .89]])
        model = np.array([1., 0., 0.]), transition, np.ones(3)/3, 0., np.array([.001, .01, .05])
        path = np.array([(model[0] @ np.linalg.matrix_power(transition, n)) for n in range(1, 64)])
        p, band = regime._forecast(model, 3)
        np.testing.assert_allclose(p, path[-1])
        self.assertAlmostEqual(math.log1p(band[0, 1]), 1.2815515655446004 * math.sqrt(sum(path @ model[4])))
        stats = dict(n=12, independent=8, error=.1, baseline=.2, persistence=.2,
                     range_error=.1, range_baseline=.2, coverage=.70)
        for change, passed, valid_range in [({}, True, True), (dict(n=11), False, False),
                                            (dict(independent=7), False, False),
                                            (dict(persistence=.1), False, True),
                                            (dict(baseline=.1), False, True),
                                            (dict(coverage=.699), True, False),
                                            (dict(range_baseline=.1), True, False)]:
            with self.subTest(change=change):
                point = dict(month=3, range=None)
                regime._project(point, model, {**stats, **change})
                self.assertEqual(point["status"] == "validated", passed)
                self.assertEqual(point["range"] is not None, valid_range)

    def test_missing_pair_not_bridged(self):
        positions, r = regime._returns({"X": [1., 2., None, 9., 18., 0, np.inf, 3., 6.]}, ("X",), 9)
        self.assertEqual(positions.tolist(), [1, 4, 8])
        self.assertEqual(r[:, 0].tolist(), [1.] * 3)


@unittest.skipIf(np is None, "NumPy is required for market timing")
class RegimeReplayTests(unittest.TestCase):
    def test_replay_conserves_probability_and_uses_only_then_available_observations(self):
        days, prices = _synthetic()
        result = regime.analyze(days, prices, market=True)
        self.assertEqual(result["symbols"], list(regime.ASSETS))
        self.assertEqual([p["month"] for p in result["points"]], [-3, -1, 0, 1, 3, 6, 12])
        for p in result["points"]:
            self.assertAlmostEqual(sum(p["probs"]), 1)
            self.assertTrue(all(0 <= x <= 1 for x in p["probs"]))
            self.assertEqual(p["label"], regime.LABELS[np.argmax(p["probs"])])
        earlier = result["points"][0]
        k = days.index(earlier["date"]) + 1
        replay = regime.analyze(days[:k], {s: v[:k] for s, v in prices.items()}, market=True)
        np.testing.assert_allclose(earlier["probs"], replay["points"][2]["probs"], atol=1e-12)
        self.assertEqual(result["points"][3]["status"], "validated")
        self.assertEqual(len(result["points"][3]["range"]), 2)
        long = result["points"][-1]
        self.assertEqual(long["status"], "scenario")
        self.assertLess(long["validation"]["independent"], 8)
        self.assertIsNone(long["range"])
        json.dumps(result, allow_nan=False)

    def test_equity_fallback_and_unavailable_current_close(self):
        days, prices = _synthetic(800)
        prices["DBC"] = [None] * len(days)
        prices["SPY"][-1] = None
        result = regime.analyze(days, prices, market=True)
        self.assertEqual(result["symbols"], ["SPY", "EFA", "EEM"])
        self.assertIn("주식 전용", result["issues"][0])
        self.assertEqual(result["points"][1]["status"], "observed")
        for p in result["points"][2:]:
            self.assertEqual(p["status"], "held")
            self.assertIsNone(p["probs"])
            self.assertIsNone(p["range"])

    def test_basket_can_run_without_market_symbols_and_preserves_gaps(self):
        days, prices = _synthetic(900)
        levels = prices["EFA"]
        levels[-150] = None  # Falls inside every complete 12-month test period.
        levels[-3] = None  # Two recent closes suffice to resume the daily filter.
        result = regime.analyze(days, {"BASKET": levels}, "BASKET")
        self.assertEqual(result["observations"], 895)
        self.assertEqual(result["history"][0][1], 100)
        self.assertEqual(result["history"][-3][1:], [None, None, None])
        self.assertEqual(result["history"][-2][1:], [None, None, None])
        self.assertEqual(result["history"][-1][0], days[-1])
        self.assertEqual(regime.LABELS[result["history"][-1][2]], result["points"][2]["label"])
        np.testing.assert_allclose(result["history"][-1][3], result["points"][2]["probs"], atol=1e-8)
        self.assertEqual(result["points"][2]["status"], "observed")
        self.assertEqual(result["points"][-1]["validation"]["n"], 0)
        self.assertIsNone(result["points"][-1]["validation"]["error"])
        json.dumps(result, allow_nan=False)

    def test_first_eligible_observation_flat_tape_and_invalid_dates(self):
        days, prices = _synthetic(568)
        last = regime.analyze(days, prices)
        self.assertEqual(last["points"][2]["status"], "observed")
        for dates, data in [(days[:-1], {"SPY": prices["SPY"][:-1]}),
                            (days, {"SPY": [100.] * len(days)}), (days, {})]:
            self.assertTrue(all(p["status"] == "held" for p in regime.analyze(dates, data)["points"]))
        with self.assertRaises(ValueError):
            regime.analyze(days[::-1], prices)
        with self.assertRaises(ValueError):
            regime.analyze(days[:-1], prices)
