"""Independent share-accounting checks for a saved theme's in-sample replay."""

import hashlib
import json
import math
import sqlite3
import statistics
import unittest
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from tuna_farm import development_workspace, timing_data, workflow_research

try:
    import numpy as np
except ImportError:
    np = None
else:
    from tuna_farm import strategy_brief, theme_backtest, theme_rebalance, timing_stocks, timing_theme


@unittest.skipIf(np is None, "NumPy is required for the theme backtest")
class ThemeBacktestTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.home / "US_stocks_ETFs_CUSIP_ISIN_MIC_CA_backtest.sqlite"
        self.days = np.busday_offset("2021-01-04", np.arange(518)).astype(str).tolist()
        self.end = len(self.days) - 5
        self.names = ["AAA", "BBB", "CCC", "DDD", "EEE", "SPY"]
        rng = np.random.default_rng(109)
        r = rng.normal(.0004, .019, (len(self.names), len(self.days)-1))
        r[3, 100:180] -= .01
        r[:, self.end:] = .25  # Must be excluded, including from the annualized metrics.
        self.prices = 100 * np.column_stack([np.ones(len(self.names)), (1+r).cumprod(axis=1)])
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE periods(listing_id PRIMARY KEY,symbol,mic,country,currency,asset_type,isin,cusip,name);
                CREATE TABLE identifier_periods(period_id PRIMARY KEY,listing_id,symbol,mic,currency,
                                                asset_type,isin,cusip,first_session,last_session);
                CREATE TABLE prices(listing_id,period_id,trade_date,open,high,low,close,adjusted_close,
                                    adjustment_factor,lookup_ok,action_bounded,volume);
                CREATE INDEX dates ON prices(trade_date);
            """)
            for i, symbol in enumerate(self.names):
                spy = symbol == "SPY"
                cusip = f"FAKE{i:05}"
                info = (symbol, "ARCX" if spy else "XNAS", "USD", "ETF" if spy else "Stock", "US"+cusip+"0", cusip)
                db.execute("INSERT INTO periods VALUES(?,?,?,'US',?,?,?,?,?)", (i+1, *info, f"Stock {symbol}"))
                db.execute("INSERT INTO identifier_periods VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (100+i, i+1, *info, self.days[0], self.days[-1]))
                db.executemany("INSERT INTO prices VALUES(?,?,?,?,?,?,?,?,1,1,1,500)",
                               ((i+1, 100+i, d, v, v, v, v, v)
                                for d, v in zip(self.days, self.prices[i], strict=True)))
            db.commit()

    def basket(self, window=252):
        start = self.end-window
        chosen = [0, 1, 3, 4]  # CCC stays in the target. EEE stays in the equal-weight comparator.
        w = [.5, .1, .4, 0.]
        panel = timing_data.load_panel(self.home)
        rows = timing_stocks.resolve(self.days[:self.end+1], [self.names[i] for i in chosen],
                                     home=self.home, snapshot=panel["snapshot"])
        members = [{k: row[k] for k in ("listing_id", "name", "symbol", "mic", "isin")} for row in rows]
        r = self.prices[:, start+1:self.end+1] / self.prices[:, start:self.end] - 1
        target = r[:3].mean(0)
        optimized = float(np.std(w @ r[chosen] - target, ddof=1)*math.sqrt(252))
        equal = float(np.std(r[chosen].mean(0) - target, ddof=1)*math.sqrt(252))
        return dict(window=window, start=self.days[start], as_of=self.days[self.end], snapshot=panel["snapshot"],
                    method="stock_pc1_weighted", seeds=self.names[:3], members=members, weighting="optimized",
                    eligible=5, market_corr=.85, tracking_error=optimized, optimized_te=optimized,
                    equal_te=equal, weights=w, seed_pct=60)

    def replay(self, basket):
        return theme_backtest.analyze(basket, home=self.home)

    def quarter_close(self, d):
        today, prior = self.days[d], self.days[d-1]
        return today[5:7] in ("01", "04", "07", "10") and prior[:7] != today[:7]

    def test_shares_turnover_and_attribution_reconcile_across_full_frozen_interval(self):
        for window in (252, 504):
            basket = self.basket(window)
            report = self.replay(basket)
            start = self.end-window
            self.assertEqual(report["growth"]["dates"], self.days[start:self.end+1])
            self.assertEqual(report["rebalance"], "quarterly")
            self.assertEqual(report["selection_rebalance"], "daily")
            self.assertEqual(report["currency"], "USD")
            self.assertTrue(report["in_sample"])
            contributions = np.zeros(4)
            weights = np.array(basket["weights"])
            stock = self.prices[[0, 1, 3, 4]]
            shares = weights/stock[:, start]
            levels, daily, turnover, dates = [1.], [], [], []
            target_shares = 1 / (3*self.prices[:3, start])
            target_levels = [1.]
            for d in range(start+1, self.end+1):
                values = shares * stock[:, d]
                contributions += shares*(stock[:, d] - stock[:, d-1])
                wealth = math.fsum(values)
                daily.append(wealth / levels[-1] - 1)
                levels.append(wealth)
                seed_wealth = math.fsum(target_shares*self.prices[:3, d])
                target_levels.append(seed_wealth)
                if d < self.end and self.quarter_close(d):
                    dates.append(self.days[d])
                    targets = weights*wealth
                    turnover.append(math.fsum(np.maximum(targets-values, 0.))/wealth)
                    shares = targets/stock[:, d]
                    target_shares = seed_wealth / (3*self.prices[:3, d])
            metrics = report["metrics"]["basket"]
            np.testing.assert_allclose(report["growth"]["basket"], np.array(levels)*100)
            np.testing.assert_allclose(report["growth"]["seeds"], np.array(target_levels)*100)
            np.testing.assert_allclose(report["growth"]["spy"],
                                       100*self.prices[-1, start:self.end+1]/self.prices[-1, start])
            self.assertEqual(report["rebalance_dates"], dates)
            self.assertEqual(report["turnover_days"], len(dates))
            np.testing.assert_allclose(metrics["turnovers"], turnover)
            self.assertAlmostEqual(metrics["total_return"], levels[-1]-1)
            self.assertAlmostEqual(metrics["volatility"], statistics.stdev(daily)*math.sqrt(252))
            self.assertAlmostEqual(metrics["max_drawdown"],
                                   max(1-v/max(levels[:i+1]) for i, v in enumerate(levels)))
            self.assertAlmostEqual(metrics["turnover_total"], math.fsum(turnover))
            self.assertAlmostEqual(metrics["turnover"], statistics.mean(turnover))
            target = np.diff(target_levels)/target_levels[:-1]
            self.assertAlmostEqual(metrics["tracking_error"], statistics.stdev(daily-target)*math.sqrt(252))
            self.assertNotAlmostEqual(metrics["tracking_error"], basket["optimized_te"])
            self.assertNotAlmostEqual(report["metrics"]["equal"]["tracking_error"], basket["equal_te"])
            self.assertEqual(report["metrics"]["seeds"]["tracking_error"], 0.)
            self.assertEqual(report["metrics"]["spy"]["turnover"], 0.)
            np.testing.assert_allclose([m["contribution"] for m in report["contributions"]], contributions)
            self.assertAlmostEqual(math.fsum(contributions), metrics["total_return"])
            self.assertAlmostEqual(report["residual"], 0.)
            for row, prices in zip(report["contributions"], stock, strict=True):
                for months, sessions in ((1, 21), (3, 63), (6, 126), (12, 252), (None, window)):
                    px = prices[self.end-sessions:self.end+1]
                    change = f"change_{months}m" if months else "change"
                    vol = f"vol_{months}m" if months else "volatility"
                    self.assertAlmostEqual(row[change], px[-1]/px[0] - 1)
                    self.assertAlmostEqual(row[vol], statistics.stdev(np.diff(px)/px[:-1])*math.sqrt(252))
            c = report["concentration"]
            self.assertEqual((c["count"], c["active"]), (4, 3))
            for k, expected in dict(top1=.5, top3=1., seed_weight=.6, hhi=.42).items():
                self.assertAlmostEqual(c[k], expected)
            self.assertEqual(report["seed_names"]["CCC"], "Stock CCC")
            self.assertIn("최적 비중", strategy_brief.build(report)["points"][0]["text"])
            json.dumps(report, allow_nan=False)

    def test_quarterly_selection_tracking_error_is_verified_on_its_own_rule(self):
        saved = self.basket()
        report = self.replay(saved)
        quarterly = dict(saved, method="stock_pc1_quarterly")
        with self.assertRaisesRegex(ValueError, "추적오차"):
            self.replay(quarterly)  # Daily diagnostics cannot masquerade as quarterly ones.
        te = report["metrics"]["basket"]["tracking_error"]
        quarterly.update(tracking_error=te, optimized_te=te, equal_te=report["metrics"]["equal"]["tracking_error"])
        replay = self.replay(quarterly)
        self.assertEqual(replay["selection_rebalance"], "quarterly")
        self.assertEqual(replay["metrics"], report["metrics"])
        dates = replay["growth"]["dates"]
        columns = [dict(zip(self.days, prices, strict=True)) for prices in self.prices[[0, 1, 3, 4]]]
        np.testing.assert_allclose(timing_theme._levels(dates, columns, saved["weights"]),
                                   replay["growth"]["basket"])
        with self.assertRaisesRegex(ValueError, "추적오차"):
            self.replay(dict(quarterly, equal_te=saved["equal_te"]))

    def test_first_trading_close_changes_next_return_only_no_terminal_turnover(self):
        days = ["2024-12-30", "2024-12-31", "2025-01-02", "2025-01-03"]
        returns = np.array([[1., 1., 1.], [0., 0., 0.]])
        weights = [.5, .5]
        full = theme_rebalance.series(days, returns, weights)
        np.testing.assert_allclose(full.levels, [1., 1.5, 2.5, 3.75])
        self.assertEqual(full.dates, ("2025-01-02",))
        np.testing.assert_allclose(full.turnover, [.3])
        np.testing.assert_allclose(full.contributions, [2.75, 0.])
        before, after = theme_rebalance.relative_prices(days, returns)
        np.testing.assert_allclose(before[0], [1, 2, 1])
        np.testing.assert_allclose(after[0], [2, 4, 2])
        cut = theme_rebalance.series(days[:-1], returns[:, :-1], weights)
        np.testing.assert_allclose(cut.levels, full.levels[:-1])
        self.assertFalse(cut.dates)
        self.assertIsNone(theme_backtest._metrics(cut, cut.daily)["turnover"])
        self.assertIsNone(theme_rebalance.periods(returns)[0]["vol_1m"])
        for invalid in (days[:-1], days[::-1], [days[0], *days[0:3]]):
            with self.assertRaises(ValueError):
                theme_rebalance.series(invalid, returns, weights)

    def test_saved_version_and_old_equal_weight_rule_remain_read_only(self):
        desk = SimpleNamespace(team_home=self.home, idea_path=self.home / "ideas.sqlite", personal=False)
        saved = self.basket()
        key = workflow_research.save_basket(desk, "writer", saved, "테스트", "가정")["idea_id"]
        row = development_workspace._select(development_workspace._ideas(desk)[key], "1")
        copy = deepcopy(row["basket"])
        weighted = self.replay(row["basket"])
        self.assertEqual(row["basket"], copy)
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).hexdigest(), saved["snapshot"])
        saved.update(weighting="equal", weights=[.25]*4, tracking_error=saved["equal_te"])
        equal = self.replay(saved)
        self.assertEqual(weighted["growth"]["equal"], equal["growth"]["basket"])
        for field in ("weights", "weighting", "optimized_te", "equal_te", "seed_pct"):
            del saved[field]
        saved["method"] = "stock_pc1"
        self.assertEqual(self.replay(saved), equal)

    def test_mismatched_versions_identifiers_missing_closes_and_modified_te_are_rejected(self):
        saved = self.basket()
        changed = [dict(m) for m in saved["members"]]
        changed[0]["isin"] = "USFAKE999990"
        for invalid in (dict(snapshot="old"), dict(start=self.days[0]), dict(members=changed),
                        dict(weights=[.4, .1, .4, 0.]), dict(tracking_error=.123, optimized_te=.123),
                        dict(method="unknown"), dict(seeds=["AAA", "BBB", "ZZZ"])):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.replay({**saved, **invalid})
        for listing in (6, 3, 5):
            with closing(sqlite3.connect(self.path)) as db:
                db.execute("UPDATE prices SET action_bounded=1")
                db.execute("UPDATE prices SET action_bounded=0 WHERE listing_id=? AND trade_date=?",
                           (listing, self.days[-60]))
                db.commit()
            with self.subTest(listing=listing), self.assertRaises(ValueError):
                self.replay(self.basket())
