"""Synthetic, offline checks for the ACE index study and its reserved period."""
import unittest
from datetime import date, timedelta
from statistics import fmean, stdev

from tuna_farm import index_study as study


def basket(order="ABCDEFGH"):
    return {"basket": [{"security_id": key, "weight": (8 - i) / 36}
                       for i, key in enumerate(order)]}


class IndexStudyTests(unittest.TestCase):
    def setUp(self):
        self.d = [(date(2026, 1, 1) + timedelta(days=i)).isoformat() for i in range(34)]
        self.rows = {
            key: {"name": key, "issue": "", "issuer": key, "prices": dict.fromkeys(self.d, 100.),
                  "adv": dict.fromkeys(self.d, 100e9), "amounts": dict.fromkeys(self.d, 100e9)}
            for key in "ABCDEFGH"
        }
        self.panel = {"dates": self.d, "ace": dict.fromkeys(self.d, 100.),
                      "rows": self.rows, "issues": {}}
        self.baskets = {self.d[20]: basket()}

    def train(self):
        return study.train(self.panel, self.baskets)

    def test_mandates_and_infeasible_caps_remain_visible(self):
        self.assertEqual(study.rule_for({}, passive=True), "L6E20")
        self.assertEqual(study.rule_for({}, passive=False), "M6R20")
        with self.assertRaises(ValueError):
            study.rule_for({"index_every": "1"}, passive=False)
        result = self.train()
        self.assertEqual((len(result["trials"]), result["failed"]), (36, 6))
        rejected = {r for r, t in result["trials"].items() if t["status"] == "failed"}
        self.assertEqual(rejected, {s + "4C" + k for s in "LMW" for k in ("5", "20")})
        self.assertTrue(rejected.isdisjoint(result["stats"]["trials"]))
        self.assertEqual(study.validate(self.panel, self.baskets, result, "M4C5")["selected"]["status"], "failed")
        weights = result["trials"]["W4R5"]["events"][0]["weights"]
        for key, expected in zip("ABCD", (.3, .3, 4 / 15, 2 / 15), strict=True):
            self.assertAlmostEqual(weights[key], expected)

    def test_first_signal_waits_for_basket_and_ignores_next_close(self):
        d = self.d
        self.baskets = {d[22]: basket(), d[23]: basket("HGFEDCBA")}
        self.rows["H"]["prices"].update(dict.fromkeys(d[23:], 500.))
        result = self.train()
        self.assertEqual(result["start"], 23)
        for rule in ("M4E5", "W4E5"):
            first, second = result["trials"][rule]["events"]
            self.assertEqual((first["basket"], first["signal"], first["day"]), (d[22], d[22], d[23]))
            self.assertEqual(set(first["weights"]), set("ABCD"))
            self.assertEqual((second["basket"], second["signal"], second["day"]), (d[23], d[27], d[28]))
            self.assertIn("H", second["weights"])

    def test_reserve_changes_cannot_affect_any_training_output(self):
        before = self.train()
        self.assertEqual(before["dates"], self.d[21:30])
        self.assertEqual(before["reserved"], 4)
        self.baskets[self.d[30]] = basket("HGFEDCBA")
        self.panel["ace"][self.d[30]] = 150.
        del self.rows["A"]["prices"][self.d[30]]
        self.assertEqual(self.train(), before)
        reserve = study.validate(self.panel, self.baskets, before, "W4E5")
        self.assertEqual(reserve["selected"]["status"], "failed")
        self.assertEqual(reserve["ace"]["net"][0], .5)

    def test_drift_cost_and_rebalance_clock_cross_the_split(self):
        d = self.d
        prices = self.rows["A"]["prices"]
        prices.update(dict.fromkeys(d[22:28], 200.))
        prices.update(dict.fromkeys(d[28:30], 400.))
        prices.update(dict.fromkeys(d[30:], 300.))
        result = self.train()
        train = result["trials"]["W4E5"]
        # After A doubles, A is 40%. Returning to 25% costs 10 bp on each side.
        self.assertEqual([e["day"] for e in train["events"]], [d[21], d[26]])
        self.assertAlmostEqual(train["turnover"], 115.)
        self.assertAlmostEqual(train["cost_bp"], 13.)
        self.assertAlmostEqual(train["gross"], 56.25)
        self.assertAlmostEqual(train["return"], 100 * (1.249 * .9997 * 1.25 - 1))
        self.assertAlmostEqual(train["double_cost"], 100 * (1.248 * .9994 * 1.25 - 1))
        self.assertAlmostEqual(train["closing"]["A"], .4)
        reserve = study.validate(self.panel, self.baskets, result, "W4E5")
        self.assertEqual(reserve["dates"], d[29:])
        self.assertEqual(reserve["simple"]["events"], [])
        path = reserve["selected"]
        self.assertEqual([e["day"] for e in path["events"]], [d[31]])
        self.assertAlmostEqual(path["net"][0], -.10)
        # A's drifted weight is 1/3 at the next reset. There is no second launch.
        self.assertAlmostEqual(path["cost_bp"], 2 * (1 / 3 - .25) * 10)
        self.assertAlmostEqual(path["loss"], 100 * (1 - .90 * (1 - 1 / 6000)))

    def test_stats_use_distinct_train_net_excess_paths(self):
        self.panel["ace"][self.d[23]] = 125.
        stats = self.train()["stats"]
        self.assertEqual((stats["n_observations"], stats["n_trials"], len(stats["trials"])), (8, 1, 30))
        excess = [-.001, -.25, .20, 0., 0., 0., 0., 0.]
        trial = stats["trials"]["L6E20"]
        self.assertAlmostEqual(trial["periodic_sharpe"], fmean(excess) / stdev(excess))
        self.assertIsNone(trial["psr"])
        self.assertIsNone(trial["dsr"])
        self.assertIsNone(stats["pbo"])

    def test_one_line_per_issuer_and_liquidity_tiebreak(self):
        self.rows["B"]["issuer"] = "A"
        self.rows["B"]["adv"][self.d[20]] *= 2
        result = self.train()
        # Disclosed weight prefers A. Flat price signals favor B by ADV, then ID.
        for rule, expected in (("W4E5", "ACDE"), ("L4E5", "BCDE"), ("M4E5", "BCDE")):
            self.assertEqual(set(result["trials"][rule]["events"][0]["weights"]), set(expected))
        self.assertEqual(set(result["simple"]["events"][0]["weights"]), set("BCDEFGH"))

    def test_signal_requires_all_prices_positive_adv_and_confirmed_identity(self):
        del self.rows["A"]["prices"][self.d[0]]
        self.rows["B"]["prices"][self.d[15]] = float("nan")
        self.rows["C"]["adv"][self.d[20]] = float("inf")
        self.panel["issues"][self.d[20]] = {"D": "식별 미확인"}
        result = self.train()
        first = result["trials"]["W4E20"]["events"][0]
        self.assertEqual(set(first["excluded"]), set("ABCD"))
        self.assertEqual(set(first["weights"]), set("EFGH"))
        self.assertEqual(result["trials"]["W6E20"]["status"], "failed")

    def test_missing_prices_liquidity_or_benchmark_are_not_imputed(self):
        for field, index, value in (("prices", 23, None), ("prices", 24, -100.),
                                    ("amounts", 21, 0.), ("amounts", 21, float("nan"))):
            with self.subTest(field=field, value=value):
                data = self.rows["A"][field]
                prior = data[self.d[index]]
                data[self.d[index]] = value
                self.assertEqual(self.train()["trials"]["W4E5"]["status"], "failed")
                data[self.d[index]] = prior
        self.panel["ace"][self.d[22]] = float("nan")
        result = self.train()
        self.assertEqual(result["ace"]["status"], "failed")
        self.assertEqual(result["stats"]["n_trials"], 0)

    def test_stress_liquidity_flags_a_review_without_dropping_the_trial(self):
        self.rows["A"]["adv"][self.d[20]] = 40e9
        result = self.train()
        trial = result["trials"]["W4E20"]
        self.assertEqual((trial["status"], trial["bottleneck"]), ("review", "A"))
        self.assertAlmostEqual(trial["days"], .625)
        self.assertAlmostEqual(trial["stress_days"], 1.25)
        self.assertAlmostEqual(trial["capacity"], 8e9)
        self.assertIn("W4E20", result["stats"]["trials"])
