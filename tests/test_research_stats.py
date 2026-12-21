"""Synthetic known answers for the TRAIN-only selection diagnostics."""

import json
import math
import unittest
from copy import deepcopy

from tuna_farm.research_stats import _expected_max, _psr, _split_summary, evaluate


def family(common=0, length=128):
    # Twelve mutually orthogonal +/-1 sequences, with an optional shared component.
    def sign(i, k):
        return 1 if (i & k).bit_count() % 2 else -1

    return {
        str(k): [(sign(i, k) + common * sign(i, 15)) * .012 + .0001 * k
                 for i in range(length)]
        for k in range(1, 13)
    }


class ResearchStatsTests(unittest.TestCase):
    def test_bailey_lopez_de_prado_2014_numerical_example_pages_9_10(self):
        threshold = math.sqrt(.5 / 250) * _expected_max(100)
        self.assertAlmostEqual(threshold, .1132, places=4)
        dsr = _psr(2.5 / math.sqrt(250), threshold, 1250, -3, 10)
        self.assertAlmostEqual(dsr, .9004, places=4)
        self.assertIsNone(_expected_max(1))
        self.assertAlmostEqual(_expected_max(2), 1 / math.sqrt(math.pi), places=12)
        self.assertAlmostEqual(_expected_max(3), 1.5 / math.sqrt(math.pi), places=12)

    def test_skew_kurtosis_and_periodic_units(self):
        returns = {"a": [-1, 0, .5, 1] * 16, "b": [-1, 1] * 32}
        monthly = evaluate(returns, 12)["trials"]
        daily = evaluate(returns, 252)["trials"]
        self.assertAlmostEqual(monthly["a"]["sharpe"], .5809475019311126)
        self.assertAlmostEqual(monthly["a"]["skewness"], -.4346507595746658)
        self.assertAlmostEqual(monthly["a"]["kurtosis"], 1.8457142857142859)
        self.assertAlmostEqual(monthly["a"]["psr"], .9000010459846584)
        self.assertEqual(monthly["b"]["psr"], .5)
        self.assertEqual(monthly["a"]["psr"], daily["a"]["psr"])
        self.assertAlmostEqual(daily["a"]["sharpe"] / monthly["a"]["sharpe"], math.sqrt(21))

    def test_min_trl_is_total_observations_inverting_psr_at_zero(self):
        raw = {"a": [-1, 0, .5, 1] * 16, "b": [-1, 1] * 32, "c": [-2, 1] * 32}
        result = evaluate(raw, 12)
        self.assertEqual(result["min_trl_confidence"], .95)
        trial = result["trials"]["a"]
        n = trial["min_trl"]
        self.assertEqual(n, 105)
        self.assertEqual(n, evaluate(raw, 252)["trials"]["a"]["min_trl"])
        for t in (n - 1, n):
            psr = _psr(trial["periodic_sharpe"], 0, t, trial["skewness"], trial["kurtosis"])
            self.assertEqual(psr >= .95, t == n)
        for key in ("b", "c"):
            self.assertIsNone(result["trials"][key]["min_trl"])
            self.assertTrue(result["trials"][key]["min_trl_reason"])
        self.assertIsNone(evaluate({"a": [-1, 2] * 10}, 12)["trials"]["a"]["min_trl"])

    def test_walk_forward_expands_only_through_prior_observations(self):
        raw = family()
        wf = evaluate(raw, 252)["walk_forward"]
        self.assertEqual(wf["scope"], "TRAIN")
        self.assertEqual([f["train_n"] for f in wf["folds"]], [64, 80, 96, 112])
        self.assertEqual([f["test_n"] for f in wf["folds"]], [16] * 4)
        self.assertAlmostEqual(wf["mean_oos_sharpe"], .1 * math.sqrt(252 * 15 / 16))
        self.assertEqual(wf["oos_loss_rate"], 0)
        self.assertEqual(wf["below_median_rate"], 0)
        self.assertEqual(wf["coverage"], 1)
        raw["12"][112:] = [-1e300, 2e299] * 8
        shifted = evaluate(raw, 252)["walk_forward"]
        self.assertEqual(shifted["folds"][:3], wf["folds"][:3])
        self.assertEqual(shifted["folds"][-1]["winners"], ["12"])
        self.assertEqual(shifted["oos_loss_rate"], .25)
        self.assertEqual(shifted["below_median_rate"], .25)

    def test_walk_forward_shared_winners_and_missing_fold(self):
        raw = {"a": [-1, 1] * 16 + [-1, 2] * 16, "b": [-1, 1] * 16 + [-2, 1] * 16}
        wf = evaluate(raw, 12)["walk_forward"]
        self.assertEqual(wf["folds"][0]["winners"], ["a", "b"])
        self.assertEqual(wf["folds"][0]["mean_oos_sharpe"], 0)
        self.assertEqual(wf["oos_loss_rate"], .125)
        self.assertEqual(wf, evaluate(dict(reversed(raw.items())), 12)["walk_forward"])
        raw["b"][48:56] = [0] * 8
        partial = evaluate(raw, 12)["walk_forward"]
        self.assertEqual(partial["splits"], 3)
        self.assertEqual(partial["coverage"], .75)
        self.assertTrue(partial["folds"][2]["reason"])
        self.assertIsNone(partial["mean_oos_sharpe"])
        self.assertIsNone(partial["oos_loss_rate"])
        self.assertEqual(evaluate(family(length=63), 12)["walk_forward"]["splits"], 0)

    def test_orthogonal_trials_and_persistent_ranking(self):
        raw = family()
        original = deepcopy(raw)
        result = evaluate(raw, 252)
        self.assertEqual(raw, original)
        self.assertEqual(json.loads(json.dumps(result, allow_nan=False)), result)
        self.assertEqual(result["n_trials"], 12)
        self.assertEqual(result["n_observations"], 128)
        self.assertEqual(result["n_effective"], 12)
        self.assertEqual(result["mean_correlation"], 0)
        self.assertAlmostEqual(result["sharpe_std_periodic"], math.sqrt(13 * 127 / 128) / 120)
        winner = result["trials"]["12"]
        self.assertAlmostEqual(winner["psr"], .869181848444446)
        self.assertAlmostEqual(winner["dsr"], .7126101855823652)
        self.assertEqual(winner["dsr_independent"], winner["dsr"])
        self.assertIsNone(winner["dsr_small_n"])
        self.assertEqual(evaluate(raw, 12)["trials"]["12"]["dsr"], winner["dsr"])
        self.assertEqual(result["pbo"], 0)
        self.assertEqual(result["cscv"]["splits"], 70)
        self.assertAlmostEqual(result["cscv"]["mean_oos_sharpe"], 1.575)
        self.assertAlmostEqual(result["cscv"]["mean_logit"], math.log(12))
        self.assertEqual(result["cscv"]["oos_loss_rate"], 0)

    def test_correlation_sensitivity_and_small_sample_label(self):
        result = evaluate(family(common=1), 252)
        self.assertAlmostEqual(result["mean_correlation"], .5)
        self.assertAlmostEqual(result["n_effective"], 6.5)
        row = result["trials"]["12"]
        self.assertIsNone(row["dsr"])
        self.assertIn("소표본", row["reason"])
        self.assertLess(row["dsr_independent"], row["dsr_small_n"])
        self.assertLess(row["dsr_small_n"], row["psr"])
        near_duplicate = evaluate(family(common=8), 252)
        self.assertLess(near_duplicate["n_effective"], 2)
        self.assertIsNone(near_duplicate["trials"]["12"]["dsr_small_n"])
        self.assertIsNotNone(near_duplicate["trials"]["12"]["dsr_independent"])
        opposite = evaluate({"a": [-1, 2] * 20, "b": [1, -2] * 20}, 12)
        self.assertAlmostEqual(opposite["mean_correlation"], -1)
        self.assertEqual(opposite["n_effective"], 2)

    def test_all_splits_reverse_the_winner_even_with_identical_full_sharpes(self):
        # Any four blocks have nonzero drift. Their complements have the opposite drift.
        raw = {
            str(k): [(v + k * d / 1024) / 100
                     for d in (1, 2, 4, 8, 16, 32, 64, -127) for v in [-1, 1] * 4]
            for k in (-2, -1, 1, 2)
        }
        result = evaluate(raw, 12)
        self.assertIsNone(result["trials"]["2"]["dsr_small_n"])
        self.assertIn("차이가 없어", result["reason"])
        self.assertEqual(result["pbo"], 1)
        self.assertAlmostEqual(result["cscv"]["mean_logit"], -math.log(4))
        self.assertEqual(result["cscv"]["oos_loss_rate"], 1)
        self.assertGreater(result["cscv"]["mean_is_sharpe"], 0)
        self.assertLess(result["cscv"]["mean_oos_sharpe"], 0)

    def test_ties_are_order_independent_and_median_is_reported_separately(self):
        split = _split_summary([0, 0, 1, 1], [-1, 2, -2, 3])
        self.assertEqual(split["pbo"], .5)
        self.assertEqual(split["oos_loss_rate"], .5)
        self.assertEqual(split, _split_summary([1, 1, 0, 0], [3, -2, 2, -1]))
        tied = _split_summary([1, 0, 0, 0], [2, 2, 1, 3])
        self.assertEqual(tied["median_tie_rate"], 1)
        self.assertEqual(tied["pbo"], 0)
        self.assertEqual(tied["mean_logit"], 0)
        same = evaluate({str(i): [-1, 1] * 32 for i in range(12)}, 52)
        self.assertAlmostEqual(same["n_effective"], 1)
        self.assertIsNone(same["pbo"])
        self.assertIsNone(same["trials"]["1"]["dsr_independent"])

    def test_no_silent_trimming_or_dropping_bad_splits(self):
        result = evaluate(family(length=67), 52)
        self.assertEqual(sum(result["cscv"]["block_sizes"]), 67)
        self.assertEqual(result["cscv"]["splits"], 70)
        raw = family()
        raw["11"][:64] = [0] * 64
        result = evaluate(raw, 52)
        self.assertIsNone(result["pbo"])
        self.assertIn("분할", result["reason"])
        self.assertIsNotNone(result["trials"]["11"]["psr"])
        raw["11"] = [0] * 128
        result = evaluate(raw, 52)
        self.assertEqual(result["n_trials"], 12)
        self.assertIsNone(result["trials"]["11"]["sharpe"])
        self.assertIsNone(result["trials"]["12"]["dsr"])
        self.assertIsNotNone(result["trials"]["12"]["psr"])

    def test_inadequate_samples_are_not_padded(self):
        for raw in ({}, {"a": []}, {"a": [0]}, {"a": [-1, .2] * 14}):
            with self.subTest(raw=raw):
                result = evaluate(raw, 12)
                self.assertEqual(result["n_trials"], len(raw))
                self.assertIsNone(result["n_effective"])
                self.assertIsNone(result["pbo"])
                self.assertTrue(result["reason"])
                for row in result["trials"].values():
                    self.assertIsNone(row["psr"])
                    self.assertIsNone(row["dsr"])
                    self.assertTrue(row["reason"])
        single = evaluate({"a": [-.01, .02] * 32}, 12)
        self.assertEqual(single["n_effective"], 1)
        self.assertIsNone(single["trials"]["a"]["dsr_independent"])
        wide = evaluate({str(k): [-.01, .001 * k] * 16 for k in range(32)}, 12)
        self.assertIsNone(wide["n_effective"])
        self.assertIsNone(wide["trials"]["1"]["dsr"])
        self.assertIsNotNone(wide["trials"]["1"]["dsr_independent"])

    def test_rejects_invalid_family_or_units(self):
        for raw in ({"a": [0], "b": []}, {" ": []}, {"a": None}, None):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                evaluate(raw, 12)
        for invalid in (True, None, "1", float("nan"), math.inf, -math.inf, 10**400):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                evaluate({"a": [1, invalid]}, 12)
        for freq in (0, -1, True, None, 12.0, 10**400):
            with self.subTest(freq=freq), self.assertRaises(ValueError):
                evaluate({"a": []}, freq)
