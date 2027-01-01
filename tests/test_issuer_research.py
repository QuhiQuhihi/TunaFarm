"""Public issuer research with synthetic observations and no account, network or workstation dependencies."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from agent_fixture import DASHBOARD, displayed

from tuna_farm import issuer_research as ir
from tuna_farm import product_ideas, research_agent, research_desk
from tuna_farm.ace_disclosure import _FUNDS

DAY = "2026-12-23"
ESTIMATE = {"eps": 12, "previous_eps": 10, "as_of": "2026-11-30", "previous_as_of": "2026-10-02",
            "source": "PRIVATE report", "basis": "annual", "period": "FY2027", "currency": "USD",
            "url": "https://example.org/current", "previous_url": "https://example.org/previous"}
ROW = {"asset_type": "Stock", "identifier": "NVDA.XNAS", "currency": "USD", "close": 240,
       "last_split": None, "split_from": "2026-01-01", "weight": 0.4, "volatility": 35,
       "krw_contribution": 13.556, "krw_share": 100, "issue": ""}


class EstimateTests(unittest.TestCase):
    def test_same_year_change_and_multiple(self):
        val = ir.valuation(ROW, ESTIMATE, DAY)
        self.assertEqual((val["change"], val["pct"], val["per"], val["age"]), (2, 20, 20, 23))
        self.assertEqual(ir.valuation({**ROW, "close": None}, ESTIMATE, DAY)["pct"], 20)

    def test_loss_zero_reversal_and_missing_comparator(self):
        for prior, eps, label in ((-3, -1, "적자 축소"), (-2, -4, "적자 확대"), (-1, 2, "흑자 전환 예상"),
                                  (1, -2, "적자 전환 예상"), (0, 0, "유지")):
            val = ir.valuation(ROW, dict(ESTIMATE, previous_eps=prior, eps=eps), DAY)
            self.assertEqual(val["direction"], label)
            self.assertIsNone(val["pct"])
            self.assertEqual(val["per"], 120 if eps > 0 else None)
        one = ir.valuation(ROW, {k: v for k, v in ESTIMATE.items() if not k.startswith("previous")}, DAY)
        self.assertIsNone(one["change"])
        self.assertEqual(one["per"], 20)

    def test_no_lookahead_currency_mismatch_or_invalid_source(self):
        for change in ({"currency": "EUR"}, {"as_of": "2026-12-24"}, {"previous_as_of": "2026-11-30"},
                       {"url": "file:///disk"}, {"eps": False}, {"eps": float("inf")}, {"period": "FY2025"},
                       {"period": "2026-01-01"}, {"eps": None}, {"previous_url": "javascript:alert(1)"}):
            with self.subTest(change=change):
                v = ir.valuation(ROW, {**ESTIMATE, **change}, DAY)
                self.assertIsNone(v["per"])
                self.assertIsNone(v["change"])

    def test_only_values_after_verified_split_and_listing_are_usable(self):
        for change in ({"last_split": "2026-11-10"}, {"split_from": "2026-11-10"}):
            val = ir.valuation({**ROW, **change}, ESTIMATE, DAY)
            self.assertIsNone(val["pct"])
            self.assertEqual(val["per"], 20)
        for change in ({"last_split": "2026-12-01"}, {"split_from": None}, {"asset_type": "ETF"}):
            self.assertIsNone(ir.valuation({**ROW, **change}, ESTIMATE, DAY)["eps"])

    def test_fx_uses_a_common_quote_day_and_rejects_duplicates(self):
        home = Path(self.enterContext(TemporaryDirectory()))
        path = home / "ecb_fx.json"
        row = {"USD": "1.25", "KRW": "1500"}
        path.write_text(json.dumps({"url": ir.ECB, "rates": {DAY: row, "2026-12-24": row}}))
        self.assertEqual(ir.rates(home, DAY), {DAY: 1200.0})
        path.write_text('{"url":"a","url":"b"}')
        with self.assertRaises(ValueError):
            ir.rates(home, DAY)


class DeskTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.file = self.home / "us_earnings.json"
        self.file.write_text(json.dumps({"NVDA US": ESTIMATE}))
        group = {"weight": 0.4, "n": 60, "count": 1, "volatility": 13.556, "residual": 0, "end": DAY,
                 "start": "2026-09-29"}
        other = dict(ROW, asset_type="Cash", currency="KRW", identifier=None, weight=.6,
                     krw_contribution=None, krw_share=None, close=None, issue="주가 위험 제외")
        self.risk = {"groups": {"USD": group}, "combined": group, "total_weight": 1,
                     "rows": {"NVDA US": ROW, "010010": other}}
        self.enterContext(patch.object(ir.issuer_risk, "read", return_value=self.risk))
        self.ask = self.enterContext(patch.object(research_agent.accounts, "ask", return_value="연구 초안"))
        self.enterContext(patch.object(research_agent.accounts, "status", return_value="connected"))
        self.params = {"fund_id": "483320", "peer_id": "issuers", "study_days": "60", "budget": "1", "issuer": "엔비디아"}
        self.desk = self.create("483320")

    def create(self, ticker):
        _, isin, strategy, _, benchmark = _FUNDS[ticker]
        fund = {"fund_id": ticker, "isin": isin, "strategy": strategy, "scope": "public", "fund_name": "ACE " + ticker,
                "benchmark_name": benchmark, "snapshot_date": DAY, "market_check": {"market_snapshot_id": "snapshot",
                "audit_id": "audit"}, "basket": [{"security_id": "NVDA US", "name": "NVIDIA Corp"},
                                                  {"security_id": "010010", "name": "원화현금"}]}
        src = Mock(scope="public", tickers=[ticker])
        src.available.return_value = ["monitor"]
        src.context.return_value = {"fund": fund, "run": {"run_id": "monitor"}}
        with patch.object(research_desk, "_remember"), patch.object(research_desk, "_summary"):
            desk = research_desk.ResearchDesk(src, self.home)
        desk.displayed = research_agent.DisplayedComparison(DASHBOARD)
        return desk

    def body(self):
        widget = {"widget_id": "tuna_farm_desk_overview", "uuid": "instance", "metadata": {"lastUpdated": 1510},
                  "params": [{"name": k, "current_value": v} for k, v in self.params.items()]}
        return {"messages": [{"role": "human", "content": "가설 분석"}], "widgets": {"secondary": [widget]},
                "workspace_state": {"current_dashboard_uuid": DASHBOARD, "current_dashboard_info": {
                    "groups": [{"name": "ETF", "widget_uuids": ["instance"]}]}}}

    def test_selector_and_public_prompt_do_not_forward_local_figures(self):
        for ticker in ("446770", "483320"):
            desk = self.create(ticker)
            self.params.update(fund_id=ticker)
            for name in ("엔비디아", "NVDA US", "nvda", "NVDA.XNAS", ""):
                self.params.update(issuer=name)
                study = desk.issuers(self.params)
                self.assertEqual(study["focus"]["code"], "NVDA US")
                html = desk.get("/finos/desk/overview", self.params)
                self.assertIn(study["ref"], html)
                raw = desk.get("/finos/desk/overview", dict(self.params, raw="true"))
                reply = research_agent.answer(desk, "codex", self.body())
                self.assertIn("13.56%p", reply)
                self.assertIn(study["ref"], reply)
                prompt = self.ask.call_args.args[1]
                self.assertIn("상향", prompt)
                self.assertIn("엔비디아", prompt)
                payload = json.loads(prompt.splitlines()[-1])
                self.assertEqual(payload["열"], ["종목", "공시 코드", "선택", "공시 비중(%)", "회계기", "EPS 변화",
                                                 "이전 자료일", "비교 자료일", "예상 PER", "원화 위험 기여 순위", "기여 방향"])
                observations = [dict(zip(payload["열"], row, strict=True)) for row in payload["종목별 관찰"]]
                selected, = [row for row in observations if row["선택"]]
                self.assertEqual([selected[k] for k in ("회계기", "이전 자료일", "비교 자료일")],
                                 ["FY2027", "2026-10-02", "2026-11-30"])
                for word in ("PRIVATE", "13.556", "https://", "audit", "snapshot", study["ref"]):
                    self.assertNotIn(word, prompt + str(raw))

    def test_missing_or_ambiguous_symbol_blocks_model_and_preserves_table(self):
        self.params["issuer"] = "다른 종목"
        html = self.desk.get("/finos/desk/overview", self.params)
        self.assertIn("특정할 수 없습니다", html)
        self.assertIn("엔비디아", html)
        self.assertNotIn("P8-", html)
        research_agent.answer(self.desk, "codex", self.body())
        self.ask.assert_not_called()

    def test_grouped_fund_needs_matching_display_time_and_widget(self):
        self.desk.displayed = displayed(self.params)
        self.params["fund_id"] = "469150"
        self.desk.get("/finos/desk/overview", dict(self.params, fund_id="483320", issuer="", raw="true"))
        reply = research_agent.answer(self.desk, "codex", self.body())
        self.assertIn("P8-483320-", reply)
        self.ask.reset_mock()
        body = self.body()
        widget = body["widgets"]["secondary"][0]
        widget["metadata"]["lastUpdated"] = 1000
        research_agent.answer(self.desk, "codex", body)
        widget["metadata"]["lastUpdated"] = 1540
        widget["uuid"] = "other"
        research_agent.answer(self.desk, "codex", body)
        widget["uuid"] = "instance"
        body["workspace_state"]["current_dashboard_info"]["groups"][0]["widget_uuids"] = "other-instance"
        research_agent.answer(self.desk, "codex", body)
        self.params["issuer"] = "원화현금"
        research_agent.answer(self.desk, "codex", self.body())
        self.ask.assert_not_called()

    def test_review_cannot_reuse_comparison_from_the_research_dashboard(self):
        self.desk.displayed = displayed(self.params)
        for other in ("review", None):
            body = self.body()
            body["workspace_state"]["current_dashboard_uuid"] = other
            self.assertIn("전략 연구", research_agent.answer(self.desk, "codex", body))
        self.ask.assert_not_called()

    def test_failed_visible_refresh_blocks_agent_until_a_screen_renders(self):
        guard = self.desk.displayed = displayed(self.params)
        route = "/finos/desk/overview"
        with patch.object(self.desk, "issuers", side_effect=ValueError("PRIVATE")):
            warning = self.desk.get(route, self.params)
        self.assertIn("조회 보류", warning)
        self.assertNotIn("PRIVATE", warning)
        # A late response or the raw data refresh must not confirm a selection.
        guard.record(self.params, 1700, 1800)
        self.desk.get(route, dict(self.params, raw="true"))
        reply = research_agent.answer(self.desk, "codex", self.body())
        self.assertIn("새로고침", reply)
        self.ask.assert_not_called()
        self.desk.get(route, self.params)
        self.assertIn("P8-483320-", research_agent.answer(self.desk, "codex", self.body()))
        self.ask.assert_called_once()

    def test_evidence_is_bound_to_input_versions_and_exact_member(self):
        ref = self.desk.issuers(self.params)["ref"]
        fields = {"title": "설계안", "investor_value": "위험 분산", "save_record": True, "study_ref": ref}
        route = "/tuna-farm/desk/ideas"
        saved = self.desk.submit("issuer", route, fields)
        self.assertTrue(saved["added"])
        self.file.write_text(json.dumps({"NVDA US": dict(ESTIMATE, eps=11)}))
        with self.assertRaises(ValueError):
            self.desk.submit("issuer", route, fields)
        stored = product_ideas.read(self.desk.idea_path, {"query": ref})["ideas"][0]["versions"][0]
        self.assertIn("20.00배", stored["study"])
        self.assertIn("NVDA", self.desk.get("/finos/desk/overview", self.params))
