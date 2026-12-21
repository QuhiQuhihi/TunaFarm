"""Synthetic known-answer and replay checks for the index research engine."""
import json
import unittest
from copy import deepcopy

from tuna_farm.index_engine import advance, backtest, generate

IDEA = {
    "theme": "합성 품질", "signal": "quality", "aum": 1000, "currency": "KRW",
    "benchmark_id": "PARENT", "peer_id": "PEER", "hedge_policy": "없음",
    "periods_per_year": 252, "data_kind": "synthetic", "as_of": "2026-01-07T00:00:00Z",
    "basis": "TR",
}
METHOD = {
    "method_id": "two", "count": 2, "cap": .55, "weighting": "equal",
    "buffer": 0, "rebalance": 1, "min_adv": 0, "signal": "quality",
}


def period(day=1, scores=(3, 2, 1), returns=(.2, 0, -.2)):
    start, end = [f"2026-01-0{d}T00:00:00Z" for d in (day, day + 1)]
    stocks = [
        {"security_id": s, "issuer_id": "I" + s, "sector": "Tech" if s == "A" else "Banks",
         "quality": q, "value": -q, "momentum": 0, "return": r, "adv": 1000, "available_at": start}
        for s, q, r in zip("ABCDE"[:len(scores)], scores, returns, strict=True)
    ]
    return {"start_at": start, "at": end, "available_at": end, "stocks": stocks,
            "benchmark": .02, "peer": .01, "rf": .0001, "source_ref": f"synthetic-{day}"}


