"""Exercise rebalance views on a temporary synthetic registry."""
import sys
import unittest
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from tuna_farm.rebalance_demo import demo_case
from tuna_farm.rebalance_finos import read_view
from tuna_farm.rebalance_store import Registry, register

_HTML = "/finos/rebalance/"
_JSON = "/tuna-farm/rebalance/"
_STAGES = ("forecast", "announcement", "implementation", "post")
_TICKERS = ("0155M0", "0087F0", "435040")


def _identity(ticker):
    return {"fund_id": ticker, "fund_name": "Test " + ticker, "isin": "TEST-" + ticker,
            "strategy": "active" if ticker == "0087F0" else "passive", "currency": "KRW",
            "benchmark_id": "INDEX-" + ticker, "run_id": "test-ace-snapshot",
            "data_kind": "historical", "retrospective_only": True}


class RebalanceFinosTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = Path(cls.enterClassContext(TemporaryDirectory()))
        cls.public = {ticker: _identity(ticker) for ticker in _TICKERS}
        cases = [demo_case(fund) for fund in cls.public.values()]
        register(cls.home, cls.public, cases, local=True)
        cls.store = Registry(cls.home, public_only=True)

    def read(self, route, **params):
        return read_view(route, params, self.store)

    def test_api_separates_historical_evidence_and_chronological_simulations(self):
        for ticker in _TICKERS:
            self.assertEqual(self.read(_JSON + "evidence", fund_id=ticker), self.public[ticker])
            runs = []
            for phase in _STAGES:
                item = self.read(_JSON + "stage", fund_id=ticker, stage=phase)
                result = item["result"]
                self.assertEqual(item["data_kind"], "synthetic")
                self.assertEqual(item["fund_id"], ticker)
                self.assertEqual(item["stage"], phase)
                self.assertEqual(result["context"]["strategy"], self.public[ticker]["strategy"])
                self.assertEqual(item["run_id"], result["run_id"])
                self.assertEqual(item["case_id"], result["case_id"])
                self.assertNotIn(item["run_id"], runs)
                runs.append(item["run_id"])
                self.assertEqual([r["run_id"] for r in item["timeline"]], runs)
                self.assertEqual(item["notes"][0]["run_id"], runs[0])
                if phase == "forecast":
                    self.assertNotIn("market", result)
                    self.assertNotIn("execution", result)
                    self.assertEqual(set(result["index"]["sources"]), {"prior_drifted", "forecast"})
                if phase != "post":
                    self.assertNotIn("tracking", result)
            self.assertEqual(result["execution"]["status"], "partial" if ticker == "435040" else "complete")
            self.assertEqual(result["portfolio"]["summary"]["target_turnover"] is not None, ticker == "0087F0")

    def test_bad_fields_and_unavailable_stages(self):
        for route, params in (
            (_JSON + "evidence", {"stage": "forecast"}), (_JSON + "stage", {"participation": "5"}),
            (_JSON + "stage", {"stage": "monitor"}), (_JSON + "stage", {"fund_id": "unknown"}),
            (_JSON + "stage", {"stage": "invalid"}), (_HTML + "weights", {"participation": "20"}),
        ):
            with self.subTest(route=route, params=params), self.assertRaises(ValueError):
                self.read(route, **params)
        self.assertIn("조회 보류", self.read(_HTML + "trading", stage="post", participation="99"))

    def test_manager_monitor_isolated_from_public_service(self):
        fund = self.public["0087F0"]
        case = demo_case(fund)
        run = case["runs"][0]
        case.update(data_kind="historical", runs=[run])
        del case["note"], run["index"]
        del run["context"]["announcement_at"], run["context"]["effective_at"]
        run["context"].update(data_kind="historical", phase="monitor", as_of="2020-02-01T19:00:00+09:00")
        run["portfolio"].update(observed_at="2020-02-01T15:30:00+09:00", available_at="2020-02-01T16:30:00+09:00")
        private = self.home / "private"
        register(private, self.public, [case], local=False)
        with self.assertRaisesRegex(ValueError, "manager"):
            Registry(private, public_only=True)
        private_view = partial(read_view, store=Registry(private))
        item = private_view(_JSON + "stage", {"fund_id": "0087F0", "stage": "monitor"})
        self.assertEqual(private_view(_JSON + "stage", {}), item)
        self.assertIn("수시 · 매니저 제안", private_view(_HTML + "weights", {}))
        self.assertEqual(item["data_kind"], "historical")
        self.assertNotIn("index", item["result"])
        with self.assertRaises(ValueError):
            self.read(_JSON + "stage", fund_id="0087F0", stage="monitor")

    def test_render_stages_do_not_show_later_results(self):
        for ticker in _TICKERS:
            for stage in _STAGES:
                for slug in ("weights", "trading"):
                    page = self.read(_HTML + slug, fund_id=ticker, stage=stage)
                    self.assertNotIn("조회 보류", page)
                    self.assertIn("모의 실습", page)
                    self.assertIn("SIM-" + ticker, page)
                    self.assertNotIn("<script", page)
                    if stage != "post":
                        self.assertNotIn("체결 수량 기준 비용 분해", page)
                    elif slug == "trading":
                        self.assertIn("체결 수량 기준 비용 분해", page)
                        self.assertIn("연율 액티브 위험" if ticker == "0087F0" else "연율 추적오차", page)
            self.assertIn("조회 보류", self.read(_HTML + "weights", fund_id=ticker, stage="missing"))

    def test_reference_weight_replay_preserves_cash_and_separates_manager_target(self):
        for ticker in _TICKERS:
            view = partial(self.read, _JSON + "stage", fund_id=ticker)
            self.assertIsNone(view(stage="forecast")["modeled_weights"])
            before = view(stage="implementation")["modeled_weights"]
            self.assertTrue(all(r["filled"] is None for r in before["rows"]))
            after = view(stage="post")["modeled_weights"]
            rows = {r["security_id"]: r for r in after["rows"]}
            self.assertAlmostEqual(sum(r["filled"] for r in rows.values()), 1)
            if ticker == "0087F0":
                self.assertEqual(after["comparator"], "manager")
                self.assertEqual(rows["SIM-C"]["comparator"], .08)
                self.assertTrue(all(r["filled_minus_comparator"] == 0 for r in rows.values()))
            elif ticker == "435040":
                self.assertEqual(rows["SIM-D"]["filled_minus_comparator"], -.105)
                self.assertEqual(rows["CASH"]["filled"], .115)
            else:
                self.assertEqual(after["comparator"], "effective")
                self.assertEqual(rows["CASH"]["filled_minus_comparator"], .01)

    def test_participation_changes_capacity_only(self):
        # Capture the object handed to the renderer without requiring any HTML layout.
        stub = SimpleNamespace(render=lambda slug, data, theme: data)
        with patch.dict(sys.modules, {"tuna_farm.rebalance_render": stub}):
            for ticker in _TICKERS:
                params = {"stage": "post", "fund_id": ticker}
                frozen = self.read(_JSON + "stage", **params)["result"]
                market = frozen["market"]
                by_security = {r["security_id"]: r["trade_value"] for r in market["rows"]}
                orders = frozen["execution"]["orders"]
                self.assertEqual(by_security, {
                    order["security_id"]: order["reference_notional"] * (1 if order["side"] == "buy" else -1)
                    for order in orders})
                self.assertEqual(market["summary"]["trade_coverage"], 1)
                for label, rate in (("base", .1), ("5", .05), ("10", .1), ("20", .2)):
                    with self.subTest(ticker=ticker, rate=label):
                        item = self.read(_HTML + "trading", **params, participation=label)
                        self.assertEqual(item["result"], frozen)
                        scenario = item["scenario"]
                        self.assertEqual(scenario["rate"], rate)
                        for row, quote in zip(scenario["rows"], market["rows"], strict=True):
                            self.assertEqual(row["security_id"], quote["security_id"])
                            for clock in ("baseline", "current"):
                                expected = abs(quote["trade_value"]) / (rate * quote[clock]["daily_value"])
                                self.assertAlmostEqual(row[clock], expected)
                        self.assertAlmostEqual(scenario["longest"], market["summary"]["max_days_to_trade"] * .1 / rate)
                        self.assertAlmostEqual(scenario["stress"], 2 * scenario["longest"])
                self.assertEqual(self.read(_JSON + "stage", **params)["result"], frozen)

    def test_zero_volume_and_missing_quotes_never_become_zero_day_estimates(self):
        case = demo_case(self.public["0155M0"])
        for run in case["runs"][-2:]:
            for row in run["market"]["observations"]:
                if row["security_id"] == "SIM-A":
                    row["daily_value"] = 0
                elif row["security_id"] == "SIM-B":
                    row["bid"] = None
        folder = self.home / "limited"
        register(folder, self.public, [case], local=True)
        store = Registry(folder, public_only=True)
        stub = SimpleNamespace(render=lambda slug, data, theme: data)
        with patch.dict(sys.modules, {"tuna_farm.rebalance_render": stub}):
            for rate in ("base", "20"):
                item = read_view(_HTML + "trading", {"stage": "post", "participation": rate}, store)
                stats = item["result"]["market"]["summary"]
                self.assertLess(stats["trade_coverage"], 1)
                self.assertLess(stats["days_trade_coverage"], stats["trade_coverage"])
                for row in item["scenario"]["rows"][:2]:
                    self.assertIsNone(row["baseline"])
                    self.assertIsNone(row["current"])
