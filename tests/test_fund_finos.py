"""Exercise the ACE FINOS and OpenBB paths with two synthetic mandates."""
import json
from contextlib import closing
from http.client import HTTPConnection
from threading import Thread

from test_fund_monitor import _ACTIVE, _PASSIVE, MonitorFixture, _write

from tuna_farm.display_names import display_name
from tuna_farm.fund_finos import FundConnector
from tuna_farm.history_finos import local_key
from tuna_farm.openbb import make_server

_HTML = "/finos/funds/"
_JSON = "/tuna-farm/funds/"
_ORIGIN = "http://localhost:3000"


class FundFinosTests(MonitorFixture):
    def test_basket_labels_preserve_share_class_source_name_and_issuer_id(self):
        for ticker, suffix, share in ((_PASSIVE, "GOOGL", "A"), (_ACTIVE, "GOOG", "C")):
            self.funds[ticker]["basket"][0].update(security_id=suffix + " US", name="ALPHABET INC-CL " + share)
        self.build()
        conn = FundConnector(self.home)
        for ticker in (_PASSIVE, _ACTIVE):
            row = self.funds[ticker]["basket"][0]
            data = conn.get(_JSON + "positions", {"fund_id": ticker})
            self.assertEqual(data["basket"][0], row)
            page = conn.get(_HTML + "positions", {"fund_id": ticker})
            caption = "알파벳 " + row["name"][-1] + "주"
            self.assertLess(page.index(caption), page.index(row["security_id"]))
            self.assertIn(row["name"], page)

    def test_labels_require_both_name_and_identifier(self):
        self.assertEqual(display_name("NVIDIA Corp", "NVDA.XNAS"), "엔비디아")
        self.assertEqual(display_name("NVIDIA Corp", "DIFFERENT"), "NVIDIA Corp")
        self.assertEqual(display_name("New fund", "NVDA.XNAS"), "New fund")
        self.assertEqual(display_name("NVIDIA Corp", "NVDA.XNAS", "원래 한글 이름"), "원래 한글 이름")
        self.assertEqual(display_name(None, "SOME.ID"), "SOME.ID")

    def test_authenticated_read_only_discovery_and_views(self):
        run = self.build()
        key = local_key(self.home)
        server = make_server(FundConnector(self.home, public_only=True), 0, keys={"reader": key}, origin=_ORIGIN)
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def request(path, status=200, method="GET", auth=True):
            with closing(HTTPConnection(*server.server_address, timeout=5)) as client:
                headers = {"Origin": _ORIGIN}
                if auth:
                    headers["X-API-KEY"] = key
                client.request(method, path, headers=headers)
                response = client.getresponse()
                raw = response.read().decode()
                self.assertEqual(response.status, status, path)
                self.assertEqual(response.getheader("Cache-Control"), "no-store")
                self.assertNotIn(key, raw)
                self.assertNotIn(str(self.home), raw)
                if status == 200:
                    if path.startswith(_HTML):
                        self.assertEqual(response.headers.get_content_type(), "text/html")
                        self.assertNotIn("<script", raw.lower())
                        return raw
                    return json.loads(raw)

        app, = request("/apps.json")
        widgets = request("/widgets.json")
        titles = {"summary": "상품 개요", "positions": "보유 내역 · 지수", "nav": "NAV · 성과"}
        self.assertEqual(app["name"], "Tuna Farm ACE")
        self.assertEqual(list(app["tabs"]), list(titles))
        self.assertEqual(app["groups"][0]["paramName"], "fund_id")
        self.assertEqual(app["groups"][0]["widgetIds"], ["tuna_farm_funds_positions", "tuna_farm_funds_nav"])
        for slug, tab in app["tabs"].items():
            widget = widgets[tab["layout"][0]["i"]]
            self.assertEqual(tab["name"], titles[slug])
            self.assertEqual(widget["name"], titles[slug])
            self.assertTrue(widget["description"].startswith("조회 전용 · "))
            fields = {p["paramName"]: p for p in widget["params"]}
            if slug == "nav":
                self.assertEqual(list(fields), ["fund_id", "window", "page", "run_id"])
                self.assertEqual([o["value"] for o in fields["window"]["options"]], ["20", "60", "252", "all"])
                self.assertEqual(fields["window"]["value"], "60")
                self.assertEqual(fields["page"]["value"], "1")
            self.assertFalse(widget["exportable"])
            self.assertTrue(widget["disableRetrievalForCopilot"])
            self.assertEqual("/" + widget["endpoint"], _HTML + slug)
            params = "?fund_id=" + _ACTIVE if slug != "summary" else ""
            for prefix in (_JSON, _HTML):
                request(prefix + slug, 401, auth=False)
                request(prefix + slug, 405, method="POST")
            view = request(_JSON + slug + params)
            self.assertEqual(view["sha256"], run["sha256"])
            page = request(_HTML + slug + params)
            self.assertIn(run["run_id"], page)
            self.assertIn("Test " + _ACTIVE, page)
            if slug == "summary":
                self.assertIn("ACE ETF 상품 분석", page)
                self.assertIn("분석 대상 ETF", page)
            if slug == "positions":
                self.assertIn("Basket only", page)
                self.assertIsNone(view["review"]["positions"])
                self.assertIsNone(view["review"]["cash"])
            if slug == "nav":
                self.assertNotIn("basket", view)
                self.assertIn("성과 대조 보류", page)
        request(_JSON + "nav?window=20", 400)
        request(_JSON + "positions?fund_id=BAD", 400)
        request(_JSON + "summary?run_id=../private", 400)

    def test_account_evidence_requires_separate_reader_even_after_refresh(self):
        public = self.build()
        local = FundConnector(self.home, public_only=True)
        for ticker in self.funds:
            self.save_account(ticker)
        private = self.build(records=self.records)
        with self.assertRaisesRegex(ValueError, "manager-key"):
            FundConnector(self.home, public_only=True)
        for params in ({}, {"run_id": private["run_id"]}):
            with self.assertRaises(ValueError):
                local.get(_JSON + "summary", params)
            self.assertIn("조회 보류", local.get(_HTML + "positions", params))
        self.assertTrue(local.get(_JSON + "summary", {"run_id": public["run_id"]})["pinned"])
        desk = FundConnector(self.home)
        summary = desk.get(_JSON + "summary", {})
        self.assertTrue(all(row["cash"] == 1200 and row["tracking"] for row in summary["funds"]))
        for ticker in self.funds:
            params = {"fund_id": ticker}
            page = desk.get(_HTML + "positions", params)
            self.assertIn("Test equity", page)
            self.assertIn("Basket only", page)
            self.assertIn("10.00%", page)
            self.assertIn("업종별 비중", page)
            self.assertIn("발행사별 비중", page)
            self.assertIn("미설명 차이 종목 수" if ticker == _PASSIVE else "명시된 목표 대비 제안 회전율", page)
            nav = desk.get(_HTML + "nav", params)
            self.assertIn("연율 추적오차" if ticker == _PASSIVE else "연율 액티브 위험", nav)
            self.assertIn("+2,000.00 bp", nav)
            self.assertIn("기초 비중 기여도 / 잔차", nav)
            self.assertIn("종목별 기여도", nav)

    def test_partial_book_keeps_verified_cash_and_escapes_text(self):
        account = self.save_account(_ACTIVE)
        account["holdings"]["rows"][0]["market_value"] -= 600
        _write(self.records / (_ACTIVE + ".json"), account)
        self.funds[_ACTIVE]["basket"][0]["name"] = "<script>테스트</script>"
        self.build(records=self.records)
        page = FundConnector(self.home).get(_HTML + "positions", {"fund_id": _ACTIVE})
        self.assertIn("보유 비중 대조 보류", page)
        self.assertIn("5.00% / 0.00%", page)
        self.assertIn("10.00%", page)
        self.assertIn("&lt;script&gt;테스트", page)
        self.assertNotIn("<script>", page)

    def test_gap_stale_and_invalid_page_display(self):
        self.funds[_PASSIVE]["nav"].pop(1)
        self.build()
        conn = FundConnector(self.home)
        with self.assertRaises(ValueError):
            self.build(tickers=(_ACTIVE,))
        page = conn.get(_HTML + "nav", {"window": "all", "theme": "light"})
        self.assertIn("최근 펀드 또는 시세 갱신 실패", page)
        self.assertIn("2024-04-02", page)
        self.assertEqual(page.count('<line class="ref"'), 1)
        self.assertIn("조회 보류", conn.get(_HTML + "nav", {"page": "-1"}))