class IndexEngineTests(unittest.TestCase):
    def test_proposals_are_finite_unique_and_include_infeasible_cases(self):
        methods = generate(IDEA)
        self.assertEqual(methods, generate(IDEA))
        self.assertEqual(len({m["method_id"] for m in methods}), 27)
        self.assertTrue(all(m["method_id"].isascii() for m in methods))
        self.assertEqual({m["min_adv"] for m in methods}, {0, 2000})
        self.assertEqual({m["count"] for m in methods}, {4, 6, 9})
        bad = next(m for m in methods if m["cap"] * m["count"] < 1)
        with self.assertRaisesRegex(ValueError, "cap"):
            backtest(IDEA, bad, [period()])

    def test_launch_cost_exposures_and_investable_comparators(self):
        result = advance(IDEA, METHOD, period())
        row = result["rows"][0]
        self.assertEqual(result["violations"], [])
        self.assertEqual(row["weights"], {"A": .5, "B": .5})
        self.assertEqual(row["issuer_weights"], {"IA": .5, "IB": .5})
        self.assertEqual(row["sectors"], {"Tech": .5, "Banks": .5})
        self.assertEqual(row["factors"], {"quality": 2.5, "momentum": 0, "value": -2.5})
        self.assertEqual(row["coverage"], 1)
        self.assertEqual(row["effective_issuers"], 2)
        self.assertEqual((row["turnover"], row["cost_bps"]), (1, 10))
        self.assertEqual((row["days"], row["stress_days"]), (5, 10))
        self.assertEqual((row["gross"], row["benchmark"], row["peer"]), (.1, .02, .01))
        self.assertAlmostEqual(row["net"], .099)
        self.assertAlmostEqual(row["excess"], .0989)
        self.assertAlmostEqual(row["simple"], -.001)
        self.assertAlmostEqual(result["state"]["weights"]["A"], 6 / 11)
        self.assertAlmostEqual(result["state"]["simple_weights"]["A"], .4)

    def test_drift_then_sale_costs_both_sides_and_buffer_keeps_incumbents(self):
        history = [period(), period(2, (1, 2, 3))]
        second = backtest(IDEA, METHOD, history)["rows"][1]
        self.assertEqual(second["weights"], {"B": .5, "C": .5})
        self.assertAlmostEqual(second["turnover"], 6 / 11)
        self.assertAlmostEqual(second["cost_bps"], 120 / 11)
        self.assertAlmostEqual(second["days"], 60 / 11)
        self.assertEqual(second["bottleneck"], "A")
        self.assertAlmostEqual(second["simple_turnover"], 1 / 15)
        buffered = backtest(IDEA, METHOD | {"buffer": 1}, history)["rows"][1]
        self.assertEqual(buffered["weights"], {"A": .5, "B": .5})
        self.assertAlmostEqual(buffered["turnover"], 1 / 22)
        self.assertAlmostEqual(buffered["cost_bps"], 10 / 11)

    def test_cap_redistributes_and_one_class_per_issuer(self):
        data = period(1, (5, 5, 4, 3, 2), (0,) * 5)
        data["stocks"][1]["issuer_id"] = "IA"
        method = METHOD | {"count": 4, "cap": .3, "weighting": "rank"}
        weights = advance(IDEA, method, data)["rows"][0]["weights"]
        self.assertEqual(set(weights), {"A", "C", "D", "E"})
        for sid, expected in zip("ACDE", (.3, .3, 4 / 15, 2 / 15), strict=True):
            self.assertAlmostEqual(weights[sid], expected)
        data["stocks"].reverse()
        self.assertEqual(advance(IDEA, method, data)["rows"][0]["weights"], weights)
        data["stocks"][-2]["adv"] += 1
        self.assertIn("B", advance(IDEA, method, data)["rows"][0]["weights"])
        with self.assertRaisesRegex(ValueError, "min_adv"):
            advance(IDEA, method | {"min_adv": 1001}, data)

    def test_point_in_time_ignores_current_returns_and_later_signals(self):
        history = [period(), period(2)]
        original = backtest(IDEA, METHOD, history)
        history[1]["stocks"][0]["quality"] = -100
        self.assertEqual(original["rows"][0], backtest(IDEA, METHOD, history)["rows"][0])
        history[0]["stocks"][2]["return"] = 3
        changed = backtest(IDEA, METHOD, history)
        self.assertEqual(original["rows"][0]["weights"], changed["rows"][0]["weights"])
        self.assertNotEqual(original["rows"][0]["simple"], changed["rows"][0]["simple"])

    def test_signal_changes_members_and_assumptions_scale_cost_and_capacity(self):
        idea = IDEA | {"signal": "value", "aum": 2000, "participation": .05, "cost_bps": 20}
        method = METHOD | {"signal": "value"}
        first = advance(idea, method, period())["rows"][0]
        self.assertEqual(first["weights"], {"C": .5, "B": .5})
        self.assertEqual(first["signal_exposure"], -1.5)
        self.assertEqual((first["days"], first["stress_days"]), (20, 40))
        self.assertAlmostEqual(first["net"], -.102)
        for patch in ({"signal": "quality"}, {"cap": 1.1}, {"buffer": -1}, {"rebalance": 0},
                      {"count": False}, {"weighting": "other"}, {"extra_rule": 1}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                advance(idea, method | patch, period())

    def test_forward_state_matches_batch_across_rebalance_and_json_roundtrip(self):
        method = METHOD | {"rebalance": 3}
        history = [period()] + [period(i, (1, 2, 3)) for i in range(2, 5)]
        frozen = deepcopy((IDEA, method, history))
        batch = backtest(IDEA, method, history)
        state, rows = None, []
        for data in history:
            prior = deepcopy(state)
            step = advance(IDEA | {"as_of": data["at"]}, method, data, state)
            self.assertEqual(prior, state)
            state = json.loads(json.dumps(step["state"], allow_nan=False, sort_keys=True))
            rows.extend(step["rows"])
        self.assertEqual(batch, {"state": state, "rows": rows, "violations": []})
        self.assertEqual(frozen, (IDEA, method, history))
        self.assertEqual([r["rebalanced"] for r in rows], [True, False, False, True])
        self.assertEqual((rows[1]["turnover"], rows[1]["cost_bps"], rows[1]["days"]), (0, 0, 0))
        self.assertAlmostEqual(rows[1]["weights"]["A"], 6 / 11)
        self.assertAlmostEqual(rows[1]["signal_drift"], 16 / 11 - 2.5)
        self.assertEqual(rows[3]["signal_drift"], 0)

    def test_reject_future_stale_unaligned_or_missing_evidence(self):
        for patch in ({"available_at": "2026-01-01T00:00:01Z"}, {"adv": 0}, {"currency": "USD"},
                      {"return": -1.1}, {"quality": float("nan")}, {"security_id": "B"},
                      {"issuer_id": ""}, {"value": None}, {"momentum": True},
                      {"observed_at": "2025-12-01T00:00:00Z"}):
            data = period()
            data["stocks"][0].update(patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                advance(IDEA | {"limits": {"max_age_days": 1}}, METHOD, data)
        for patch in ({"peer": None}, {"basis": "PR"}, {"benchmark_id": "X"}, {"rf": False},
                      {"start_at": "2026-01-01"}, {"available_at": "2026-01-08T00:00:00Z"},
                      {"available_at": "2026-01-01T00:00:00Z"}, {"source_ref": ""}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                advance(IDEA, METHOD, period() | patch)
        with self.assertRaises(ValueError):
            backtest(IDEA, METHOD, [period(), period(3)])
        late = period() | {"available_at": "2026-01-02T00:00:01Z"}
        with self.assertRaises(ValueError):
            backtest(IDEA, METHOD, [late, period(2)])

    def test_no_silent_liquidation_or_change_of_rules(self):
        state = advance(IDEA, METHOD, period())["state"]
        data = period(2)
        for idea, method in ((IDEA, METHOD | {"rebalance": 2}), (IDEA | {"aum": 999}, METHOD)):
            with self.assertRaises(ValueError):
                advance(idea, method, data, state)
        for index in (0, 2):  # A candidate holding and a simple-only holding.
            data = period(2)
            data["stocks"].pop(index)
            with self.assertRaisesRegex(ValueError, "자료 누락"):
                advance(IDEA, METHOD, data, state)
        state["weights"]["A"] = .1
        with self.assertRaisesRegex(ValueError, "합계"):
            advance(IDEA, METHOD, period(2), state)

    def test_only_explicit_limits_apply_and_launch_is_separate(self):
        limits = {"max_turnover": 0, "max_days": 4, "max_stress_days": 9, "max_cost_bps": 9,
                  "max_issuer_weight": .45, "max_sector_weight": .49, "min_signal": 2.6}
        idea = IDEA | {"limits": limits}
        result = backtest(idea, METHOD, [period(), period(2)])
        first, second = result["rows"]
        problems = result["violations"]
        self.assertNotIn("max_turnover", " ".join(v for v in problems if first["start_at"] in v))
        self.assertIn("max_turnover", " ".join(v for v in problems if second["start_at"] in v))
        for key in limits:
            self.assertIn(key, " ".join(problems))
        for patch in ({"limits": {"max_typo": .3}}, {"signal": "other"}, {"participation": 0},
                      {"cost_bps": -1}, {"periods_per_year": True}, {"aum": float("inf")}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                generate(IDEA | patch)


if __name__ == "__main__":
    unittest.main()
