"""Prospective paper accounting on a synthetic calendar. No live files or API calls."""

import unittest
from copy import deepcopy
from datetime import date, timedelta

from tuna_farm import paper_portfolio as paper


def day(n):
    return (date(2026, 1, 1) + timedelta(days=n - 1)).isoformat()


def stamp(n):
    return day(n) + "T09:00:00Z"


def basket(known, order="ABCDEFGH"):
    return {"available_at": stamp(known), "digest": order,
            "basket": [{"security_id": k, "weight": (8 - i) / 36} for i, k in enumerate(order)]}


class PaperPortfolioTests(unittest.TestCase):
    def setUp(self):
        self.stocks = {k: {"name": k, "identifier": k, "issuer": k, "issue": "",
                           "prices": {}, "amounts": {}, "adv": {}} for k in "ABCDEFGH"}
        self.panel = {"dates": [], "rows": self.stocks, "issues": {}, "ace": {}}
        self.data = {"panel": self.panel, "baskets": {day(20): basket(21)}, "meta": {}}
        self.through(21)

    def through(self, n):
        for i in range(len(self.panel["dates"]) + 1, n + 1):
            self.panel["dates"].append(day(i))
            self.panel["ace"][day(i)] = 100.
            for row in self.stocks.values():
                row["prices"][day(i)] = 100.
                row["adv"][day(i)] = row["amounts"][day(i)] = 100e9
        self.data["meta"].update(end=day(n), available_at=stamp(n))

    def test_start_freezes_only_available_inputs_and_waits_for_next_korean_session(self):
        self.data["baskets"][day(21)] = basket(23, "HGFEDCBA")
        state = paper.start(self.data, "W4R5", day(21) + "T15:10:00Z")
        self.assertEqual(state["cutoff"], day(22))
        self.assertFalse(state["selected"]["weights"])
        self.assertIsNone(paper.performance([]))
        plan = state["selected"]["pending"]
        self.assertEqual((plan["signal"], plan["basket"]), (day(21), day(20)))
        self.assertEqual(set(plan["weights"]), set("ABCD"))
        self.assertAlmostEqual(plan["estimate"]["stress_days"], .6)
        self.through(22)
        self.assertEqual(paper.advance(self.data, state, [], stamp(22)), (state, []))
        self.through(23)
        opened, rows = paper.advance(self.data, state, [], stamp(23))
        self.assertEqual([r["day"] for r in rows], [day(23)])
        self.assertEqual(opened["selected"]["weights"], plan["weights"])
        self.assertEqual(paper.performance(rows)["intervals"], 0)

    def test_first_cost_drift_and_independent_comparators(self):
        state = paper.start(self.data, "L6E20", stamp(21))
        self.through(23)
        self.stocks["A"]["prices"][day(23)] = 160.
        self.panel["ace"][day(23)] = 104.
        marked, rows = paper.advance(self.data, state, [], stamp(23))
        result = paper.performance(rows)
        self.assertEqual(result["intervals"], 1)
        self.assertAlmostEqual(rows[0]["selected"]["net"], -.001)
        self.assertAlmostEqual(result["gross"]["return"], 10)
        self.assertAlmostEqual(result["net"]["return"], 9.89)
        self.assertAlmostEqual(result["simple"]["return"], 100 * (.999 * 1.075 - 1))
        self.assertAlmostEqual(result["ace"]["return"], 4)
        self.assertAlmostEqual(result["turnover"], 100)
        self.assertAlmostEqual(result["cost_bp"], 10)
        self.assertAlmostEqual(marked["selected"]["weights"]["A"], 160 / 660)
        self.assertEqual(paper.advance(self.data, marked, rows, stamp(23)), (marked, []))

    def test_late_review_uses_previous_weights_until_after_the_actual_decision(self):
        state = paper.start(self.data, "W4E5", stamp(21))
        self.through(28)
        self.stocks["A"]["prices"][day(28)] = 130.
        marked, rows = paper.advance(self.data, state, [], stamp(28))
        self.assertEqual([r["day"] for r in rows if r["selected"]["execution"]], [day(22)])
        self.assertEqual(paper.performance(rows)["delays"], 2)
        self.assertIsNone(marked["simple"]["pending"])
        plan = marked["selected"]["pending"]
        self.assertEqual(plan["signal"], day(28))
        self.through(29)
        self.stocks["A"]["prices"][day(29)] = 160.
        rebalanced, (row,) = paper.advance(self.data, marked, rows, stamp(29))
        trial = row["selected"]
        # Four equal initial stakes worth 430 before this close and 460 at this close.
        turnover = 160 / 460 - .25
        self.assertEqual(trial["execution"], plan)
        self.assertAlmostEqual(trial["gross"], 460 / 430 - 1)
        self.assertAlmostEqual(trial["turnover"], turnover)
        self.assertAlmostEqual(trial["net"], (460 / 430) * (1 - 2 * turnover * .001) - 1)
        self.assertAlmostEqual(rebalanced["selected"]["weights"]["A"], .25)
        self.assertIsNone(row["simple"]["execution"])

    def test_scheduled_rebalance_preserves_different_clocks(self):
        state = paper.start(self.data, "M6R5", stamp(21))
        events = {"simple": [], "selected": []}
        history = []
        for n in range(22, 44):
            self.through(n)
            state, (row,) = paper.advance(self.data, state, history, stamp(n))
            history.append(row)
            for key, days in events.items():
                if row[key]["execution"]:
                    days.append(n)
                    self.assertEqual(row[key]["execution"]["signal"], day(n-1))
        self.assertEqual(events["selected"], [22, 27, 32, 37, 42])
        self.assertEqual(events["simple"], [22, 42])
        self.assertEqual(paper.performance(history)["delays"], 0)

    def test_unavailable_or_untradable_observations_leave_pending_state_intact(self):
        with self.assertRaises(ValueError):
            paper.start(self.data, "L6E20", stamp(20))
        state = paper.start(self.data, "L6E20", stamp(21))
        original = deepcopy(state)
        self.through(22)
        self.data["meta"]["available_at"] = stamp(23)
        with self.assertRaises(ValueError):
            paper.advance(self.data, state, [], stamp(22))
        self.data["meta"]["available_at"] = stamp(22)
        for field, wrong in (("amounts", 0), ("prices", None), ("prices", float("nan"))):
            bad = deepcopy(self.data)
            bad["panel"]["rows"]["A"][field][day(22)] = wrong
            with self.subTest(field=field, wrong=wrong), self.assertRaises(ValueError):
                paper.advance(bad, state, [], stamp(22))
        self.assertEqual(state, original)

    def test_historical_corrections_and_calendar_changes_stop_the_next_mark(self):
        state = paper.start(self.data, "M6R20", stamp(21))
        self.through(24)
        state, history = paper.advance(self.data, state, [], stamp(24))
        self.through(25)
        prices = self.stocks["A"]["prices"]
        prices.update({k: price/2 for k, price in prices.items()})
        _, rows = paper.advance(self.data, state, history, stamp(25))
        self.assertEqual([r["day"] for r in rows], [day(25)])
        for series in (prices, self.panel["ace"]):
            before = series[day(23)]
            series[day(23)] += 1
            with self.assertRaises(ValueError):
                paper.advance(self.data, state, history, stamp(25))
            series[day(23)] = before
        self.panel["dates"].remove(day(23))
        with self.assertRaises(ValueError):
            paper.advance(self.data, state, history, stamp(25))
