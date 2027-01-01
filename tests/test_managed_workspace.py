"""The launched-fund views run entirely on temporary, synthetic registries."""

import sqlite3
from contextlib import closing
from unittest.mock import patch

from test_fund_monitor import _ACTIVE, _PASSIVE
from test_research_sources import ResearchFixture

from tuna_farm import issuer_research, lab_log
from tuna_farm import managed_workspace as views
from tuna_farm.ace_disclosure import _FUNDS
from tuna_farm.research_desk import ResearchDesk
from tuna_farm.research_sources import ResearchSources


class ManagedWorkspaceTests(ResearchFixture):
    def setUp(self):
        super().setUp()
        self.desk = ResearchDesk(self.sources, self.path.parent, history=self.history)

    def save(self, stage, action, owner="analyst", *, ticker=_ACTIVE, **values):
        fields = {"run_id": self.desk.catalog[ticker]["runs"][stage], "save_record": True, **values}
        return self.desk.submit(owner, f"/tuna-farm/desk/{ticker}/{stage}/{action}", fields)["id"]

    def decide(self, stage, ticker=_ACTIVE):
        return self.save(stage, "decision", ticker=ticker, choice="확인 전 보류", finding="Basket only <script>",
                         hypothesis="영업이익 감소", counterargument="일시적 비용", next_check="다음 분기 검토")

    def test_brief_uses_the_selected_fund_and_marks_missing_comparisons(self):
        self.decide("monitor")
        for ticker, question, count in [(_ACTIVE, "운용역의 목표", "1건"), (_PASSIVE, "표본 추출", "0건")]:
            page = views.brief(self.desk, {"fund_id": ticker, "theme": "light"})
            self.assertIn(f"Test {ticker}", page)
            self.assertIn(question, page)
            self.assertIn("변경 여부는 미확인", page)
            self.assertIn("2024-04-03", page)
            self.assertIn("모의 사례", page)
            self.assertIn(f'독립 검토 대기</small><strong class="warn">{count}', page)
            self.assertIn('class="tf light"', page)
            self.assertNotIn("영업이익 감소", page)
            self.assertEqual("다음 분기 검토" in page, ticker == _ACTIVE)

    def test_report_preserves_review_status_and_excludes_later_stages(self):
        decision = self.decide("forecast")
        self.save("announcement", "review", "reviewer", target_id=decision,
                  verdict="unresolved", comment="공고 확인 필요")
        self.save("post", "outcome", target_id=decision, comment="비용 대조 완료")
        before = self.path.read_bytes()
        for stage in self.desk.catalog[_ACTIVE]["runs"]:
            page = views.report(self.desk, {"fund_id": _ACTIVE, "stage": stage})
            self.assertIn("초안 · 검토 대기", page)
            self.assertIn(self.desk.catalog[_ACTIVE]["runs"][stage], page)
            self.assertNotIn("<script>", page)
            self.assertEqual("영업이익 감소" in page, stage != "monitor")
            self.assertEqual("공고 확인 필요" in page, stage not in ("forecast", "monitor"))
            self.assertEqual("비용 대조 완료" in page, stage == "post")
            if stage == "post":
                for text in ("독립 검토 · 미해결", "일시적 비용", "다음 분기 검토", "&lt;script&gt;", "사후 결과"):
                    self.assertIn(text, page)
        self.assertNotIn(decision, views.report(self.desk, {"fund_id": _PASSIVE, "stage": "post"}))
        self.assertEqual(before, self.path.read_bytes())

    def test_unavailable_issuer_data_preserves_original_basket_and_matching_notes(self):
        decision = self.decide("monitor")
        params = {"fund_id": _ACTIVE, "issuer": "Basket only"}
        with patch.object(self.desk, "with_study", True), \
                patch.object(self.desk, "issuers", side_effect=ValueError("missing file")):
            page = views.issuer(self.desk, params)
            self.assertIn("공시 설정 바스켓", page)
            self.assertIn("위험 기여도 산출 보류", page)
            self.assertIn(decision, page)
            self.assertNotIn("<script>", page)
            unmatched = views.issuer(self.desk, {**params, "issuer": "unknown"})
            self.assertIn("종목을 하나로 특정할 수 없습니다", unmatched)
            self.assertNotIn(decision, unmatched)
            self.assertNotIn(decision, views.issuer(self.desk, {**params, "fund_id": _PASSIVE}))

    def test_selected_issuer_uses_signed_risk_and_same_day_disclosures(self):
        fund = self.desk._select(_ACTIVE, "monitor")["fund"]
        # The real source validator requires a known pilot ISIN. Only the analysis fixture uses it.
        _, isin, strategy, *_ = _FUNDS[_ACTIVE]
        row = {"asset_type": "Stock", "identifier": "SEC.XKRX", "weight": .25, "currency": "KRW", "issue": "",
                   "close": 100, "krw_contribution": -.75, "krw_share": -5, "volatility": 30}
        other = dict(row, identifier="OTHER.XKRX", weight=.75, krw_contribution=15.75, krw_share=105)
        group = {"count": 2, "weight": 1, "n": 60, "volatility": 15, "residual": 0, "start": "2024-01-02", "end": "2024-04-03"}
        data = {"groups": {}, "combined": group, "total_weight": 1, "rows": {"BASKET": row, "OTHER": other}}
        fund["basket"].append({"security_id": "OTHER", "name": "Other"})
        with patch.dict(issuer_research.peer_study.IDEAS, {_ACTIVE: ()}), \
                patch.object(issuer_research.peer_study, "proposal", return_value={}), \
                patch.object(issuer_research.issuer_risk, "read", return_value=data):
            study = issuer_research.study(self.history, self.path.parent,
                                          {**fund, "isin": isin, "strategy": strategy}, 60, "BASKET")
        with patch.object(self.desk, "with_study", True), patch.object(self.desk, "issuers", return_value=study):
            page = views.issuer(self.desk, {"fund_id": _ACTIVE, "issuer": "BASKET", "study_days": "60"})
            for text in ("-0.75%p", "분석 범위와 제외 비중", "P8-", f"Test {_ACTIVE}", f"Test {_PASSIVE}"):
                self.assertIn(text, page)
            with self.assertRaises(ValueError):
                views.issuer(self.desk, {"fund_id": _ACTIVE, "issuer": "OTHER"})
            study["day"] = "2024-04-02"
            with self.assertRaises(ValueError):
                views.issuer(self.desk, {"fund_id": _ACTIVE, "issuer": "BASKET"})

    def test_private_proposal_has_no_index_event_or_public_pilot_fallback(self):
        src = ResearchSources(*self.private(proposal=True), local=False)
        desk = ResearchDesk(src, self.path.parent / "private-review", history=self.history)
        params = {"fund_id": _ACTIVE}
        with patch.object(desk, "issuers", side_effect=AssertionError), \
                patch.object(desk, "postlaunch", side_effect=AssertionError):
            page = views.issuer(desk, {**params, "issuer": "EQ"})
            self.assertIn("Test equity", page)
            self.assertNotIn("Basket only", page)
            self.assertIn("출시 가설과 실적 대조 보류", views.postlaunch(desk, params))
        page = views.report(desk, {**params, "stage": "proposal"})
        self.assertIn("운용역 제안", page)
        self.assertNotIn("발표 / 효력", page)
        self.assertNotIn("모의 사례", page)

    def test_postlaunch_rejects_mismatched_funds_and_disables_agent(self):
        params = {"fund_id": _PASSIVE, "theme": "light", "study_days": "60"}
        data = {"ticker": _PASSIVE, "day": "2024-04-03", "window": 60}
        with patch.object(self.desk, "with_study", True), patch.object(self.desk, "postlaunch", return_value=data), \
                patch.object(views.postlaunch_render, "render", return_value="launch") as render:
            self.assertEqual(views.postlaunch(self.desk, params), "launch")
            render.assert_called_once_with(data, "light", agent=False)
            data["ticker"] = _ACTIVE
            with self.assertRaises(ValueError):
                views.postlaunch(self.desk, params)
            render.assert_called_once()

    def test_no_raw_rows_unknown_selections_or_fundless_defaults(self):
        for fn in (views.brief, views.issuer, views.report, views.postlaunch):
            for params in ({"raw": "true"}, {"fund_id": "unknown"}, {"study_days": "17"}):
                with self.subTest(view=fn.__name__, params=params), self.assertRaises(ValueError):
                    fn(self.desk, params)
            with patch.object(self.desk, "catalog", {}):
                self.assertIn("등록된 출시 상품이 없습니다", fn(self.desk, {}))
        with self.assertRaises(ValueError):
            views.report(self.desk, {"fund_id": _PASSIVE, "stage": "proposal"})

    def test_explicit_team_report_versions_freeze_the_original_review_status(self):
        self.desk.personal = False
        self.desk.team_home = self.path.parent / "team"
        path = self.desk.team_home / "reports.sqlite"
        decision = self.decide("monitor")
        params = {"fund_id": _ACTIVE, "stage": "monitor"}
        form = views.report_form()
        self.assertEqual(form["endpoint"], "tuna-farm/desk/{fund_id}/{stage}/report")
        self.assertEqual([p["paramName"] for p in form["inputParams"]], ["run_id", "save_record"])
        run = self.desk.catalog[_ACTIVE]["runs"]["monitor"]
        data = {"run_id": run, "save_record": True}
        self.assertIn(run, views.report(self.desk, params))
        self.assertFalse(path.exists())
        original = views.save_report(self.desk, "analyst", _ACTIVE, "monitor", data)
        prior, = lab_log.history(path, "historical", run)
        self.assertTrue(prior["recorded_at"])
        self.assertTrue(original["added"])
        self.assertEqual(original["version"], 1)
        self.assertIn("독립 검토 0건", prior["html"])
        retry = views.save_report(self.desk, "analyst", _ACTIVE, "monitor", data)
        self.assertFalse(retry["added"])
        self.assertEqual(retry["id"], original["id"])
        self.save("monitor", "review", "reviewer", target_id=decision, verdict="revise", comment="보완 필요")
        updated = views.save_report(self.desk, "analyst", _ACTIVE, "monitor", data)
        self.assertTrue(updated["added"])
        self.assertEqual(updated["version"], 2)
        first, last = lab_log.history(path, "historical", run)
        self.assertEqual(first, prior)
        self.assertNotIn("보완 필요", first["html"])
        self.assertIn("보완 필요", last["html"])
        self.assertNotIn("1차 보고서 ID", last["html"])
        page = views.report(self.desk, params)
        for text in (original["id"], updated["id"], "2차 초안", "1차 초안", "수정 요청"):
            self.assertIn(text, page)
        self.assertNotIn(original["id"], views.report(self.desk, {**params, "stage": "post"}))
        self.assertNotIn(original["id"], views.report(self.desk, {**params, "fund_id": _PASSIVE}))
        self.desk.personal = True
        self.assertNotIn(original["id"], views.report(self.desk, params))

    def test_report_requires_team_confirmation_and_exact_selection(self):
        run = self.desk.catalog[_ACTIVE]["runs"]["forecast"]
        data = {"run_id": run, "save_record": True}
        self.desk.team_home = None
        self.desk.personal = False
        with self.assertRaises(ValueError):
            views.save_report(self.desk, "analyst", _ACTIVE, "forecast", data)
        self.desk.team_home = self.path.parent / "team"
        self.desk.personal = True
        with self.assertRaises(ValueError):
            views.save_report(self.desk, "analyst", _ACTIVE, "forecast", data)
        self.desk.personal = False
        for ticker, stage, fields in (
                (_PASSIVE, "forecast", data), (_ACTIVE, "post", data), (_ACTIVE, "forecast", {}),
                (_ACTIVE, "forecast", dict(data, save_record=False)), (_ACTIVE, "forecast", dict(data, html="injected"))):
            with self.assertRaises(ValueError):
                views.save_report(self.desk, "analyst", ticker, stage, fields)
        path = self.desk.team_home / "reports.sqlite"
        self.assertFalse(path.exists())
        views.save_report(self.desk, "analyst", _ACTIVE, "forecast", data)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE lab_events SET body=json_set(body,'$.html','<script>tamper</script>')")
        with self.assertRaises(ValueError):
            views.report(self.desk, {"fund_id": _ACTIVE, "stage": "forecast"})
