"""Check the same projections the FINOS dashboard renders for both mandates."""

from test_fund_monitor import _ACTIVE, _PASSIVE
from test_research_sources import ResearchFixture

from tuna_farm import research_compare
from tuna_farm.research_desk import ResearchDesk, definitions
from tuna_farm.research_sources import ResearchSources


class ResearchViews(ResearchFixture):
    def setUp(self):
        super().setUp()
        self.desk = ResearchDesk(self.sources, self.path.parent, examples=True)

    def test_shared_widget_fields_and_forms_match_routes(self):
        apps = self.desk.get("/apps.json", {})
        widgets = self.desk.get("/widgets.json", {})
        self.assertEqual(len(widgets), 10)
        comparison = widgets["tuna_farm_desk_overview"]
        self.assertEqual(comparison["staleTime"], 1000)
        groups = {key: [wid for app in apps for g in app["groups"] if g["paramName"] == key for wid in g["widgetIds"]]
                  for key in ("fund_id", "stage")}
        for key in ("fund_id", "stage"):
            self.assertEqual(set(groups[key]), {wid for wid, spec in widgets.items()
                                                if any(p["paramName"] == key for p in spec["params"])})
        self.assertEqual(len(groups["fund_id"]), 7)
        self.assertEqual(len(groups["stage"]), 3)
        expected = set()
        for widget in widgets.values():
            for field in widget["params"]:
                if field["type"] == "form":
                    if field["paramName"] == "idea_form":
                        expected.add("/" + field["endpoint"])
                        self.assertNotIn("run_id", [i["paramName"] for i in field["inputParams"]])
                        continue
                    for k, info in self.desk.catalog.items():
                        for phase in info["runs"]:
                            path = field["endpoint"].format(fund_id=k, stage=phase)
                            expected.add("/" + path)
                    self.assertEqual(field["inputParams"][0]["paramName"], "run_id")
                    self.assertNotIn("owner", [i["paramName"] for i in field["inputParams"]])
        self.assertEqual(expected, self.desk.write_routes.keys())

    def test_finos_native_inputs_include_units_and_action_specific_guidance(self):
        widgets, _ = definitions({"469150": {"name": "ACE AI반도체TOP3+", "runs": {"monitor": "public"}}})

        def fields(tab, form=None):
            params = {p["paramName"]: p for p in widgets["tuna_farm_desk_" + tab]["params"]}
            return {p["paramName"]: p for p in params[form]["inputParams"]} if form else params

        overview = fields("overview")
        self.assertTrue(all(o["label"].endswith("%p") for o in overview["budget"]["options"]))
        self.assertEqual([o["label"] for o in overview["study_days"]["options"]], ["2주", "1개월", "3개월", "6개월"])
        self.assertEqual([o["label"] for o in overview["index_every"]["options"]], ["1주", "1개월"])
        idea = fields("ideas", "idea_form")
        self.assertEqual({p["label"] for p in idea.values() if "필수" in p["label"]},
                         {"아이디어 이름 · 필수", "투자자에게 줄 이점 · 필수"})
        self.assertIn("규칙 고정", idea["study_ref"]["label"])
        paper = fields("ideas", "paper_form")
        self.assertEqual([paper[k]["label"] for k in ("monthly", "target")], ["월 순유입액(억 원)", "목표 순자산(억 원)"])
        self.assertNotIn("쉼표", fields("followup")["review_form"]["description"])
        self.assertIn("전체 입력 자료", fields("decision", "decision_form")["source_refs"]["description"])
        self.assertIn("시간대", fields("history")["recorded_before"]["description"])

    def test_concentration_is_not_normalized_or_inferred_from_incomplete_sources(self):
        fund = self.sources.context(_PASSIVE, "monitor")["fund"]
        basket = [{"name": "<script>", "security_id": str(i), "weight": v}
                  for i, v in enumerate([.24, .3, .2, .31])]
        a = research_compare.project({**fund, "basket": basket, "basket_weight_total": 1.05,
                                      "stale": False, "review": {"notes": "internal"}})
        self.assertEqual(a["상위 3개 합계(%)"], 85)
        self.assertEqual(a["공시 합계(%)"], 105)
        self.assertEqual(a["1위 코드"], "3")
        self.assertNotIn("internal", str(a))
        b = {**a, "상위 3개 합계(%)": 73.28}
        html = research_compare.render([a, b], "light")
        self.assertNotIn("<script>", html)
        self.assertIn("11.72%p 높습니다", html)
        for changes in ({"기준일": "1990-01-01"}, {"갱신 실패": True}, {"상위 3개 합계(%)": None}):
            self.assertNotIn("%p", research_compare.render([a, {**b, **changes}], "light"))
        params = {"fund_id": _PASSIVE, "peer_id": _PASSIVE}
        self.assertIn("다른 ETF", self.desk.get("/finos/desk/overview", params))

    def test_fund_views_and_participation_are_reachable_from_their_dashboards(self):
        research, review = self.desk.get("/apps.json", {})
        widgets = self.desk.get("/widgets.json", {})

        def fields(app, tab):
            widget = widgets[app["tabs"][tab]["layout"][0]["i"]]
            return {field["paramName"]: field for field in widget["params"]}

        funds = fields(research, "funds")
        self.assertTrue({"view", "window", "page", "run_id"} <= funds.keys())
        self.assertEqual(funds["view"]["value"], "summary")
        for field, options in ((funds["view"], ("summary", "positions", "nav")),
                               (funds["window"], ("20", "60", "252", "all")),
                               (fields(review, "evidence")["participation"], ("base", "5", "10", "20"))):
            self.assertEqual([o["value"] for o in field["options"]], list(options))

        for ticker, other in ((_ACTIVE, _PASSIVE), (_PASSIVE, _ACTIVE)):
            for view, title in (("summary", "ACE ETF 상품 분석"), ("positions", "ACE 설정 바스켓"),
                                ("nav", "기준일별 내역")):
                with self.subTest(ticker=ticker, view=view):
                    params = {"fund_id": ticker, "view": view, "window": "all", "page": "1"}
                    html = self.desk.get("/finos/desk/funds", params)
                    self.assertIn(title, html)
                    self.assertIn(ticker, html)
                    self.assertEqual(other in html, view == "summary")
                    self.assertNotIn("SIM-", html)
                    self.assertNotIn("<script", html)
            html = self.desk.get("/finos/desk/evidence",
                                 {"fund_id": ticker, "stage": "post", "participation": "5"})
            self.assertIn("가정 참여율 5.00%", html)
            self.assertIn(ticker, html)
            self.assertNotIn(other, html)

    def test_invalid_view_controls_return_a_safe_html_warning(self):
        for slug, params in (("funds", {"view": "nav", "page": "0"}),
                             ("funds", {"view": "invalid"}),
                             ("evidence", {"stage": "post", "participation": "1"})):
            html = self.desk.get("/finos/desk/" + slug, params)
            self.assertIn("조회 보류", html)
            self.assertNotIn(self.snapshot["run_id"], html)

    def test_nav_controls_only_validate_on_nav_view(self):
        for params in ({"window": "invalid"}, {"page": "0"}):
            for view in ("summary", "positions", "nav"):
                with self.subTest(view=view, params=params):
                    query = {"fund_id": _PASSIVE, "view": view, **params}
                    page = self.desk.get("/finos/desk/funds", query)
                    self.assertEqual("조회 보류" in page, view == "nav")
                    if view == "nav":
                        with self.assertRaises(ValueError):
                            self.desk.get("/tuna-farm/desk/funds", query)
                    else:
                        self.assertIn(_PASSIVE, page)
                        self.assertIn("run_id", self.desk.get("/tuna-farm/desk/funds", query))

    def test_evidence_has_one_visible_header_and_one_warning_per_issue(self):
        from unittest.mock import patch

        params = {"fund_id": _PASSIVE, "stage": "monitor"}
        ctx = self.sources.context(_PASSIVE, "monitor")
        for fund_stale, history_stale, pinned in ((False, False, False), (True, False, False),
                                                 (False, True, True), (False, False, True)):
            with self.subTest(fund_stale=fund_stale, history_stale=history_stale, pinned=pinned):
                for row in (ctx["fund"], ctx["nav"]):
                    row.update(stale=fund_stale, history_stale=history_stale, pinned=pinned)
                with patch.object(self.sources, "context", return_value=ctx):
                    html = self.desk.get("/finos/desk/evidence", params)
                visible, _, panels = html.partition("<details")
                self.assertEqual(html.count("<h1>"), 1)
                self.assertIn(ctx["fund"]["snapshot_date"], visible)
                self.assertIn(ctx["fund"]["fund_name"], visible)
                self.assertIn(_PASSIVE, visible)
                self.assertEqual(visible.count("갱신 실패"), int(fund_stale or history_stale))
                self.assertEqual(visible.count("이전 공시 자료"), int(pinned))
                self.assertNotIn("갱신 실패", panels)
                self.assertNotIn("저장된 이전 실행", panels)
                self.assertIn("공개 자료 · 검토 대기 · 조회 기준", html)
                self.assertIn("ACE 설정 바스켓", panels)
                self.assertIn("기준일별 내역", panels)

    def test_recovery_guidance_matches_the_open_widget(self):
        for slug, params, help_text in (
            ("funds", {"view": "nav", "page": "0"}, "NAV 페이지"),
            ("evidence", {"stage": "post", "participation": "1"}, "참여율"),
            ("history", {"recorded_before": "PRIVATE"}, "시간대"),
            ("ideas", {"query": "PRIVATE" * 40}, "256자"),
        ):
            with self.subTest(slug=slug):
                page = self.desk.get("/finos/desk/" + slug, params)
                self.assertIn('role="alert"', page)
                self.assertIn(help_text, page)
                self.assertNotIn("PRIVATE", page)

    def test_history_keeps_selection_and_search_results_separate(self):
        route = "/finos/desk/history"
        page = self.desk.get(route, {"fund_id": _ACTIVE})
        self.assertIn('<details class="evidence" open>', page)
        self.assertIn("사후 결과", page)
        self.assertIn("계산 결과와 근거", page)
        empty = self.desk.get(route, {"fund_id": _ACTIVE, "query": "unmatched"})
        self.assertIn("검색 결과가 없습니다", empty)
        self.assertNotIn('class="card"', empty)

    def test_all_screens_preserve_selection_and_earlier_views(self):
        for theme in ("dark", "light"):
            for ticker in (_PASSIVE, _ACTIVE):
                for slug in ("overview", "evidence", "decision", "followup", "history"):
                    single = slug in ("overview", "history")
                    for phase in [None] if single else self.sources.available(ticker):
                        with self.subTest(theme=theme, ticker=ticker, slug=slug, phase=phase):
                            p = {"theme": theme, "fund_id": ticker}
                            if phase:
                                p["stage"] = phase
                            html = self.desk.get("/finos/desk/" + slug, p)
                            self.assertNotIn("조회 보류", html)
                            self.assertIn(ticker, html)
                            self.assertNotIn("None", html)
                            self.assertNotIn("<script", html)
                            if phase == "forecast":
                                self.assertNotIn("주문 수량을 모두 체결했다", html)
                                self.assertNotIn("-corrected", html)
                                self.assertNotIn("-post-input", html)
                            if phase == "monitor":
                                self.assertNotIn("SIM-", html)
                            if slug == "history":
                                self.assertIn("추적 차이" if ticker == _PASSIVE else "초과수익률", html)
                                self.assertIn("사후 결과", html)
                                self.assertIn("판단 당시 근거", html)

    def test_decision_text_cannot_add_markup(self):
        data = {"run_id": self.desk.catalog[_ACTIVE]["runs"]["monitor"], "save_record": True,
                "choice": "<script>alter()</script>", "finding": "A&B", "counterargument": "C",
                "hypothesis": "D", "next_check": "E"}
        self.desk.submit("author", "/tuna-farm/desk/" + _ACTIVE + "/monitor/decision", data)
        html = self.desk.get("/finos/desk/history", {"fund_id": _ACTIVE, "owner": "author"})
        self.assertNotIn("<script", html)
        self.assertIn("&lt;script&gt;alter()", html)
        self.assertIn("A&amp;B", html)

    def test_private_proposal_and_account_views(self):
        funds, replay = self.private(proposal=True)
        desk = ResearchDesk(ResearchSources(funds, replay, local=False), self.home.parent / "private")
        self.assertTrue(all(w["disableRetrievalForCopilot"] for w in desk.get("/widgets.json", {}).values()))
        self.assertFalse(desk.get("/apps.json", {})[0]["prompts"])
        with self.assertRaises(ValueError):
            desk.get("/finos/desk/overview", {"raw": "true"})
        self.assertIn(_ACTIVE, desk.get("/finos/desk/overview", {}))
        for view in ("summary", "positions", "nav"):
            html = desk.get("/finos/desk/funds", {"fund_id": _ACTIVE, "view": view})
            self.assertIn(_ACTIVE, html)
            self.assertNotIn(_PASSIVE, html)
            self.assertNotIn("모의 리밸런싱", html)
        for stage in ("proposal", "monitor"):
            for slug in ("evidence", "decision", "followup"):
                html = desk.get("/finos/desk/" + slug, {"fund_id": _ACTIVE, "stage": stage})
                self.assertNotIn("조회 보류", html)
                self.assertNotIn("모의 리밸런싱", html)
                self.assertIn(_ACTIVE, html)
                if stage == "proposal" and slug != "evidence":
                    self.assertIn("운용역 제안", html)
