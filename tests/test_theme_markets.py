"""Offline verification of market routing, local FX dates and pinned SVD replay."""
import hashlib
import json
import unittest
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tuna_farm import theme_asia, theme_markets

try:
    import numpy as np
except ImportError:
    np = None
else:
    from tuna_farm import (development_workspace, explorer_workspace, theme_backtest,
                           theme_korea, timing_data, timing_theme, workflow_workspace)


def bundle():
    dates = ["2025-03-06", "2025-03-07", "2025-03-10", "2025-03-11"]
    times = [int(datetime.fromisoformat(d).replace(tzinfo=UTC).timestamp()) for d in dates]
    feeds = {}
    for i, (symbol, (exchange, currency, tz, name)) in enumerate(theme_asia._FEEDS.items()):
        meta = dict(symbol=symbol, currency=currency, exchangeName=exchange, exchangeTimezoneName=tz,
                    longName=name, instrumentType="CURRENCY" if exchange == "CCY" else "EQUITY",
                    dataGranularity="1d")
        quote = dict(close=[10 * (i+1) + j for j in range(4)], volume=[10]*4, low=[1]*4, high=[100]*4)
        row = dict(meta=meta, timestamp=times, indicators=dict(quote=[quote]))
        feeds[symbol] = dict(url=theme_asia._url(symbol, dates[-1]), data=dict(chart=dict(result=[row])))
    return dict(through=dates[-1], feeds=feeds)


class AsiaSeriesTests(unittest.TestCase):
    def test_prior_weekday_monday_and_no_fill(self):
        data = bundle()
        self.assertEqual(theme_asia._convert(data), {
            "2025-03-07": (11*30, 21*40), "2025-03-10": (12*31, 22*41), "2025-03-11": (13*32, 23*42)})
        feeds = data["feeds"]
        feeds["0981.HK"]["data"]["chart"]["result"][0]["indicators"]["quote"][0]["volume"][3] = 0
        feeds["TWDKRW=X"]["data"]["chart"]["result"][0]["indicators"]["quote"][0]["close"][1] = None
        self.assertEqual(theme_asia._convert(data), {"2025-03-07": (11*30, 21*40)})

    def test_wrong_currency_or_unverified_split(self):
        data = bundle()
        result = data["feeds"]["2330.TW"]["data"]["chart"]["result"][0]
        result["meta"]["currency"] = "USD"
        with self.assertRaises(ValueError):
            theme_asia._convert(data)
        result["meta"]["currency"] = "TWD"
        result["events"] = {"splits": {"event": {}}}
        with self.assertRaises(ValueError):
            theme_asia._convert(data)

    def test_pinned_copy_survives_pointer_change_but_rejects_tampering(self):
        with TemporaryDirectory() as tmp, patch.object(theme_asia, "_root", return_value=Path(tmp)):
            raw = json.dumps(bundle()).encode()
            version = hashlib.sha256(raw).hexdigest()
            path = Path(tmp, version + ".json")
            path.write_bytes(raw)
            current = Path(tmp, "current")
            current.write_text(version, encoding="ascii")
            saved = theme_asia.read()
            current.write_text("0"*64, encoding="ascii")
            self.assertEqual(theme_asia.read(version), saved)
            with self.assertRaises(ValueError):
                theme_asia.read()
            path.write_bytes(raw + b" ")
            with self.assertRaises(ValueError):
                theme_asia.read(version)


