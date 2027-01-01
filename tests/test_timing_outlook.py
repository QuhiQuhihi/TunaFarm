"""Direct horizon replay, including missing or ambiguous evidence."""
import json
import unittest
from datetime import date

from tuna_farm import timing_data

try:
    import numpy as np
except ImportError:
    np = None
else:
    from tuna_farm import timing_outlook as model


@unittest.skipIf(np is None, "NumPy required")
class TimingOutlookTests(unittest.TestCase):
    def setUp(self):
        self.n = 1249
        self.days = np.busday_offset("2020-05-01", np.arange(self.n)).astype(str).tolist()
        self.calendar = list(map(date.fromisoformat, self.days))
        rng = np.random.default_rng(317)
        x = np.arange(self.n)
        weekly = np.sin(x / 36)
        self.levels = 100*np.exp(np.cumsum(
            rng.normal(.002*weekly, np.where(x % 180 < 90, .006, .023))))
        up = 5 + np.round(3*weekly)
        self.participation = np.column_stack([up, up])
        self.spread = np.cos(x/27) / 100

    def report(self, n=None):
        return model.analyze(self.days[:n], self.levels[:n], self.participation[:n], self.spread[:n], market=True)

    def test_views_publish_only_finite_direction_vol_breadth_and_credit(self):
        d = self.report()
        json.dumps(d, allow_nan=False)
        for key, axis in zip(("points", "vol", "breadth", "credit"), model.STATES):
            points = d[key]
            self.assertEqual([q["month"] for q in points], list(model.MONTHS))
            for q in points:
                self.assertEqual(len(q["probs"]), len(model.STATES[axis]))
                self.assertAlmostEqual(sum(q["probs"]), 1)
                self.assertIn(q["label"], model.STATES[axis])
            for q in points[3:]:
                self.assertGreater(q["pairs"], q["validation"]["n"])
                self.assertGreater(q["validation"]["n"], 0)
                self.assertLessEqual(q["validation"]["independent"], q["validation"]["n"])
            self.assertEqual(points[-1]["status"], "scenario")
            self.assertIsNone(points[-1]["range"])
            self.assertGreater(points[3]["pairs"], points[6]["pairs"])
        self.assertNotEqual(d["points"][3]["probs"], d["points"][6]["probs"])

    def test_same_historical_state_at_every_cutoff_and_no_future_targets(self):
        d = self.report()
        i = self.days.index(d["points"][0]["date"])
        seen = self.report(i+1)
        for key in ("points", "vol", "breadth", "credit"):
            self.assertEqual(seen[key][2]["label"], d[key][0]["label"])
            self.assertAlmostEqual(seen[key][2]["value"], d[key][0]["value"])
        self.levels[i+1:] *= 2
        self.spread[i+1:] *= -1
        self.participation[i+1:] = 0
        self.assertEqual(self.report(i+1), seen)
        self.assertEqual(self.report()["history"][:len(seen["history"])], seen["history"])
        for m in model.MONTHS[3:]:
            pairs = model._pairs(self.calendar[:i+1], m)
            self.assertTrue(all(a < b <= i and self.calendar[b] <= due <= self.calendar[i]
                                for a, b, due in pairs))
            self.assertTrue(all(self.calendar[b+1] > due for _, b, due in pairs if b < i))

    def test_score_matches_independent_walk_forward_at_monthly_origins(self):
        days = self.calendar
        pairs = model._pairs(days, 3)
        close, states, _ = model._signals(self.levels, self.participation, self.spread)
        scored = model._score(days, states, close, pairs, 0, 3)
        expected = []
        for start, end, _ in pairs:
            completed = [(a,b) for a,b,_ in model._pairs(days[:start+1], 3)]
            forecast = model._estimate(states[:start+1], close[:start+1], completed, start, 0, 3)
            if forecast is not None and states[end, 0] >= 0:
                expected.append(sum((p-(j == states[end, 0]))**2 for j,p in enumerate(forecast[0])))
        self.assertEqual(scored["n"], len(expected))
        self.assertAlmostEqual(scored["error"], sum(expected)/len(expected))

    def test_missing_sector_cannot_flip_majority_and_credit_is_not_fabricated(self):
        ticks = timing_data.SECTORS
        levels = {s: [100.]*(self.n-1) + [101. if i < 6 else 98.] for i,s in enumerate(ticks)}
        levels[ticks[-1]][-2] = None
        self.participation = model.breadth(levels, self.n)
        self.assertEqual(list(self.participation[-1]), [6,7])
        self.spread[-1] = np.nan
        d = self.report()
        self.assertEqual(d["breadth"][2]["label"], "참여 우세")
        self.assertTrue(all(q["status"] == "held" for q in d["credit"][2:]))
        self.assertIsNotNone(d["points"][3]["probs"])
        levels[ticks[0]][-1] = 99.
        self.participation = model.breadth(levels, self.n)
        self.assertEqual(list(self.participation[-1]), [5,6])
        self.assertIsNone(self.report()["breadth"][2]["label"])

    def test_flat_or_volatile_prices_do_not_expand_the_band_without_limit(self):
        for change, noise, state in ((.03, 0, 1), (.031, 0, 0), (.10, .08, 1), (.11, .08, 0),
                                      (-.10, .08, 1), (-.11, .08, 2), (-.17, .05, 2)):
            daily = np.sin(np.arange(63))*noise
            daily += np.log1p(change)/63 - daily.mean()
            levels = np.exp(np.r_[0., daily.cumsum()])
            _, signals, _ = model._signals(levels, self.participation[:64], self.spread[:64])
            self.assertEqual(signals[-1, 0], state)

    def test_boundary_states_are_not_forced_by_missing_history(self):
        for sign, label in [(1,"상승"), (0,"횡보"), (-1,"하락")]:
            # Both signed paths clear the 3% minimum band on the 63rd return.
            self.levels = 100*np.exp(sign*np.arange(self.n)*.0006)
            self.assertEqual(self.report(64)["points"][2]["label"], label)
        d = self.report(63)
        self.assertTrue(all(q["status"]=="held" for q in d["points"]))
        self.assertIsNone(self.report(273)["vol"][2]["rank"])
        self.levels[-1] = np.nan
        d = self.report()
        self.assertTrue(all(q["status"]=="held" for q in d["points"][2:]))
        self.assertTrue(all(q["status"]=="held" for q in d["vol"][2:]))
        self.assertIsNotNone(d["credit"][3]["probs"])

    def test_six_matured_pairs_allow_a_distribution_without_picking_a_false_winner(self):
        days = self.calendar[:140]
        pairs = [(i, i+21, days[i+21]) for i in range(0, 111, 22)]
        features = np.zeros((len(days), 4), dtype=int)
        for i, (_, end, _) in enumerate(pairs):
            features[end, 0] = 2 if i % 2 else 0
        prices = np.ones(len(days))
        horizons = {1: pairs, 3: pairs[:-1], 6: [], 12: []}
        points = model._points(days, prices, features, [prices], 0, horizons)
        self.assertEqual(points[3]["label"], "상승·하락 경합")
        self.assertIsNone(points[3]["rank"])
        self.assertEqual(points[3]["status"], "scenario")
        self.assertEqual(points[3]["probs"][0], points[3]["probs"][2])
        self.assertIsNone(points[4]["probs"])
