"""Offline FINOS contract tests. All cases, public identities and keys are temporary."""
import json
import secrets
import sys
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch

from tuna_farm.openbb import make_server
from tuna_farm.rebalance_demo import demo_case
from tuna_farm.rebalance_finos import RebalanceConnector
from tuna_farm.rebalance_store import register

_ORIGIN = "http://localhost:3000"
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
        cls.connector = RebalanceConnector(cls.home, public_only=True)
        cls.key = secrets.token_hex(24)
        server = cls.enterClassContext(make_server(cls.connector, 0, keys={"reader": cls.key}, origin=_ORIGIN))
        cls.address = server.server_address
        thread = Thread(target=server.serve_forever, args=(.02,), daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(server.shutdown)

    def request(self, path, status=200, *, method="GET", auth=True, origin=_ORIGIN):
        headers = {"Origin": origin}
        if auth:
            headers["X-API-KEY"] = self.key
        with closing(HTTPConnection(*self.address, timeout=5)) as client:
            client.request(method, path, headers=headers)
            response = client.getresponse()
            raw = response.read().decode()
            self.assertEqual(response.status, status, path)
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            if origin == _ORIGIN:
                self.assertEqual(response.getheader("Access-Control-Allow-Methods"), "GET, OPTIONS")
            else:
                self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
            self.assertNotIn(self.key, raw)
            self.assertNotIn(self.home.name, raw)
            if status == 200:
                if path.startswith(_HTML):
                    self.assertEqual(response.headers.get_content_type(), "text/html")
                    return raw
                self.assertEqual(response.headers.get_content_type(), "application/json")
                return json.loads(raw)

    def test_read_only_scope_for_discovery_data_and_widgets(self):
        for path in self.connector.read_routes:
            with self.subTest(path=path):
                self.request(path, 401, auth=False)
                self.request(path, 405, method="POST")
                self.request(path, 204, method="OPTIONS", auth=False)
        self.request(_JSON + "stage", 403, origin="https://outside.invalid")
        self.request("/tuna-farm/notes", 405, method="POST")
        self.request("/tuna-farm/funds/summary", 404)

    def test_discovery_groups_share_fund_and_only_relevant_stage_options(self):
        self.assertEqual(self.request("/")["data_kind"], "synthetic")
        self.assertEqual(self.request("/agents.json"), {})
        app, = self.request("/apps.json")
        widgets = self.request("/widgets.json")
        self.assertEqual(app["name"], "Tuna Farm Rebalance")
        titles = {"evidence": "공시 대조", "weights": "비중 가설 검토", "trading": "거래 · 성과"}
        self.assertEqual(list(app["tabs"]), list(titles))
        groups = {g["paramName"]: set(g["widgetIds"]) for g in app["groups"]}
        self.assertEqual(groups["fund_id"], set(widgets))
        for slug, tab in app["tabs"].items():
            layout, = tab["layout"]
            widget = widgets[layout["i"]]
            self.assertEqual(tab["name"], titles[slug])
            self.assertEqual(widget["name"], titles[slug])
            self.assertTrue(widget["description"].startswith("조회 전용 · "))
            self.assertEqual(widget["type"], "html")
            self.assertFalse(widget["exportable"])
            self.assertTrue(widget["disableRetrievalForCopilot"])
            self.assertEqual("/" + widget["endpoint"], _HTML + slug)
            self.assertEqual(layout["i"] in groups["stage"], slug != "evidence")
            fields = {p["paramName"]: [opt["value"] for opt in p["options"]] for p in widget["params"]}
            self.assertEqual(fields["fund_id"], list(_TICKERS))
            self.assertEqual(fields.get("stage"), None if slug == "evidence" else list(_STAGES))
            self.assertEqual(fields.get("participation"), ["base", "5", "10", "20"] if slug == "trading" else None)
            if slug == "trading":
                participation = widget["params"][-1]
                self.assertEqual(participation["value"], "base")
                self.assertEqual([o["label"] for o in participation["options"]],
                                 ["등록한 참여율", "참여율 5%", "참여율 10%", "참여율 20%"])

    def test_api_separates_historical_evidence_and_chronological_simulations(self):
        for ticker in _TICKERS:
            self.assertEqual(self.request(_JSON + "evidence?fund_id=" + ticker), self.public[ticker])
            runs = []
            for phase in _STAGES:
                item = self.request(f"{_JSON}stage?fund_id={ticker}&stage={phase}")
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

    def test_bad_fields_duplicate_filters_and_unavailable_stages(self):
        for suffix in ("evidence?stage=forecast", "stage?participation=5", "stage?stage=monitor",
                       "stage?fund_id=unknown", "stage?stage=post&stage=forecast", "stage?stage=invalid"):
            with self.subTest(suffix=suffix):
                self.request(_JSON + suffix, 400)
        self.request(_HTML + "weights?participation=20", 400)
        self.assertIn("조회 보류", self.request(_HTML + "trading?stage=post&participation=99"))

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
            RebalanceConnector(private, public_only=True)
        desk = RebalanceConnector(private)
        item = desk.get(_JSON + "stage", {"fund_id": "0087F0", "stage": "monitor"})
        self.assertEqual(desk.get(_JSON + "stage", {}), item)
        self.assertIn("수시 · 매니저 제안", desk.get(_HTML + "weights", {}))
        self.assertEqual(item["data_kind"], "historical")
        self.assertNotIn("index", item["result"])
        self.request(_JSON + "stage?fund_id=0087F0&stage=monitor", 400)

    def test_render_stages_do_not_show_later_results(self):
        for ticker in _TICKERS:
            for stage in _STAGES:
                for slug in ("weights", "trading"):
                    page = self.request(f"{_HTML}{slug}?fund_id={ticker}&stage={stage}")
                    self.assertNotIn("조회 보류", page)
                    self.assertIn("모의 실습", page)
                    self.assertIn("SIM-" + ticker, page)
                    self.assertNotIn("<script", page)
                    if stage != "post":
                        self.assertNotIn("체결 수량 기준 비용 분해", page)
                    elif slug == "trading":
                        self.assertIn("체결 수량 기준 비용 분해", page)
                        self.assertIn("연율 액티브 위험" if ticker == "0087F0" else "연율 추적오차", page)
            self.assertIn("조회 보류", self.request(f"{_HTML}weights?fund_id={ticker}&stage=missing"))

    def test_reference_weight_replay_preserves_cash_and_separates_manager_target(self):
        for ticker in _TICKERS:
            path = _JSON + "stage?fund_id=" + ticker
            self.assertIsNone(self.request(path + "&stage=forecast")["modeled_weights"])
            before = self.request(path + "&stage=implementation")["modeled_weights"]
            self.assertTrue(all(r["filled"] is None for r in before["rows"]))
            after = self.request(path + "&stage=post")["modeled_weights"]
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
                frozen = self.connector.get(_JSON + "stage", params)["result"]
                market = frozen["market"]
                by_security = {r["security_id"]: r["trade_value"] for r in market["rows"]}
                orders = frozen["execution"]["orders"]
                self.assertEqual(by_security, {
                    order["security_id"]: order["reference_notional"] * (1 if order["side"] == "buy" else -1)
                    for order in orders})
                self.assertEqual(market["summary"]["trade_coverage"], 1)
                for label, rate in (("base", .1), ("5", .05), ("10", .1), ("20", .2)):
                    with self.subTest(ticker=ticker, rate=label):
                        item = self.connector.get(_HTML + "trading", {**params, "participation": label})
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
                self.assertEqual(self.connector.get(_JSON + "stage", params)["result"], frozen)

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
        connector = RebalanceConnector(folder, public_only=True)
        stub = SimpleNamespace(render=lambda slug, data, theme: data)
        with patch.dict(sys.modules, {"tuna_farm.rebalance_render": stub}):
            for rate in ("base", "20"):
                item = connector.get(_HTML + "trading", {"stage": "post", "participation": rate})
                stats = item["result"]["market"]["summary"]
                self.assertLess(stats["trade_coverage"], 1)
                self.assertLess(stats["days_trade_coverage"], stats["trade_coverage"])
                for row in item["scenario"]["rows"][:2]:
                    self.assertIsNone(row["baseline"])
                    self.assertIsNone(row["current"])