@unittest.skipIf(np is None, "NumPy is required for stock SVD")
class RegionalSVDTests(unittest.TestCase):
    windows = (21, 40, 63, 120, 126, 252, 504)

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.desk = workflow_workspace.WorkflowDesk(None, root / "pilot", root / "team")
        self.handle = explorer_workspace.ExplorerWorkspace(self.desk).handle
        self.days = tuple(map(str, np.busday_offset("2023-01-02", np.arange(510))))
        self.symbols = ["005930", "000660", "042700", "298380", "347850", "195940"]
        self.foundry = ["2330.TW", "005930", "0981.HK"]
        stocks = [dict(symbol=s, isin=f"KR7{s}000", mic="XKRX", listing_id=i, name=s, original=s)
                  for i, s in enumerate(self.symbols)]
        rng = np.random.default_rng(123)
        market = rng.normal(0, .01, len(self.days))
        prices = 100 * (1 + market + rng.normal(0, .01, (8, len(market)))).cumprod(axis=1)
        benchmark = 100 * (1 + market).cumprod()
        pairs = {d: tuple(prices[-2:, i]) for i, d in enumerate(self.days[:-1]) if i != 100}

        def quotes(path, stamp, days):
            indices = [self.days.index(day) for day in days]
            return len(stocks), stocks, prices[:-2, indices], benchmark[indices]

        self.enterContext(patch.object(theme_korea, "source", return_value=(root, 10, "1"*64)))
        self.enterContext(patch.object(timing_data, "_stamp", return_value=10))
        self.enterContext(patch.object(theme_korea, "calendar", return_value=self.days))
        self.enterContext(patch.object(theme_korea, "quotes", side_effect=quotes))
        self.read = self.enterContext(patch.object(theme_asia, "read", return_value=("2"*64, pairs)))

    def params(self, seeds, window):
        context = self.handle(dict(op="theme_context", seeds=seeds))
        self.assertEqual(context["currency"], "KRW")
        self.assertIn("069500", context["benchmark"])
        return dict(seeds=seeds, symbols=seeds, as_of=context["latest"], snapshot=context["snapshot"],
                    window=window, seed_pct=60)

    def test_common_calendars_and_original_symbols(self):
        for seeds in (self.symbols[:3], self.symbols[3:], self.foundry):
            for window in self.windows:
                p = self.params(seeds, window)
                result = self.handle(dict(op="neighbors", **p))
                cross = seeds == self.foundry
                self.assertEqual(p["as_of"], self.days[-2 if cross else -1])
                self.assertEqual(result["market"], "asia" if cross else "kr")
                self.assertEqual(result["eligible"], 8 if cross else 6)
                self.assertEqual([s["symbol"] for s in result["seeds"]], seeds)
                self.assertEqual(result["tracking_error"], 0)
        self.assertEqual(theme_markets.for_seeds(["0001A0"]), "kr")
        self.assertEqual(theme_markets.for_seeds(["AAPL", "NVDA", "MSFT"]), "us")

    def test_windows_count_common_closes_and_preserve_krw_replay(self):
        # Day 100 is missing from the foreign feed. Use the shared calendar.
        common = [d for d in self.days[:-1] if d != self.days[100]]
        for window in self.windows:
            with self.subTest(window=window):
                p = self.params(self.foundry, window)
                p["as_of"] = common[window]
                p["symbols"] = self.symbols[:3]
                with self.assertRaisesRegex(ValueError, f"공통 종가 {window + 1}개"):
                    self.handle(dict(p, op="neighbors", as_of=common[window-1]))
                preview = self.handle(dict(op="neighbors", **p))
                self.assertEqual(preview["start"], common[0])
                values = dict(p, title=f"가상 연구 {window}", idea_id="", version="", investor_value="",
                              source_ref="", weighting="equal")
                result = self.handle(dict(op="save_basket", values=values, confirm=True))
                basket = development_workspace._ideas(self.desk)[result["idea_id"]][1]["basket"]
                replay = theme_backtest.analyze(basket)
                self.assertEqual(replay["currency"], "KRW")
                self.assertEqual(replay["growth"]["dates"], common[:window+1])
                self.assertAlmostEqual(replay["metrics"]["basket"]["tracking_error"], preview["tracking_error"])

    def test_reject_mixed_markets_missing_close_short_window_or_stale_version(self):
        with self.assertRaises(ValueError):
            self.params(["AAPL", "005930", "0981.HK"], 252)
        p = self.params(self.foundry, 504)
        for change in (dict(as_of=self.days[-1]), dict(as_of=self.days[504]), dict(snapshot="old"),
                       dict(symbols=["000001"])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.handle(dict(p, op="neighbors", **change))

    def test_replay_uses_original_seeds_even_when_removed_from_holdings(self):
        p = self.params(self.foundry, 504)
        p["symbols"] = self.symbols[:3]
        preview = self.handle(dict(op="neighbors", **p))
        values = dict(p, title="가상 연구", idea_id="", version="", investor_value="",
                      source_ref="", weighting="optimized")
        saved = self.handle(dict(op="save_basket", values=values, confirm=True))
        basket = development_workspace._ideas(self.desk)[saved["idea_id"]][1]["basket"]
        report = theme_backtest.analyze(basket)
        self.read.assert_called_with("2"*64)
        self.assertEqual(report["currency"], "KRW")
        self.assertEqual(report["seeds"], self.foundry)
        self.assertEqual(len(report["growth"]["dates"]), 505)
        self.assertNotIn(self.days[100], report["growth"]["dates"])
        self.assertAlmostEqual(report["metrics"]["basket"]["tracking_error"], preview["optimized_te"])
        self.assertAlmostEqual(report["residual"], 0)
        self.assertFalse(timing_theme.replay({}, basket, 0)["levels"])
        with self.assertRaises(ValueError):
            theme_backtest.analyze(dict(basket, snapshot="asia1:" + "3"*64 + ":" + "2"*64))
        basket["members"][0]["mic"] = "XHKG"
        with self.assertRaises(ValueError):
            theme_backtest.analyze(basket)
