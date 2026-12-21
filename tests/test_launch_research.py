"""Synthetic launch cohorts for chronology, leakage, closures and forecast attribution."""

import json
import unittest
from copy import deepcopy
from datetime import UTC, datetime, timedelta

from tuna_farm.launch_research import assess, review_launch

NOW = "2025-01-31T16:00:00+09:00"
STRONG = {"peer_flow_rate": .05, "momentum": .10, "volatility": .17, "competitors": 3, "cost_bps": 12}
WEAK = {"peer_flow_rate": -.02, "momentum": -.03, "volatility": .31, "competitors": 14, "cost_bps": 24}


def market(at, features):
    return dict(source="fixture-market-v1", cohort="synthetic-v1", observed_at=at,
                available_at=at, **features)


def candidate(**overrides):
    signals = market(NOW, STRONG)
    signals.update(target_aum=100, delays=[dict(months=3, **WEAK)])
    return {"idea_id": "A", "currency": "USD", "as_of": NOW, "observations": 22, "net_return": .07,
                "benchmark_return": .06, "dsr": .71, "reviewed_limits": True, "violations": [],
                "market": signals} | overrides


def history(count=24):
    launches = []
    for i in range(count):
        strong = i % 2 == 0
        start = datetime(2006 + i//2, 1 if strong else 7, 1, tzinfo=UTC)
        outcomes = {}
        for h in (3, 6, 12):
            # The higher demand group deliberately has worse investor outcomes.
            closed = not strong and h == 12
            known = start + timedelta(days=31*h + 1)
            outcomes[str(h)] = {
                "source": f"fixture-{i}-{h}", "available_at": known.isoformat(), "closed": closed,
                "net_flow": 10*h if strong else -5*h, "aum": 100+10*h if strong else 60-5*h,
                "excess_return": -.01 if strong else .02, "risk": .12 if strong else .08,
                "max_drawdown": -.25 if strong else -.12,
            }
        launches.append({"launch_id": f"P{i}", "launched_at": start.isoformat(), "currency": "USD",
                             "market": market(start.isoformat(), STRONG if strong else WEAK),
                             "outcomes": outcomes})
    return launches


class LaunchResearchTests(unittest.TestCase):
    def test_holdout_errors_closures_and_investor_tradeoff(self):
        inputs, peers = candidate(), history()
        snapshot = deepcopy((inputs, peers))
        result = assess(inputs, peers)
        self.assertEqual(snapshot, (inputs, peers))
        self.assertEqual(result, assess(inputs, peers[::-1]))
        self.assertEqual(result, json.loads(json.dumps(result, allow_nan=False)))
        self.assertEqual(result["review_status"], "pending")
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["timing"], "now")
        self.assertEqual(result["priority"], 1)
        self.assertIn("초과수익률이 더 낮", result["reason"])
        self.assertIn("위험이 더 높", result["reason"])
        self.assertIn("백테스트", result["reason"])
        self.assertAlmostEqual(result["portfolio"]["excess_return"], .01)
        check = result["validation"]["12"]
        self.assertEqual((check["available"], check["closed"]), (24, 12))
        self.assertEqual((check["train"], check["purged"], check["scored"]), (14, 2, 8))
        self.assertEqual(check["metrics"]["target_probability"]["baseline_error"], .25)
        self.assertEqual(check["metrics"]["target_probability"]["model_error"], 0)
        self.assertEqual(check["metrics"]["aum"]["baseline_error"], 110)
        now, later = result["scenarios"]
        self.assertEqual(later["launch_at"], "2025-04-30T16:00:00+09:00")
        for h in ("3", "6", "12"):
            forecast = now["forecasts"][h]
            self.assertEqual(forecast["net_flow"], 10*int(h))
            self.assertEqual(forecast["aum"], 100+10*int(h))
            self.assertEqual(forecast["target_probability"], 1)
            self.assertLess(forecast["ranges"]["target_probability"][0], 1)
            self.assertAlmostEqual(forecast["excess_return"], -.01)
            self.assertAlmostEqual(forecast["risk"], .12)
            self.assertAlmostEqual(forecast["max_drawdown"], -.25)
        self.assertEqual(later["forecasts"]["12"]["net_flow"], -60)
        self.assertEqual(later["forecasts"]["12"]["aum"], 0)
        self.assertEqual(later["forecasts"]["12"]["target_probability"], 0)
        self.assertEqual(len(later["forecasts"]["12"]["neighbors"]), 12)

    def test_no_invented_assumptions_or_extrapolation(self):
        inputs = candidate()
        inputs["market"].update(WEAK, delays=[dict(months=3, **STRONG)])
        self.assertEqual(assess(inputs, history())["timing"], "delay_3m")
        for delays in ([], [dict(months=3, **WEAK)], [dict(months=6, **STRONG) | {"cost_bps": 55}]):
            inputs["market"]["delays"] = delays
            decision = assess(inputs, history())
            self.assertEqual(decision["status"], "watch")
            self.assertIsNone(decision["priority"])
            self.assertIsNone(decision["timing"])
        self.assertEqual(decision["scenarios"][1]["forecasts"]["12"]["reason"], "outside_sample")

    def test_cost_and_crowding_each_affect_neighbors_when_the_other_inputs_match(self):
        for field in ("cost_bps", "competitors"):
            inputs, peers = candidate(), history()
            inputs["market"]["delays"] = [dict(months=3, **STRONG) | {field: WEAK[field]}]
            for row in peers:
                condition = row["market"][field]
                row["market"].update(STRONG)
                row["market"][field] = condition
            result = assess(inputs, peers)
            self.assertEqual(result["timing"], "now")
            inputs["market"]["delays"][0][field] = STRONG[field]
            self.assertIsNone(assess(inputs, peers)["timing"])

    def test_portfolio_blocks_do_not_erase_demand_analysis(self):
        for change in ({"violations": ["risk"]}, {"reviewed_limits": False}, {"observations": 0}):
            result = assess(candidate(**change), history())
            self.assertFalse(result["portfolio"]["ready"])
            self.assertEqual(result["status"], "hold")
            self.assertIsNone(result["priority"])
            self.assertEqual(result["scenarios"][0]["forecasts"]["12"]["aum"], 220)

    def test_missing_backtest_dsr_prevents_ranking(self):
        result = assess(candidate(dsr=None), history())
        self.assertEqual(result["status"], "watch")
        self.assertIn("DSR", result["reason"])
        self.assertIsNone(result["timing"])
        self.assertIsNone(result["priority"])
        self.assertEqual(result["scenarios"][1]["forecasts"]["12"]["target_probability"], 0)

    def test_missing_mature_closure_is_not_counted_as_a_survivor(self):
        peers = history()
        peers[1]["outcomes"]["12"]["available_at"] = "2025-01-31T07:00:01Z"
        result = assess(candidate(), peers)
        check = result["validation"]["12"]
        self.assertEqual((check["matured"], check["available"]), (24, 23))
        self.assertEqual(check["metrics"]["aum"]["reason"], "incomplete_cohort")
        self.assertIsNone(result["scenarios"][0]["forecasts"]["12"]["aum"])
        self.assertEqual(result["scenarios"][0]["forecasts"]["6"]["aum"], 160)
        self.assertIsNone(result["timing"])

    def test_insufficient_or_clustered_history(self):
        self.assertEqual(assess(candidate(market={}), [])["scenarios"], [])
        clustered = history()
        for row in clustered:
            row["launched_at"] = row["market"]["observed_at"] = row["market"]["available_at"] = (
                clustered[0]["launched_at"])
        for peers in ([], history(10), clustered):
            result = assess(candidate(dsr=None), peers)
            self.assertEqual(result["status"], "watch")
            self.assertIsNone(result["priority"])
            self.assertIsNone(result["scenarios"][0]["forecasts"]["3"]["net_flow"])

    def test_only_comparable_and_available_inputs(self):
        peers = history(7)
        peers[0]["currency"] = "EUR"
        peers[1]["market"]["cohort"] = "other-benchmark"
        peers[2]["launch_id"] = "A"
        peers[3]["market"]["available_at"] = NOW
        peers[4]["launched_at"] = "2027-01-01T00:00:00Z"
        peers[5]["outcomes"]["6"].update(available_at="2025-01-31T07:00:01Z", aum=-1)
        peers[6]["outcomes"]["6"].update(available_at="2025-01-31T07:00:00Z")
        result = assess(candidate(), peers)
        self.assertEqual(result["comparable"], 2)
        self.assertEqual(result["excluded"], {"different_basis": 2, "own_launch": 1,
                                                   "stale_or_unavailable": 1, "future_launch": 1})
        self.assertEqual(result["validation"]["6"]["available"], 1)
        self.assertEqual(result["validation"]["6"]["sources"][0]["launch_id"], "P6")
        self.assertEqual(result["validation"]["3"]["available"], 2)
        for dates in ({"observed_at": "2024-11-01T00:00:00Z"},
                      {"available_at": "2025-01-31T07:00:01Z"}):
            inputs = candidate()
            inputs["market"].update(dates)
            self.assertEqual(assess(inputs, peers)["scenarios"], [])

    def test_later_corrections_do_not_leak_into_holdout_training(self):
        peers = history()
        peers[0]["outcomes"]["12"].update(available_at=peers[16]["launched_at"], aum=9000)
        check = assess(candidate(), peers)["validation"]["12"]
        self.assertEqual(check["purged"], 3)
        self.assertEqual(check["metrics"]["aum"]["model_error"], 0)
        self.assertEqual(check["metrics"]["aum"]["baseline_error"], 110)

    def test_bad_holdout_or_missing_metric_withholds_only_affected_forecasts(self):
        peers = history()
        for row in peers[16:]:
            row["outcomes"]["12"]["risk"] = .08 if row["market"]["competitors"] == 3 else .12
        del peers[1]["outcomes"]["12"]["excess_return"]
        result = assess(candidate(), peers)
        checks = result["validation"]["12"]["metrics"]
        self.assertEqual(checks["risk"]["reason"], "no_improvement")
        self.assertEqual(checks["excess_return"]["reason"], "incomplete_metric")
        self.assertIsNone(result["priority"])
        self.assertIsNone(result["scenarios"][0]["forecasts"]["12"]["risk"])
        self.assertEqual(result["scenarios"][0]["forecasts"]["12"]["target_probability"], 1)
        self.assertAlmostEqual(result["scenarios"][0]["forecasts"]["6"]["risk"], .12)

    def test_invalid_input_is_not_a_zero(self):
        for overrides in ({"dsr": float("nan")}, {"net_return": True},
                          {"observations": -1}, {"as_of": "2025-01-31T16:00:00"}):
            with self.assertRaises(ValueError):
                assess(candidate(**overrides), [])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            assess(candidate(), history(1) * 2)
        for update in ({"aum": 1}, {"available_at": "2006-09-01T00:00:00Z"},
                       {"closed": 1}, {"max_drawdown": .4}, {"risk": -.01}):
            peers = history(2)
            peers[1]["outcomes"]["12"].update(update)
            with self.assertRaises(ValueError):
                assess(candidate(), peers)

    def test_actual_errors_are_signed_and_cutoff_specific(self):
        frozen = assess(candidate(), history())
        actual = {"idea_id": "A", "launch_id": "Fund-X", "currency": "USD", "launched_at": NOW,
                      "market": {"cohort": "synthetic-v1"}, "outcomes": {
                          "3": {"source": "launch-3", "available_at": "2025-05-01T16:00:00+09:00",
                                    "closed": False, "net_flow": 20, "aum": 90, "risk": .14},
                          "6": {"source": "launch-6", "available_at": "2025-08-01T16:00:00+09:00",
                                    "closed": False, "net_flow": 70, "aum": 135}}}
        early = review_launch(frozen, actual, "2025-04-30T16:00:00+09:00")
        self.assertEqual(early["results"], {})
        result = review_launch(frozen, actual, "2025-05-02T00:00:00Z")
        self.assertEqual(result["schedule_shift_days"], 0)
        shifted = review_launch(frozen, actual, "2025-05-02T00:00:00Z", "delay_3m")
        self.assertEqual(shifted["schedule_shift_days"], -89)
        self.assertEqual(list(result["results"]), ["3"])
        errors = result["results"]["3"]["actual_minus_forecast"]
        self.assertEqual((errors["aum"], errors["target_probability"], errors["net_flow"]), (-40, -1, -10))
        self.assertAlmostEqual(errors["risk"], .02)
        self.assertNotIn("excess_return", errors)
        for overrides in ({"idea_id": "B"}, {"currency": "EUR"}, {"market": {"cohort": "foreign"}}):
            with self.assertRaises(ValueError):
                review_launch(frozen, actual | overrides, "2025-08-15T00:00:00Z")


if __name__ == "__main__":
    unittest.main()
