"""Point-in-time stock PC1 similarity, edit previews and withheld comparisons."""

import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tuna_farm import timing_data

try:
    import numpy as np
except ImportError:
    np = None
else:
    from tuna_farm import theme_neighbors as model


@unittest.skipIf(np is None, "NumPy is required for stock comparisons")
class ThemeNeighborsTests(unittest.TestCase):
    seeds = ["A1", "A2", "A3"]
    periods = {21: "1개월", 40: "2개월", 63: "3개월", 120: "6개월 (기존)",
               126: "6개월", 252: "12개월", 504: "24개월"}

    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.home / "US_stocks_ETFs_CUSIP_ISIN_MIC_CA_test.sqlite"
        self.days = np.busday_offset("2022-01-03", np.arange(510)).astype(str).tolist()
        rng = np.random.default_rng(252)
        self.spy = rng.normal(0, .019, 509)
        theme = rng.normal(0, .009, 509)
        x = self.spy[:, None] + rng.normal(0, .005, (509, 36))
        x[:, :5] += theme[:, None]
        x[:, 5:10] -= theme[:, None]
        x[:, 1] *= 3  # Equal-weight target must retain differences in stock volatility.
        self.returns = x
        columns = [("SPY", self.spy), *[(f"A{i+1}", x[:, i]) for i in range(36)],
                   ("GAP", self.spy), ("FLAT", np.zeros(509))]
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE periods(listing_id PRIMARY KEY,symbol,mic,country,currency,asset_type,isin,cusip,name);
                CREATE TABLE identifier_periods(period_id PRIMARY KEY,listing_id,symbol,mic,currency,
                                                asset_type,isin,cusip,first_session,last_session);
                CREATE TABLE prices(listing_id,period_id,trade_date,open,high,low,close,adjusted_close,
                                    adjustment_factor,lookup_ok,action_bounded,volume);
                CREATE INDEX dates ON prices(trade_date);
                CREATE INDEX quotes ON prices(listing_id,trade_date);
            """)
            for i, (ticker, series) in enumerate(columns, 1):
                etf = ticker == "SPY"
                cusip = f"FAKE{i:05}"
                info = (ticker, "ARCX" if etf else "XNAS", "USD", "ETF" if etf else "Stock", "US"+cusip+"0", cusip)
                db.execute("INSERT INTO periods VALUES(?,?,?,'US',?,?,?,?,?)", (i, *info, f"Company {ticker}"))
                db.execute("INSERT INTO identifier_periods VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (100+i, i, *info, self.days[0], self.days[-1]))
                levels = np.r_[100., 100*np.cumprod(1+series)]
                db.executemany("INSERT INTO prices VALUES(?,?,?,?,?,?,?,?,1,1,?,12345)",
                               ((i, 100+i, d, v, v, v, v, v, int(ticker != "GAP" or d != self.days[-20]))
                                for d, v in zip(self.days, levels, strict=True)))
            db.commit()
        self.panel = timing_data.load_panel(self.home)

    def run_model(self, basket=None, *, seeds=None, window=252, as_of=None, query="", seed_pct=60):
        return model.analyze(self.panel, as_of or self.days[-1], window,
                             self.seeds if seeds is None else seeds, self.seeds if basket is None else basket,
                             query, home=self.home, seed_pct=seed_pct)

    def quarterly(self, indices, weights=None, window=252):
        """Independent drift recurrence. The reset day's return uses prior holdings."""
        initial = np.full(len(indices), 1 / len(indices)) if weights is None else np.asarray(weights)
        held, daily = initial.copy(), []
        days = self.days[-window-1:]
        for i, row in enumerate(self.returns[-window:, indices], 1):
            daily.append(held @ row)
            held *= (1 + row) / (1 + daily[-1])
            if days[i][5:7] in ("01", "04", "07", "10") and days[i][:7] != days[i-1][:7]:
                held = initial.copy()
        return np.asarray(daily)

    def te(self, indices):
        target = self.quarterly([0, 1, 2])
        selected = self.quarterly(indices)
        return float(np.std(selected-target, ddof=1) * np.sqrt(252))

    def test_explorer_rechecks_target_and_error_on_explicit_save(self):
        from tuna_farm import development_workspace, explorer_workspace, workflow_workspace
        desk = workflow_workspace.WorkflowDesk(None, self.home / "pilot", self.home / "desk")
        handle = explorer_workspace.ExplorerWorkspace(desk).handle
        self.enterContext(patch.dict("os.environ", {"TUNA_FARM_DELIVERY": str(self.home)}))
        ctx = handle({"op":"theme_context"})
        params = dict(as_of=ctx["latest"], snapshot=ctx["snapshot"], window=252,
                      seeds=self.seeds, symbols=["A1","A2","A4"])
        preview = handle(dict(op="neighbors", **params))
        self.assertAlmostEqual(preview["tracking_error"], self.te([0,1,3]))
        values = dict(**params, title="가상 테마", idea_id="", version="", investor_value="", source_ref="")
        for invalid in ({"tracking_error": 0}, {"seeds": ["A1","A2"]}, {"window": 125},
                        {"seeds": ["A1","A2","GAP"]}, {"snapshot":"old"}, {"symbols":[]},
                        {"idea_id":"forged", "source_ref":"invalid"}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                handle(dict(op="save_basket", values={**values, **invalid}, confirm=True))
        self.assertFalse(desk.idea_path.exists())
        with patch.object(model.theme_weights, "_solve", side_effect=np.linalg.LinAlgError("singular")):
            with self.assertRaisesRegex(ValueError, "최적화"):
                handle(dict(op="save_basket", values={**values, "weighting":"optimized", "seed_pct":60}, confirm=True))
        self.assertFalse(desk.idea_path.exists())
        result = handle(dict(op="save_basket", values=values, confirm=True))
        basket = development_workspace._ideas(desk)[result["idea_id"]][1]["basket"]
        self.assertEqual(basket["method"], "stock_pc1_quarterly")
        self.assertEqual(basket["weighting"], "equal")
        self.assertEqual(basket["seeds"],self.seeds)
        self.assertEqual(basket["tracking_error"],preview["tracking_error"])
        self.assertEqual([m["symbol"] for m in basket["members"]],params["symbols"])
        self.assertNotIn("prices",basket)

    def test_strategy_memo_uses_only_verified_inputs_for_the_selected_version(self):
        from tuna_farm import explorer_workspace, workflow_workspace
        desk = workflow_workspace.WorkflowDesk(None, self.home / "pilot", self.home / "desk")
        handle = explorer_workspace.ExplorerWorkspace(desk).handle
        self.enterContext(patch.dict("os.environ", {"TUNA_FARM_DELIVERY": str(self.home)}))
        ctx = handle({"op":"theme_context"})
        params = dict(as_of=ctx["latest"], snapshot=ctx["snapshot"], window=252,
                      seeds=self.seeds, symbols=[*self.seeds, "A4", "A5"], seed_pct=60)
        preview = handle(dict(op="neighbors", **params))
        values = dict(**params, title="가상 테마", idea_id="", version="", investor_value="",
                      source_ref="", weighting="optimized")
        for invalid in ({"weights": [1]}, {"seed_pct": 101}, {"optimized_te": 0}, {"weighting": "other"}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                handle(dict(op="save_basket", values={**values, **invalid}, confirm=True))
        self.assertFalse(desk.idea_path.exists())
        saved = handle(dict(op="save_basket", values=values, confirm=True))
        key = saved["idea_id"]
        def strategy(version):
            return handle(dict(op="view", widget="strategy", params=dict(
                idea_id=key, version=str(version))))["overview"]["selected"]
        first = strategy(1)
        self.assertEqual(first["basket"]["weights"], preview["weights"])
        self.assertAlmostEqual(first["study"]["concentration"]["seed_weight"], .60)
        self.assertAlmostEqual(first["study"]["metrics"]["basket"]["tracking_error"], preview["optimized_te"])
        self.assertEqual([first["brief"][k] for k in ("outlook", "demand", "differentiation")], [""] * 3)
        self.assertIn("전체 동일비중 대비", first["brief"]["headline"])
        values.update(idea_id=key, version="1", weighting="equal")
        handle(dict(op="save_basket", values=values, confirm=True))
        second = strategy(2)
        self.assertEqual(second["basket"]["weights"], [.2] * 5)
        self.assertAlmostEqual(second["study"]["metrics"]["basket"]["tracking_error"], preview["tracking_error"])
        reopened = strategy(1)
        for field in ("version", "study", "brief", "basket"):
            self.assertEqual(reopened[field], first[field])
        self.assertEqual(len(reopened["versions"]), 2)
        with patch("tuna_farm.theme_backtest.analyze", side_effect=ValueError("시세 누락")):
            withheld = strategy(1)
        self.assertEqual(withheld["study_error"], "시세 누락")
        self.assertNotIn("brief", withheld)
        self.assertNotIn("study", withheld)

    def test_direct_svd_signed_partial_correlation_and_spy_orientation(self):
        for window in self.periods:
            out = self.run_model(window=window, query="a6")
            x = self.returns[-window:]
            z = (x-x.mean(0)) / x.std(0, ddof=1)
            axis = np.linalg.svd(z, full_matrices=False)[0][:, 0]
            design = np.column_stack([np.ones(window), axis])
            target = self.quarterly([0, 1, 2], window=window)
            self.assertFalse(np.allclose(target, x[:, :3].mean(1)))
            y = np.column_stack([target, x])
            e = y - design @ np.linalg.lstsq(design, y, rcond=None)[0]
            corr = np.corrcoef(e.T)[0, 1:]
            top = [i for i in np.argsort(-corr) if i >= 3 and corr[i] > 0]
            self.assertEqual(out["eligible"], 36)
            self.assertEqual(out["universe"], 38)
            self.assertEqual(out["start"], self.days[-window-1])
            self.assertAlmostEqual(out["market_corr"], abs(np.corrcoef(axis, self.spy[-window:])[0, 1]))
            self.assertEqual([r["symbol"] for r in out["rows"]], [f"A{k+1}" for k in top])
            np.testing.assert_allclose([r["corr"] for r in out["rows"]], corr[top], atol=1e-12)
            self.assertLess(out["matches"][0]["corr"], 0.)
            self.assertEqual(out["tracking_error"], 0.)
            self.assertEqual([r["symbol"] for r in out["seeds"]], self.seeds)
            json.dumps(out, allow_nan=False)

    def test_windows_require_every_close_of_the_requested_history(self):
        cases = ((21, "A3", 40), (40, "A4", 63), (63, "A5", 120),
                 (120, "A6", 126), (126, "A7", 252), (252, "A8", 504))
        with closing(sqlite3.connect(self.path)) as db:
            db.executemany("UPDATE identifier_periods SET first_session=? WHERE symbol=?",
                           [(self.days[-window-1], symbol) for window, symbol, _ in cases])
            db.commit()
        self.panel = timing_data.load_panel(self.home)
        for window, symbol, longer in cases:
            seeds = ["A1", "A2", symbol]
            with self.subTest(window=window):
                result = self.run_model(seeds, seeds=seeds, window=window)
                self.assertEqual(result["start"], self.days[-window-1])
                with self.assertRaisesRegex(ValueError, symbol):
                    self.run_model(seeds, seeds=seeds, window=window, as_of=self.days[-2])
                with self.assertRaisesRegex(ValueError, symbol):
                    self.run_model(seeds, seeds=seeds, window=longer)
                with self.assertRaisesRegex(ValueError, "GAP"):
                    self.run_model(["GAP"], seeds=seeds, window=window)

    def test_window_round_trip_keeps_dates_and_withholds_longer_metrics(self):
        from tuna_farm import explorer_workspace, timing_basket, workflow_workspace
        desk = workflow_workspace.WorkflowDesk(None, self.home / "pilot", self.home / "desk")
        handle = explorer_workspace.ExplorerWorkspace(desk).handle
        self.enterContext(patch.dict("os.environ", {"TUNA_FARM_DELIVERY": str(self.home)}))
        ctx = handle({"op": "theme_context"})
        for window, label in self.periods.items():
            with self.subTest(window=window):
                params = dict(as_of=ctx["latest"], snapshot=ctx["snapshot"], window=window,
                              seeds=self.seeds, symbols=["A1", "A2", "A4"])
                preview = handle(dict(op="neighbors", **params))
                values = dict(**params, title=f"가상 테마 {window}", idea_id="", version="",
                              investor_value="", source_ref="", weighting="optimized", seed_pct=60)
                saved = handle(dict(op="save_basket", values=values, confirm=True))
                ref = dict(idea_id=saved["idea_id"], version=str(saved["version"]))
                reopened = handle(dict(op="theme_context", **ref))["selected"]
                self.assertEqual(reopened["window"], window)
                handoff = timing_basket.read_basket(desk, ref["idea_id"], ref["version"], "")["theme_basket"]
                self.assertEqual(handoff["window"], window)
                self.assertEqual(handoff["start"], self.days[-window-1])
                selected = handle(dict(op="view", widget="strategy", params=ref))["overview"]["selected"]
                self.assertEqual(selected["basket"]["period"], label)
                study = selected["study"]
                self.assertEqual(study["growth"]["dates"], self.days[-window-1:])
                self.assertAlmostEqual(study["metrics"]["basket"]["tracking_error"], preview["optimized_te"])
                if window in (21, 40):  # No quarter boundary in these samples.
                    self.assertEqual(study["turnover_days"], 0)
                    self.assertIsNone(study["metrics"]["basket"]["turnover"])
                for row in (preview["members"][0], study["contributions"][0]):
                    self.assertAlmostEqual(row["change"], np.prod(1 + self.returns[-window:, 0]) - 1)
                    self.assertAlmostEqual(row["volatility"], self.returns[-window:, 0].std(ddof=1) * np.sqrt(252))
                    for months, width in ((1, 21), (3, 63), (6, 126), (12, 252)):
                        self.assertEqual(row[f"change_{months}m"] is None, window < width)
                        self.assertEqual(row[f"vol_{months}m"] is None, window < width)

    def test_recent_returns_and_volatility_for_every_visible_row_at_selected_close(self):
        result = self.run_model(["A1", "A4"], as_of=self.days[-5], query="A6", window=504)
        for group in ("rows", "matches", "members", "seeds"):
            self.assertTrue(result[group])
            for row in result[group]:
                i = int(row["symbol"][1:]) - 1
                for months, days in ((1, 21), (3, 63), (6, 126), (12, 252)):
                    values = self.returns[-4-days:-4, i]
                    self.assertAlmostEqual(row[f"change_{months}m"], np.prod(1+values)-1)
                    self.assertAlmostEqual(row[f"vol_{months}m"], values.std(ddof=1)*np.sqrt(252))

    def test_seed_budget_only_applies_to_retained_names_and_keeps_full_target(self):
        basket = ["A4", "A1", "A7", "A2", "A5"]
        for pct in (0, 33, 60, 100):
            result = self.run_model(basket, seed_pct=pct)
            self.assertEqual(result["seed_pct"], pct)
            self.assertEqual(result["effective_pct"], pct)
            w = np.asarray(result["weights"])
            self.assertAlmostEqual(w[[1, 3]].sum(), pct/100)
            self.assertAlmostEqual(w.sum(), 1.)
            self.assertTrue((w >= 0).all())
            y = self.quarterly([0, 1, 2])
            replay = self.quarterly([3, 0, 6, 1, 4], w)
            self.assertAlmostEqual(result["optimized_te"], (replay-y).std(ddof=1)*np.sqrt(252))
            equal = np.where(np.array([False, True, False, True, False]), pct/200, (100-pct)/300)
            group = self.quarterly([3, 0, 6, 1, 4], equal)
            self.assertAlmostEqual(result["group_equal_te"], (group-y).std(ddof=1)*np.sqrt(252))
            self.assertLessEqual(result["optimized_te"], result["group_equal_te"] + 1e-12)
            self.assertAlmostEqual(result["tracking_error"], self.te([3, 0, 6, 1, 4]))
            # Changing display order must preserve each named allocation.
            reverse = self.run_model(basket[::-1], seed_pct=pct)
            np.testing.assert_allclose(reverse["weights"], w[::-1], atol=1e-10)

    def test_empty_single_group_and_invalid_seed_budgets(self):
        result = self.run_model([])
        self.assertEqual(result["weights"], [])
        self.assertIsNone(result["effective_pct"])
        self.assertIsNone(result["optimized_te"])
        self.assertIsNone(result["group_equal_te"])
        for basket, effective in ((["A2", "A1"], 100), (["A6", "A4"], 0)):
            result = self.run_model(basket, seed_pct=45)
            self.assertEqual((result["seed_pct"], result["effective_pct"]), (45, effective))
            self.assertAlmostEqual(sum(result["weights"]), 1.)
            self.assertLessEqual(result["optimized_te"], result["tracking_error"] + 1e-12)
        perfect = self.run_model(["A3", "A1", "A4", "A2"], seed_pct=100)
        self.assertEqual(perfect["optimized_te"], 0.)
        self.assertEqual(perfect["weights"], [1/3, 1/3, 0., 1/3])
        for bad in (-1, 101, True, None, 60., "60"):
            with self.subTest(pct=bad), self.assertRaises(ValueError):
                self.run_model(seed_pct=bad)

    def test_te_after_adding_removing_and_reordering_including_seeds(self):
        selected = ["A6", "A2", "A4"]
        out = self.run_model(selected, query="Company A6")
        self.assertEqual([r["symbol"] for r in out["members"]], selected)
        self.assertAlmostEqual(out["tracking_error"], self.te([5, 1, 3]))
        self.assertAlmostEqual(out["seeds"][0]["after_te"], self.te([5, 1, 3, 0]))
        self.assertAlmostEqual(out["seeds"][1]["after_te"], self.te([5, 3]))
        self.assertAlmostEqual(out["matches"][0]["after_te"], self.te([1, 3]))
        self.assertAlmostEqual(out["members"][2]["after_te"], self.te([5, 1]))
        self.assertAlmostEqual(out["tracking_error"], self.run_model(selected[::-1])["tracking_error"])
        self.assertFalse(self.run_model(query="A1")["matches"])
        self.assertEqual(self.run_model(self.seeds[1:])["seeds"][0]["after_te"], 0.)
        self.assertEqual(self.run_model(self.seeds+["A4"])["members"][-1]["after_te"], 0.)

    def test_empty_singleton_and_full_basket_previews(self):
        empty = self.run_model([])
        self.assertIsNone(empty["tracking_error"])
        self.assertAlmostEqual(empty["seeds"][0]["after_te"], self.te([0]))
        self.assertIsNone(self.run_model(["A4"])["members"][0]["after_te"])
        full = self.run_model([f"A{i}" for i in range(1, 31)], query="A31")
        self.assertIsNone(full["matches"][0]["after_te"])
        self.assertIsNotNone(full["members"][0]["after_te"])

    def test_edits_reuse_the_basis_without_reusing_user_data(self):
        with patch.object(model, "_basis", wraps=model._basis) as fit:
            a = self.run_model()
            a["members"][0]["symbol"] = "wrong"
            a["rows"][0]["corr"] = -10
            b = self.run_model(["A1"], seeds=["A6", "A7", "A8"])
            self.assertEqual(b["members"][0]["symbol"], "A1")
            self.assertGreater(b["rows"][0]["corr"], 0)
            self.assertEqual(fit.call_count, 1)
            self.run_model(window=504)
            self.assertEqual(fit.call_count, 2)

    def test_future_quote_does_not_change_the_result_and_stale_release_is_rejected(self):
        end = self.days[-2]
        before = self.run_model(as_of=end)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE prices SET action_bounded=0 WHERE listing_id=2 AND trade_date=?", (self.days[-1],))
            db.commit()
        with self.assertRaises(ValueError):
            self.run_model(as_of=end)
        self.panel = timing_data.load_panel(self.home)
        self.assertEqual(before, self.run_model(as_of=end))
        with self.assertRaisesRegex(ValueError, "A1"):
            self.run_model()

    def test_invalid_sizes_duplicate_and_missing_prices(self):
        for seeds in ([], ["A1", "A2"], ["A1", "A2", "a1"], ["A1", "A2", None],
                      ["A1", "A2", "A3", "A4", "A5", "A6"], ["A2", "A3", "GAP"]):
            with self.subTest(seeds=seeds), self.assertRaises(ValueError):
                self.run_model(seeds=seeds)
        self.assertEqual(len(self.run_model(seeds=["A1", "A2", "A3", "A4", "A5"])["seeds"]), 5)
        for basket in (["A2", "FLAT"], ["A2", "GAP"], ["SPY"], ["A1", "a1"], [f"A{i}" for i in range(1, 32)]):
            with self.subTest(basket=basket), self.assertRaises(ValueError):
                self.run_model(basket)
        for args in (dict(as_of=self.days[251]), dict(as_of="2023-12-31"), dict(window=20),
                     dict(window=22), dict(window=39), dict(window=62), dict(window=64),
                     dict(window=121), dict(window=127), dict(window=40.0), dict(window="120")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.run_model(**args)
        self.panel["prices"]["SPY"][-20] = None
        with self.assertRaisesRegex(ValueError, "SPY"):
            self.run_model()

    def test_ambiguous_first_component_and_flat_market_are_withheld(self):
        x = np.array([[1., -1., 0., 0.], [0., 0., 1., -1.]])
        with self.assertRaisesRegex(ValueError, "분리"):
            model._basis(x, x[0])
        with self.assertRaisesRegex(ValueError, "SPY"):
            model._basis(self.returns[-252:].T, np.zeros(252))
