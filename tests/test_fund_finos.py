"""Exercise the ACE FINOS and OpenBB paths with two synthetic mandates."""
from test_fund_monitor import _ACTIVE, _PASSIVE, MonitorFixture, _write

from tuna_farm.display_names import display_name
from tuna_farm.fund_finos import FundConnector

_HTML = "/finos/funds/"
_JSON = "/tuna-farm/funds/"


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
