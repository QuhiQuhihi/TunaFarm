"""Synthetic saved selections, disjoint listing histories and local US closes."""

import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from tuna_farm import timing_data, timing_theme, timing_view, workflow_research

try:
    import numpy as np
except ImportError:
    np = None
else:
    from tuna_farm import timing_outlook, timing_stocks

_DAYS = [f"2024-01-0{d}" for d in (2, 3, 4, 5, 8, 9)]


@unittest.skipIf(np is None, "NumPy is required for market timing")
class TimingThemeTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.home / "US_stocks_ETFs_CUSIP_ISIN_MIC_CA_replay.sqlite"
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE periods(listing_id PRIMARY KEY,symbol,mic,country,currency,asset_type,isin,cusip,name);
                CREATE TABLE identifier_periods(period_id PRIMARY KEY,listing_id,symbol,mic,currency,
                                                asset_type,isin,cusip,first_session,last_session);
                CREATE TABLE prices(listing_id,period_id,trade_date,open,high,low,close,adjusted_close,
                                    adjustment_factor,lookup_ok,action_bounded,volume);
                CREATE INDEX dates ON prices(trade_date);
            """)
            for listing, ticker, prices in ((1, "ABC", [10, 20, 10, 10, 15, 12]),
                                            (2, "DEF", [20, 20, 20, 20, 40, 50])):
                cusip = f"FAKE{listing:05}"
                args = ticker, "XNAS", "USD", "Stock", "US"+cusip+"0", cusip
                db.execute("INSERT INTO periods VALUES(?,?,?,'US',?,?,?,?,?)", (listing, *args, ticker))
                db.execute("INSERT INTO identifier_periods VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (listing+2, listing, *args, _DAYS[0], _DAYS[-1]))
                db.executemany("INSERT INTO prices VALUES(?,?,?,?,?,?,?,?,1,1,1,1000)",
                               ((listing, listing+2, day, px, px, px, px, px)
                                for day, px in zip(_DAYS, prices, strict=True)))
            db.commit()
        self.select()

    def select(self, day=_DAYS[3]):
        self.panel = timing_data.load_panel(self.home)
        names = timing_stocks.resolve(_DAYS[:_DAYS.index(day)+1], ["ABC", "DEF"],
                                       home=self.home, snapshot=self.panel["snapshot"])
        self.basket = dict(as_of=day, snapshot=self.panel["snapshot"],
                           members=[{k: m[k] for k in ("symbol", "name", "isin", "listing_id", "mic")}
                                    for m in names])

    def replay(self, day=_DAYS[-1]):
        return timing_theme.replay(self.panel, self.basket, day, home=self.home)

    def edit(self, sql):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(sql)

    def test_equal_initial_dollars_no_daily_reset_replay_labels_and_short_regime(self):
        initial = self.path.read_bytes()
        result = self.replay()
        self.assertEqual(initial, self.path.read_bytes())
        self.assertEqual(result["dates"], _DAYS)
        self.assertEqual(result["levels"], [100, 150, 100, 100, 175, 185])
        self.assertEqual(result["rebalance"], "buy_hold")
        self.assertEqual((result["currency"], result["data_kind"]), ("USD", "retrospective"))
        self.assertIn("비용 차감 전", result["basis"])
        self.assertIn("부족", result["issues"][0])
        report = timing_outlook.analyze(result["dates"], result["levels"],
                                        [(None, None)]*len(_DAYS), [None]*len(_DAYS))
        self.assertTrue(all(p["status"] == "held" for p in report["points"]))

    def test_stock_pc1_drifts_within_a_quarter_and_unknown_rules_are_withheld(self):
        self.basket.update(method="stock_pc1", seeds=["ABC", "DEF", "ZZZ"], window=252)
        result = self.replay()
        self.assertEqual(result["rebalance"], "quarterly")
        self.assertEqual(result["stage"], "동일비중 (분기 리밸런싱)")
        np.testing.assert_allclose(result["levels"], [100, 150, 100, 100, 175, 185])
        self.basket["method"] = "unknown"
        self.assertFalse(self.replay()["levels"])

    def test_zero_weight_name_does_not_limit_history_or_require_an_endpoint_quote(self):
        self.edit("UPDATE prices SET volume=0 WHERE listing_id=2 AND trade_date IN ('2024-01-04','2024-01-09');")
        self.select()
        self.basket.update(method="stock_pc1_weighted", weighting="optimized", weights=[1., 0.])
        result = self.replay()
        self.assertEqual(result["dates"], _DAYS)
        np.testing.assert_allclose(result["levels"], [100, 200, 100, 100, 150, 120])
        self.assertEqual(len(self.basket["members"]), 2)
        self.basket["weights"] = [.99, .01]
        self.assertFalse(self.replay()["levels"])
        self.assertEqual(self.replay(_DAYS[-2])["dates"], _DAYS[3:-1])

    def test_missing_or_invalid_weights_are_never_renormalized_or_replaced(self):
        self.basket.update(method="stock_pc1_weighted", weighting="optimized")
        self.assertFalse(self.replay()["dates"])
        for weights in ([1.], [1., 0., 0.], [.5, .4], [float("nan"), 0.], [-.25, 1.25]):
            with self.subTest(weights=weights):
                self.basket["weights"] = weights
                self.assertFalse(self.replay()["levels"])

    def selection_history(self):
        self.enterContext(patch.dict(os.environ, TUNA_FARM_DELIVERY=str(self.home)))
        days = np.busday_offset("2021-01-04", np.arange(810)).astype(str).tolist()
        risk = np.resize(np.repeat([.004, .012, .025], 60), len(days)-1)
        r = np.random.default_rng(28).normal(0, risk, (3, len(risk)))
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                DELETE FROM prices;
                INSERT INTO periods VALUES(3,'ZZZ','XNAS','US','USD','Stock','USFAKE000030','FAKE00003','ZZZ');
                INSERT INTO identifier_periods VALUES(5,3,'ZZZ','XNAS','USD','Stock','USFAKE000030',
                                                       'FAKE00003',NULL,NULL);
            """)
            db.execute("UPDATE identifier_periods SET first_session=?,last_session=?", (days[0], days[-1]))
            for i, returns in enumerate(r, start=1):
                values = 100*np.r_[1., np.cumprod(1+returns)]
                db.executemany("INSERT INTO prices VALUES(?,?,?,?,?,?,?,?,1,1,1,1000)",
                               ((i, i+2, day, px, px, px, px, px) for day, px in zip(days, values, strict=True)))
            db.commit()
        self.panel = timing_data.load_panel(self.home)
        chosen = len(days)-7
        basket_returns, target = r[:2].mean(axis=0), r.mean(axis=0)
        width = 504
        sample = slice(chosen-width, chosen)
        te = float((basket_returns-target)[sample].std(ddof=1)*np.sqrt(252))
        self.basket.update(method="stock_pc1", seeds=["ABC", "DEF", "ZZZ"], window=width,
                           market_corr=.7, eligible=3,
                           tracking_error=te, start=days[chosen-width], as_of=days[chosen],
                           snapshot=self.panel["snapshot"])
        return days, r, target, sample

    @staticmethod
    def quarterly(days, r, weights):
        values = np.array(weights)*100
        levels = [100.]
        for i, row in enumerate(r.T, 1):
            values *= 1 + row
            wealth = values.sum()
            levels.append(wealth)
            if days[i][5:7] in ("01", "04", "07", "10") and days[i][:7] != days[i-1][:7]:
                values = np.array(weights)*wealth
        return levels

    def test_history_requirement_at_64_common_closes(self):
        days, _, _, _ = self.selection_history()
        self.basket["as_of"] = days[62]
        self.assertIn("부족", self.replay(days[62])["issues"][0])
        self.assertEqual(self.replay(days[63])["issues"], [])

    def test_saved_pc1_uses_full_quarterly_replay_and_preserves_daily_selection_te(self):
        days, r, target, sample = self.selection_history()
        basket_returns, te = r[:2].mean(axis=0), self.basket["tracking_error"]
        replay = self.replay(days[-1])
        np.testing.assert_allclose(replay["levels"], self.quarterly(days, r[:2], [.5, .5]))
        self.assertAlmostEqual((basket_returns-target)[sample].std(ddof=1)*np.sqrt(252), te)

        desk = SimpleNamespace(team_home=self.home, idea_path=self.home / "ideas.sqlite", personal=False)
        key = workflow_research.save_basket(desk, "writer", self.basket, "임시 바스켓", "비공개 내용")["idea_id"]
        result = timing_view.view(desk, dict(idea_id=key, version="1"))
        timing = result["overview"]["timing"]
        self.assertEqual(timing["basket"]["rebalance"], "quarterly")
        self.assertNotIn("levels", timing["basket"])
        self.assertEqual(timing["basket"]["start"], days[0])
        self.assertEqual(timing["basket"]["theme_basket"]["start"], days[sample.start])
        report = timing["reports"][2][1]
        self.assertEqual(report["observations"], len(days)-1)
        self.assertEqual(report["history"][-1][0], days[-1])
        self.assertTrue(all(q["probs"] for q in report["points"]))
        for text in ("동일비중 (분기 리밸런싱)", f"연환산 추적오차 {te:.2%}", "24개월", "ZZZ",
                     days[sample.start], days[sample.stop]):
            self.assertIn(text, result["html"])
        self.assertNotIn("비공개 내용", result["html"])

    def test_saved_fixed_weights_match_selection_te_and_drive_the_entire_timing_replay(self):
        days, r, target, sample = self.selection_history()
        # Both retained names are seeds. The minimum variance weight on the first
        # name is the slope of (target - second) on (first - second).
        x, y = (r[0] - r[1])[sample], (target - r[1])[sample]
        w = float(np.cov(x, y)[0, 1] / x.var(ddof=1))
        self.assertNotAlmostEqual(w, .5)
        optimized = w*r[0] + (1-w)*r[1]
        opt_te = float((optimized-target)[sample].std(ddof=1)*np.sqrt(252))
        equal_te = self.basket["tracking_error"]
        self.assertLess(opt_te, equal_te)
        self.basket.update(method="stock_pc1_weighted", seed_pct=60, equal_te=equal_te, optimized_te=opt_te)
        desk = SimpleNamespace(team_home=self.home, idea_path=self.home / "ideas.sqlite", personal=False)
        for rule, weights, expected, te, stage in (
            ("optimized", [w, 1-w], optimized, opt_te, "최적 비중 (분기 리밸런싱)"),
            ("equal", [.5, .5], r[:2].mean(axis=0), equal_te, "동일비중 (분기 리밸런싱)"),
        ):
            with self.subTest(rule=rule):
                self.basket.update(weighting=rule, weights=weights, tracking_error=te)
                key = workflow_research.save_basket(desk, "writer", self.basket, rule)["idea_id"]
                result = timing_view.view(desk, dict(idea_id=key, version="1"))
                timing = result["overview"]["timing"]
                saved = timing["basket"]["theme_basket"]
                self.assertEqual(saved, self.basket)
                self.assertEqual(timing["basket"]["rebalance"], "quarterly")
                replay = timing_theme.replay(self.panel, saved, days[-1], home=self.home)
                np.testing.assert_allclose(replay["levels"], self.quarterly(days, r[:2], weights))
                self.assertAlmostEqual((expected-target)[sample].std(ddof=1)*np.sqrt(252), te)
                report = timing["reports"][2][1]
                self.assertEqual(report["observations"], len(days)-1)
                self.assertTrue(all(q["probs"] for q in report["points"]))
                for text in (stage, f"연환산 추적오차 {te:.2%}", f"(ABC) {weights[0]:.2%}",
                             "대표 종목 비중 100.00%", "최적화 요청 60%"):
                    self.assertIn(text, result["html"])

    def test_restarts_every_member_after_last_ineligible_close(self):
        self.edit("UPDATE prices SET action_bounded=0 WHERE listing_id=2 AND trade_date='2024-01-04';")
        self.select()
        result = self.replay()
        self.assertEqual(result["dates"], _DAYS[3:])
        self.assertEqual(result["levels"], [100, 175, 185])
        self.edit("DELETE FROM prices WHERE listing_id=1 AND trade_date='2024-01-08';")
        self.select()
        self.assertFalse(self.replay()["levels"])

    def test_endpoint_and_selection_must_have_matching_valid_quotes(self):
        self.edit("UPDATE prices SET volume=0 WHERE listing_id=2 AND trade_date='2024-01-09';")
        self.select()
        self.assertFalse(self.replay()["levels"])
        self.assertTrue(self.replay(_DAYS[-2])["levels"])
        self.edit("UPDATE prices SET lookup_ok=0 WHERE listing_id=1 AND trade_date='2024-01-05';")
        self.panel = timing_data.load_panel(self.home)
        self.basket["snapshot"] = self.panel["snapshot"]
        self.assertFalse(self.replay(_DAYS[-2])["levels"])

    def test_clip_to_requested_day_and_reject_before_selection(self):
        with patch.object(timing_stocks, "resolve", wraps=timing_stocks.resolve) as resolver:
            self.assertFalse(self.replay(_DAYS[2])["dates"])
            resolver.assert_not_called()
            result = self.replay(_DAYS[-2])
            self.assertEqual([c.args[0][-1] for c in resolver.call_args_list], [_DAYS[3], _DAYS[-2]])
            self.assertEqual(result["dates"], _DAYS[:-1])
            self.assertEqual(result["levels"][-1], 175)

    def test_no_substituted_identity_version_or_duplicate_member(self):
        first = self.basket["members"][0]
        for field, value in (("mic", "XNYS"), ("listing_id", 2), ("isin", "USFAKE000020")):
            with patch.dict(first, {field: value}):
                self.assertFalse(self.replay()["levels"])
        with patch.dict(self.basket, {"members": [first, first]}):
            self.assertFalse(self.replay()["levels"])
        with patch.dict(self.basket, {"snapshot": "0"*64}):
            self.assertFalse(self.replay()["levels"])
        self.edit("UPDATE prices SET volume=800;")
        self.assertFalse(self.replay()["levels"])

    def test_unsealed_release_or_omitted_calendar_day_is_withheld(self):
        with patch.dict(self.panel, {"dates": _DAYS[1:2]+_DAYS[3:]}):
            self.assertFalse(self.replay()["levels"])
        self.path.with_name(self.path.name+"-journal").touch()
        self.assertFalse(self.replay()["levels"])
