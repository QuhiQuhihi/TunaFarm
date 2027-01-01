"""US release fixture for point-in-time stock screens and basket resolution."""

import hashlib
import json
import os
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

try:
    import numpy as np
except ImportError:
    np = None
else:
    from tuna_farm import timing_stocks as stocks


@unittest.skipIf(np is None, "NumPy is required for market timing")
class StockTimingTests(unittest.TestCase):
    def test_explorer_save_replays_the_selected_version_and_rejects_bad_inputs(self):
        from tuna_farm import explorer_workspace, timing_data, workflow_workspace

        self.enterContext(patch.dict(os.environ, TUNA_FARM_DELIVERY=str(self.home)))
        desk = workflow_workspace.WorkflowDesk(None, self.home / "pilot", self.home / "team")
        handle = explorer_workspace.ExplorerWorkspace(desk, owner="writer").handle
        panel = timing_data.load_panel()
        rng = np.random.default_rng(218)
        # Add market proxies only to the test panel. Issuer prices and identifiers come from SQLite.
        for s in timing_data._SYMBOLS:
            panel["prices"][s] = (100*np.exp(np.r_[0., .007*self.x+rng.normal(0, .004, 379)].cumsum())).tolist()
        self.enterContext(patch.object(timing_data, "load_panel", return_value=panel))
        selection = dict(as_of=self.days[-1], window=63, snapshot=panel["snapshot"])
        hits = handle(dict(op="stocks", query="AVGO,YY", **selection))
        self.assertEqual([r["symbol"] for r in hits["matches"]], ["AVGO", "YY"])
        self.assertEqual(hits["matches"][0]["basket"]["status"], "unavailable")
        values = dict(**selection, title="가상 설계", symbols=["AVGO", "YY"], idea_id="", version="", investor_value="")
        save = {"op": "save_basket", "values": values, "confirm": True}
        for invalid in ({"snapshot": "stale"}, {"symbols": ["AVGO", "avgo"]}, {"symbols": ["FOO"]},
                        {"as_of": "1990-01-01"}, {"members": []}, {"window": 23}, {"version": "1"}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                handle({**save, "values": {**values, **invalid}})
        for invalid in ({"confirm": False}, {"owner": "forged"}):
            with self.assertRaises(ValueError):
                handle({**save, **invalid})
        self.assertFalse(desk.idea_path.exists())
        first = handle(save)
        self.assertFalse(handle(save)["added"])
        key = first["idea_id"]
        second = handle({**save, "values": {**values, "symbols": ["YY"], "idea_id": key, "version": "1"}})
        self.assertEqual((second["idea_id"], second["version"]), (key, 2))
        self.assertEqual(len(handle({"op": "catalog"})["ideas"]), 1)
        for version, expected in (("1", ["AVGO", "YY"]), ("2", ["YY"])):
            params = dict(idea_id=key, version=version)
            report = handle(dict(op="view", widget="timing", params=params))["overview"]["timing"]
            basket = report["basket"]
            self.assertEqual([m["symbol"] for m in basket["theme_basket"]["members"]], expected)
            self.assertNotIn("levels", basket)
            replay = report["reports"][2][1]
            self.assertEqual(replay["observations"], 379)
            # The observed trend uses 63 returns. This short fixture still
            # lacks six matured annual pairs for a 12-month forecast.
            paths = {"AVGO": np.cumprod(1 + self.y), "YY": np.cumprod(1 + 1.2*self.y)}
            prices = np.mean([paths[ticker] for ticker in expected], axis=0)
            current = replay["points"][2]
            self.assertEqual(current["status"], "observed")
            self.assertAlmostEqual(current["value"], prices[-1]/prices[-64] - 1)
            self.assertEqual(replay["points"][-1]["status"], "held")
            self.assertIsNone(replay["points"][-1]["probs"])

    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.home / "US_stocks_ETFs_CUSIP_ISIN_MIC_CA_fixture.sqlite"
        self.days = np.busday_offset("2022-01-03", np.arange(380)).astype(str).tolist()
        rng = np.random.default_rng(906)
        self.x = rng.normal(size=379)
        self.scores = dict(zip(self.days[1:], self.x.tolist()))
        self.y = .001 + .016 * self.x + rng.normal(0, .003, size=379)
        self.y[-63:] += .004
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE periods(listing_id PRIMARY KEY,symbol,mic,country,currency,asset_type,isin,cusip,name);
                CREATE TABLE identifier_periods(period_id PRIMARY KEY,listing_id,symbol,mic,currency,
                                                asset_type,isin,cusip,first_session,last_session);
                CREATE TABLE prices(listing_id,period_id,trade_date,open,high,low,close,adjusted_close,
                                    adjustment_factor,lookup_ok,action_bounded,volume);
                CREATE INDEX dates ON prices(trade_date);
            """)
            for ident, ticker, name, r, cut in (
                (1, "AVGO", "Broadcom Inc", self.y, 0),
                (2, "XX", "Synthetic Company", -self.y, 0),
                (3, "YY", "Synthetic Company 2", self.y * 1.2, 0),
                (4, "NEW", "Short History", self.y, 355),
                (5, "FOO", "Fund", self.y, 0),
            ):
                cusip = f"FAKE{ident:05}"
                info = (ticker, "XNAS", "USD", "ETF" if ident == 5 else "Stock", "US"+cusip+"0", cusip)
                db.execute("INSERT INTO periods VALUES(?,?,?,'US',?,?,?,?,?)", (ident, *info, name))
                db.execute("INSERT INTO identifier_periods VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (ident+10, ident, *info, self.days[cut], self.days[-1]))
                levels = np.r_[100., 100 * np.cumprod(1+r)]
                db.executemany("INSERT INTO prices VALUES(?,?,?,?,?,?,?,?,1,1,1,10000)",
                               ((ident, ident+10, d, px, px, px, px, px)
                                for d, px in zip(self.days[cut:], levels[cut:], strict=True)))
            db.commit()
        self.digest = hashlib.sha256(self.path.read_bytes()).hexdigest()

    def report(self, width=63, symbol="AVGO", **kwargs):
        return stocks.analyze(self.days, self.scores, width, symbol, home=self.home, **kwargs)

    def update(self, sql):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(sql)

    def test_ols_and_hac_against_direct_linear_algebra(self):
        result = self.report(snapshot=self.digest)
        self.assertEqual((result["universe"], result["tested"], result["positive"]), (4, 3, 2))
        row = result["lookup"]
        design = np.column_stack([np.ones(189), self.x[-189:]])
        y = self.y[-189:]
        alpha, beta = np.linalg.lstsq(design[:126], y[:126], rcond=None)[0]
        err = y - design @ [alpha, beta]
        excess = err[126:].mean()
        self.assertAlmostEqual(row["beta"], beta)
        self.assertAlmostEqual(row["drift_bp"], alpha*1e4)
        self.assertAlmostEqual(row["market_bp"], beta*self.x[-63:].mean()*1e4)
        self.assertAlmostEqual(row["residual_bp"], excess*1e4)
        self.assertAlmostEqual(row["change"], np.prod(1+y[-63:])-1)
        self.assertAlmostEqual(row["adv"], 1e6*np.cumprod(1+self.y)[-21:].mean())
        b = -design[126:].mean(0) @ np.linalg.pinv(design[:126])
        influence = np.r_[b*err[:126]*np.sqrt(126/124), (err[126:]-excess)/np.sqrt(63*62)]
        kernel = np.maximum(1 - np.abs(np.subtract.outer(np.arange(189), np.arange(189)))/6, 0)
        self.assertAlmostEqual(row["t"], excess/np.sqrt(influence @ kernel @ influence))
        self.assertTrue(row["significant"])
        self.assertTrue(all(r["residual_bp"] > 0 for r in result["rows"]))
        self.assertEqual(self.report(symbol="브로드컴")["lookup"], row)
        self.assertEqual(self.report(symbol=row["isin"])["lookup"], row)
        self.assertIsNone(self.report(symbol="Synthetic")["lookup"])
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).hexdigest(), self.digest)
        json.dumps(result, allow_nan=False)

    def test_short_horizons_ipo_and_correction(self):
        for width in (5, 21):
            result = self.report(width)
            self.assertEqual((result["tested"], result["eligible"]), (0, 3))
            self.assertIsNotNone(result["lookup"]["residual_bp"])
            for key in ("p", "q", "t", "significant"):
                self.assertIsNone(result["lookup"][key])
        np.testing.assert_allclose(stocks._bh(np.array([.3, .01, .015, .8])), [.4, .03, .03, .8])
        short = self.report(symbol="new")["lookup"]
        self.assertEqual(short["history_n"], 24)
        self.assertEqual(short["recent_start"], self.days[-25])
        self.assertIsNotNone(short["adjusted_bp"])
        self.assertIsNone(short["residual_bp"])
        self.assertIsNone(short["change"])
        self.assertTrue(short["reason"])
        self.assertIsNone(stocks.analyze(self.days[:-25], self.scores, 63, "NEW", home=self.home)["lookup"])

    def test_prior_coverage_and_adv_requirements_are_independent(self):
        for d in self.days[-189:-164]:
            del self.scores[d]
        row = self.report()["lookup"]
        self.assertEqual(row["base_n"], 101)
        self.assertIsNotNone(row["beta"])
        del self.scores[self.days[-164]]
        self.assertIsNone(self.report()["lookup"]["beta"])
        self.scores = dict(zip(self.days[1:], self.x.tolist()))
        self.update(f"UPDATE prices SET volume=0 WHERE listing_id=1 "
                    f"AND trade_date BETWEEN '{self.days[-21]}' AND '{self.days[-18]}'")
        self.assertIsNotNone(self.report()["lookup"]["adv"])
        self.update(f"UPDATE prices SET volume=0 WHERE listing_id=1 AND trade_date='{self.days[-17]}'")
        held = self.report()["lookup"]
        self.assertIsNone(held["adv"])
        self.assertIsNone(held["residual_bp"])
        self.assertIn("거래대금", held["reason"])

    def test_rejected_corporate_actions_remove_both_pairs_and_coverage_boundaries(self):
        self.update(f"UPDATE prices SET action_bounded=0 WHERE listing_id=1 AND trade_date='{self.days[-8]}'")
        row = self.report()["lookup"]
        self.assertEqual(row["n"], 61)
        self.assertIsNone(row["change"])
        self.assertEqual(row["history_n"], 6)
        self.assertEqual(self.report(snapshot=self.digest)["rows"], [])
        del self.scores[self.days[-3]]
        del self.scores[self.days[-4]]
        self.assertEqual(self.report(5)["lookup"]["n"], 3)
        self.assertIsNotNone(self.report(5)["lookup"]["residual_bp"])
        del self.scores[self.days[-2]]
        self.assertEqual(self.report(5)["rows"], [])
        self.assertIsNone(self.report(5)["lookup"]["residual_bp"])
        self.update(f"UPDATE prices SET volume=0 WHERE listing_id=1 AND trade_date='{self.days[-1]}'")
        self.assertIsNone(self.report()["lookup"]["residual_bp"])

    def test_resolve_preserves_order_and_rejects_invalid_or_partial_baskets(self):
        names = stocks.resolve(self.days, ["new", " AVGO "], home=self.home, snapshot=self.digest)
        self.assertEqual([n["symbol"] for n in names], ["NEW", "AVGO"])
        self.assertEqual(names[1]["name"], "브로드컴")
        self.assertEqual(names[1]["period_id"], 11)
        for invalid in ([], ["AVGO", "avgo"], ["XX", "FOO"], ["XX", "unknown"], ["Broadcom"],
                        ["XX", None], ["'"], "XX", [f"T{i}" for i in range(31)]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                stocks.resolve(self.days, invalid, home=self.home)
        with self.assertRaises(ValueError):
            stocks.resolve(self.days[:-25], ["NEW"], home=self.home)
        with self.assertRaises(ValueError):
            stocks.resolve(self.days, ["XX"], home=self.home, snapshot="0"*64)
        self.update(f"UPDATE prices SET high=0 WHERE listing_id=1 AND trade_date='{self.days[-1]}'")
        with self.assertRaises(ValueError):
            stocks.resolve(self.days, ["XX", "AVGO"], home=self.home)
        self.assertEqual(stocks.resolve(self.days[:-1], ["AVGO"], home=self.home)[0]["symbol"], "AVGO")

    def test_duplicates_and_changed_identity(self):
        self.update("""
            UPDATE identifier_periods SET symbol='AVGO' WHERE listing_id=2;
            UPDATE identifier_periods SET cusip='FAKE99999' WHERE listing_id=3;
            INSERT INTO prices SELECT * FROM prices WHERE listing_id=4;
        """)
        self.assertEqual(self.report()["rows"], [])
        for symbol in ("AVGO", "YY", "NEW"):
            with self.subTest(symbol=symbol), self.assertRaises(ValueError):
                stocks.resolve(self.days, [symbol], home=self.home)
        self.path.with_name(self.path.name+"-wal").touch()
        self.assertTrue(self.report()["issues"])
