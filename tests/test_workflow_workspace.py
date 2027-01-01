"""Integration checks for the private FINOS workspace using only temporary fixtures."""
import json
import secrets
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlencode
from uuid import uuid4

from test_fund_monitor import _ACTIVE, _PASSIVE
from test_research_desk import _DECISION
from test_research_sources import ResearchFixture

from tuna_farm import (
    idea_inbox,
    journal,
    product_ideas,
    research_agent,
    theme_cases,
    workflow_workspace,
)
from tuna_farm.openbb import make_server
from tuna_farm.research_desk import ResearchDesk, _dashboard, _running
from tuna_farm.research_sources import ResearchSources
from tuna_farm.workflow_workspace import DEVELOP, MANAGE, WorkflowDesk

_ORIGIN = "http://localhost:3000"
_HTML, _API = "/finos/desk/", "/tuna-farm/desk/"
_PREFIX = "tuna_farm_desk_"
_FUND_VIEWS = ("fund_status", "creation_basket", "holdings_gap", "nav_performance")
_LIBRARY = (*_FUND_VIEWS, "theme_evidence", "feed_status")
_TASK = {"source_id": "task-one", "kind": "task", "작업유형": "리서치", "title": "합성 조사 목록",
         "url": "https://app.notion.com/p/task-one", "edited_at": "2025-05-02T15:00:00+09:00", "status": "완료"}
_THEME = {"source_id": "topic-one", "parent_id": "task-one", "kind": "theme", "title": "가상 전략 <초기안>",
          "url": "https://www.notion.so/topic-one", "edited_at": "2025-05-02T16:00:00+09:00", "next": "선정 규칙 확인"}
_IDEA = {"title": "가상 연구", "investor_value": "고객 편중 완화", "save_record": True}
_NOTE = {"question": "종목 중복 여부", "method": "분기말 비중 기준 v1", "finding": "두 지수의 차이",
         "challenge": "시점 차이", "next_check": "공시일 검토", "save_record": True}


class WorkflowIntegrationTest(ResearchFixture):
    def setUp(self):
        super().setUp()
        self.pilot = self.path.parent
        self.team = self.home.parent / "team"
        self.desk = self.restart()
        self.keys = {k: secrets.token_hex(24) for k in ("manager", "reviewer", "reader", "agent")}
        self.managers = {k: self.keys[k] for k in ("manager", "reviewer")}
        self.server = self.enterContext(make_server(self.desk, 0, keys=self.managers, origin=_ORIGIN,
                                                    reader_key=self.keys["reader"]))
        worker = Thread(target=self.server.serve_forever, args=(.01,), daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(self.server.shutdown)

    def restart(self):
        return WorkflowDesk(self.sources, self.pilot, self.team, history=self.history)

    def request(self, path, data=None, *, user="manager", status=200):
        headers = {"Origin": _ORIGIN, "Content-Type": "application/json"}
        if user:
            headers["X-API-KEY"] = self.keys[user]
        with closing(HTTPConnection(*self.server.server_address, timeout=10)) as client:
            body = json.dumps(data).encode() if data is not None else None
            client.request("POST" if body else "GET", path, body, headers)
            response = client.getresponse()
            text = response.read().decode()
            self.assertEqual(response.status, status, (path, text[:180]))
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertNotIn(self.team.parent.name, text)
            for token in self.keys.values():
                self.assertNotIn(token, text)
            if response.getheader("Content-Type").startswith("text/html"):
                return text
            return json.loads(text)

    def page(self, name, **params):
        return self.request(_HTML + name + "?" + urlencode(params))

    def ingest(self, *rows):
        return idea_inbox.ingest(self.desk.inbox_path, {"captured_at": "2025-05-05T06:00:00Z", "records": list(rows)})

    def test_running_workspace_and_saved_dashboard_links(self):
        port = self.server.server_port
        self.assertTrue(_running(port, _ORIGIN, workflow=True))
        self.assertFalse(_running(port, _ORIGIN, workflow=False))
        self.assertFalse(_running(port, "http://localhost:3001", workflow=True))
        self.pilot.mkdir(exist_ok=True)
        for app, bookmark in zip(self.request("/apps.json"), ("finos-app.id", "finos-review.id"), strict=True):
            uid = str(uuid4())
            (self.pilot / bookmark).write_text(uid, encoding="ascii")
            for tab in app["tabs"]:
                with self.subTest(tab=tab):
                    url = _dashboard(self.pilot, _ORIGIN, tab, workflow=True)
                    self.assertEqual(url, f"{_ORIGIN}/app/{uid}?tab={tab}")

    def test_dashboards_group_only_relevant_native_fields_and_register_all_forms(self):
        self.assertEqual(self.request("/")["scope"], "workspace")
        self.assertEqual(self.request("/agents.json"), {})
        dev, managed = self.request("/apps.json")
        self.assertEqual([dev["name"], managed["name"]], [DEVELOP, MANAGE])
        self.assertEqual(list(dev["tabs"]), ["inbox", "venture", "strategy", "validation", "incubation", "timing", "verdict",
                                              "compare", "knowledge", "filings"])
        self.assertEqual(list(managed["tabs"]), ["brief", "funds", "issuer", "evidence", "report", "postlaunch",
                                                  "compare_m", "knowledge_m", "filings_m"])
        widgets = self.request("/widgets.json")
        self.assertEqual({g["paramName"] for g in dev["groups"]}, {"idea_id", "version", "experiment_id"})
        group = next(g for g in dev["groups"] if g["paramName"] == "idea_id")
        self.assertEqual(group["name"], "테마 번호 또는 아이디어 ID")
        self.assertEqual(len(group["widgetIds"]), 6)
        for wid in group["widgetIds"]:
            self.assertEqual(widgets[wid]["params"][0]["label"], group["name"])
        inputs = next(p["inputParams"] for p in widgets["tuna_farm_desk_inbox"]["params"] if p["type"] == "form")
        self.assertEqual([f["label"] for f in inputs[2:7]],
                         ["시장·시점", "투자자와 사용 목적", "기업·기초자산", "기존 상품과 개선점", "ETF 구성 원리"])
        forms = [f["endpoint"] for f in widgets["tuna_farm_desk_verdict"]["params"] if f["type"] == "form"]
        self.assertEqual(forms, ["tuna-farm/desk/score", "tuna-farm/desk/verdict"])
        self.assertEqual({g["paramName"] for g in managed["groups"]}, {"fund_id", "stage"})
        forms = set()
        seen = []
        for app in (dev, managed):
            self.assertFalse(app["prompts"])
            ids = [w["i"] for tab in app["tabs"].values() for w in tab["layout"]]
            seen.extend(ids)
            for g in app["groups"]:
                members = [wid for wid in ids if any(f["paramName"] == g["paramName"]
                                                     for f in widgets[wid]["params"])]
                self.assertCountEqual(g["widgetIds"], members)
            for wid in ids:
                widget = widgets[wid]
                self.assertEqual(widget["category"], app["name"])
                self.assertTrue(widget["disableRetrievalForCopilot"])
                self.assertFalse(widget["exportable"])
                self.assertFalse(widget.get("raw"))
                self.assertIn("/" + widget["endpoint"], self.desk.read_routes)
                for field in widget["params"]:
                    if app is dev:
                        self.assertNotIn(field["paramName"], ("fund_id", "stage", "peer_id"))
                    if field["type"] != "form":
                        continue
                    inputs = {f["paramName"]: f for f in field["inputParams"]}
                    self.assertNotIn("owner", inputs)
                    self.assertTrue(inputs["save_record"]["value"])
                    for ticker, cfg in self.desk.catalog.items():
                        for stage in cfg["runs"]:
                            forms.add("/" + field["endpoint"].format(fund_id=ticker, stage=stage))
        self.assertEqual((len(seen), len(set(seen)), len(widgets)), (26, 26, 32))
        self.assertEqual(set(widgets) - set(seen), {_PREFIX + slug for slug in _LIBRARY})
        self.assertEqual({"/" + w["endpoint"] for w in widgets.values()},
                         self.desk.read_routes - self.desk.reader_routes - self.desk.discovery.keys())
        self.assertSetEqual(forms, set(self.desk.write_routes))
        self.assertNotIn(_API + "paper", forms)

    def test_widget_theme_changes_presentation_only_including_held_requests(self):
        for slug, params in (("strategy", {}), ("brief", {"fund_id": _ACTIVE}),
                             ("nav_performance", {"fund_id": _PASSIVE}), ("funds", {"fund_id": "unknown"})):
            with self.subTest(widget=slug):
                dark = self.page(slug, theme="dark", **params)
                light = self.page(slug, theme="light", **params)
                self.assertEqual(light, dark.replace('class="tf"', 'class="tf light"', 1))
                self.assertIn('class="tf light"', light)
                self.assertEqual("조회 보류" in light, slug == "funds")
                self.assertNotIn("<script", dark)
                self.assertNotIn("@import", dark)

    def test_timing_and_venture_are_private_and_read_only(self):
        for slug in ("timing", "venture"):
            for who in (None, "agent"):
                self.request(_HTML + slug, user=who, status=401)
            self.request(_HTML + slug, user="reader", status=403)
            self.request(_HTML + slug, {"save_record": True}, status=405)
            self.request(_API + slug, status=404)
        self.assertIn("조회 보류", self.page("timing", timing_symbol="QQQ/XLK"))
        with patch("tuna_farm.timing_data.load_panel", side_effect=ValueError("private source")):
            missing = self.page("timing")
            self.assertIn("조회 보류", missing)
            self.assertNotIn("private source", missing)
        self.ingest(_TASK, {**_THEME, "title": "후기 투자 · 가상 로봇 <script>"})
        hits = self.page("venture", vc_query="로봇")
        self.assertIn("후기 투자 · 가상 로봇 &lt;script&gt;", hits)
        self.assertNotIn("<script>", hits)
        self.assertNotIn(_TASK["title"], hits)
        self.assertNotIn("가상 로봇", self.page("venture", vc_query="없는 기업"))
        self.assertFalse(self.desk.idea_path.exists())

    def test_library_is_unplaced_read_only_and_uses_existing_selectors(self):
        widgets = self.request("/widgets.json")
        fields = {p["paramName"]: p for slug in ("funds", "strategy")
                  for p in widgets[_PREFIX + slug]["params"] if p["type"] != "form"}
        for slug in _LIBRARY:
            with self.subTest(slug=slug):
                wid = _PREFIX + slug
                view = widgets[wid]
                self.assertEqual(view["category"], "Tuna Farm · 위젯 라이브러리")
                self.assertEqual(view["type"], "html")
                self.assertFalse(view["exportable"] or view.get("raw"))
                self.assertTrue(view["disableRetrievalForCopilot"])
                path = _HTML + slug
                self.assertEqual("/" + view["endpoint"], path)
                keys = ["fund_id", "run_id"] if slug in _FUND_VIEWS else []
                if slug == "nav_performance":
                    keys += ["window", "page"]
                if slug == "theme_evidence":
                    keys = ["idea_id", "version"]
                self.assertEqual(view["params"], [fields[k] for k in keys])
                page = self.page(slug, **{k: fields[k]["value"] for k in keys}, theme="light")
                self.assertIn('class="tf light"', page)
                self.assertNotIn("<form", page)
                self.assertNotIn("<script", page)
                self.assertIn("조회 보류", self.page(slug, view="positions"))
                self.request(path, user=None, status=401)
                self.request(path, user="agent", status=401)
                self.request(path, user="reader", status=403)
                self.request(path + "?raw=true", status=400)
                self.request(path, {"save_record": True}, status=405)
                self.request(_API + slug, status=404)
        self.assertFalse(self.desk.idea_path.exists())

    def test_replacing_a_default_placement_only_changes_that_apps_layout_and_group(self):
        old = self.request("/widgets.json")
        dev, managed = self.request("/apps.json")
        with patch.dict(workflow_workspace._EXISTING, {"funds": ("holdings_gap", "creation_basket")}):
            widgets, apps = workflow_workspace.dashboards(self.desk.catalog, True)
        self.assertEqual(widgets, old)
        self.assertEqual(dev, apps[0])
        self.assertNotEqual(managed["tabs"]["funds"], apps[1]["tabs"]["funds"])
        etf, stage = apps[1]["groups"]
        self.assertEqual(stage, managed["groups"][1])
        self.assertNotIn(_PREFIX + "funds", etf["widgetIds"])
        self.assertIn(_PREFIX + "holdings_gap", etf["widgetIds"])
        self.assertIn(_PREFIX + "creation_basket", etf["widgetIds"])

    def test_library_fund_views_are_pinned_and_do_not_mix_baskets_and_holdings(self):
        registered = self.snapshot["run_id"]
        other = self.build()["run_id"]
        self.assertNotEqual(registered, other)
        for fund in (_ACTIVE, _PASSIVE):
            for slug in _FUND_VIEWS:
                with self.subTest(slug=slug, fund=fund):
                    page = self.page(slug, fund_id=fund)
                    self.assertIn(registered, page)
                    self.assertNotIn(other, page)
                    self.assertIn("Test " + fund, page)
                    self.assertIn(self.snapshot["funds"][fund]["snapshot_date"], page)
                    self.assertIn(other, self.page(slug, fund_id=fund, run_id=other))
                    self.assertIn("조회 보류", self.page(slug, fund_id="unknown"))
                    self.assertIn("조회 보류", self.page(slug, fund_id=fund, run_id="invalid"))
                    if slug in ("fund_status", "nav_performance"):
                        old = "summary" if slug == "fund_status" else "nav"
                        self.assertEqual(page, self.page("funds", fund_id=fund, view=old))
                    if slug == "creation_basket":
                        self.assertIn("Basket only", page)
                        self.assertNotIn("보유 비중 대조 보류", page)
                    if slug == "holdings_gap":
                        self.assertIn("보유 비중 대조 보류", page)
                        self.assertNotIn("Basket only", page)
        self.assertIn("조회 보류", self.page("creation_basket", window="20"))
        self.assertIn("조회 보류", self.page("nav_performance", page="0"))
        self.assertEqual(self.page("nav_performance", fund_id=_ACTIVE, window="all", page="1"),
                         self.page("funds", fund_id=_ACTIVE, view="nav", window="all", page="1"))
        self.assertIn(registered, self.page("funds", fund_id=_ACTIVE, view="positions"))

    def test_http_credentials_and_disallowed_raw_routes(self):
        self.assertEqual(self.request("/tuna-farm/funds/summary", user="reader"),
                         self.request("/tuna-farm/funds/summary"))
        for route in self.desk.read_routes - self.desk.reader_routes:
            self.request(route, user="reader", status=403)
        for route in self.desk.write_routes:
            self.request(route, _IDEA, user="reader", status=403)
        for user in ("agent", None):
            self.request(_HTML + "inbox", user=user, status=401)
            self.request(_API + "ideas", _IDEA, user=user, status=401)
        for tab in ("inbox", "venture", "strategy", "validation", "incubation", "timing", "verdict", "report", "knowledge", "peers", "filings"):
            self.request(_HTML + tab + "?raw=true", status=400)
        self.request(_HTML + "overview?raw=true", status=404)
        self.request(_API + "history", status=404)
        self.request(_API + "paper", _IDEA, status=405)
        self.request(_HTML + "strategy", _IDEA, status=405)
        self.request(_API + "ideas", {**_IDEA, "owner": "other"}, status=400)
        self.assertFalse(self.desk.idea_path.exists())

    def test_filing_search_is_manager_only_and_escapes_local_content(self):
        path = _HTML + "filings"
        for who in (None, "agent"):
            self.request(path, user=who, status=401)
        self.request(path, user="reader", status=403)
        self.request(_API + "filings", status=404)
        self.request(path, {"save_record": True}, status=405)
        widgets = self.request("/widgets.json")
        for tab in ("filings", "filings_m"):
            widget = widgets["tuna_farm_desk_" + tab]
            self.assertEqual("/" + widget["endpoint"], path)
            self.assertEqual(len(widget["params"]), 10)
            self.assertEqual({p["paramName"]: p["value"] for p in widget["params"][-2:]},
                             {"filing_mode": "retrospective", "filing_scope": "body"})
            self.assertTrue(all(p["paramName"].startswith("filing_") for p in widget["params"]))
        hit = {"facts": [{"issuer_id": "001", "issuer_name": "공개 기업", "symbol": "012345", "regulator": "DART",
                             "filed": "2026-03-04", "form": "사업보고서", "accession": "20260304000001",
                             "metric": "operating_income", "amount": "-1234", "unit": "KRW", "period_kind": "annual",
                             "period_start": "2025-01-01", "period_end": "2025-12-31",
                             "fact_url": "https://dart.fss.or.kr/report/viewer.do?rcpNo=20260304000001"}],
               "title": "사업 현황", "excerpt": "<script>예시</script>", "url": "javascript:alert(1)",
               "insight": {"summary": "<b>요약</b>", "review": "확인 필요", "source": "공시", "anomaly": "검토", "method": "로컬"}}
        result = {"release": "test-version", "basis": "제출일 기준", "matches": [hit]}
        with patch("tuna_farm.filing_search._search", return_value=result) as query:
            self.assertIn("검색어", self.page("filings"))
            for bad in ({"query":"팀 기록"}, {"filing_minimum":"NaN"}, {"filing_period":"annual"},
                        {"filing_symbol":"--agent"}, {"filing_through":"2025-02-29"}):
                self.assertIn("조회 보류", self.page("filings", filing_text="사업", **bad))
            query.assert_not_called()
            args = {"filing_text": "사업", "filing_symbol": "012345", "filing_metric": "operating_income",
                        "filing_period": "annual", "filing_through": "2026-03-04", "filing_minimum": "-1,234"}
            html = self.page("filings", **args)
            for text in ("공개 기업", "-1,234", "KRW", "2025-12-31", "2026-03-04", "요약 초안",
                         "검토 대기", "&lt;b&gt;요약", "공시", "수치 근거", "test-version"):
                self.assertIn(text, html)
            self.assertNotIn("javascript:", html)
            self.assertNotIn("<script>", html)
            self.assertEqual(query.call_args.args[0]["minimum"], "-1234")
            self.assertIn("조회 보류", self.page("filings", **dict(args, filing_minimum="-1233")))
            hit["facts"][0].update(metric=None, amount=None)
            hit.pop("insight")
            self.assertIn("공개 기업", self.page("filings", filing_symbol="012345"))
            self.assertNotIn("요약 초안", self.page("filings", filing_symbol="012345"))
            result["matches"] = []
            self.assertIn("찾지 못했습니다", self.page("filings", filing_text="없는 검색어"))
            query.side_effect = TimeoutError("private log")
            page = self.page("filings", filing_text="사업")
            self.assertIn("조회 보류", page)
            self.assertNotIn("private log", page)

    def test_public_fund_sources_do_not_enable_personal_agent(self):
        self.assertFalse(self.desk.personal)
        body = {"messages": [{"role": "human", "content": "계정 상태"}]}
        with patch.object(research_agent.accounts, "status") as status, self.assertRaises(ValueError):
            research_agent.answer(self.desk, "codex", body)
        status.assert_not_called()
        with self.assertRaises(ValueError):
            self.enterContext(research_agent.make_agent_server(self.desk, self.keys["agent"], port=0))

    def test_empty_and_fundless_workspaces_never_need_a_sample_idea(self):
        for slug in ("strategy", "validation", "incubation", "verdict"):
            self.assertIn("아이디어 발굴", self.page(slug))
            self.assertIn("조회 보류", self.page(slug, fund_id=_ACTIVE))
        self.assertFalse(self.desk.idea_path.exists())
        pilot = ResearchDesk(self.sources, self.pilot, history=self.history)
        old = product_ideas.submit(pilot.idea_path, "writer", _IDEA)
        empty = WorkflowDesk(None, self.pilot, self.home.parent / "ideas-only", history=self.history)
        self.assertFalse(empty.catalog)
        widgets = empty.get("/widgets.json", {})
        self.assertEqual(len(widgets), 17)
        for slug in _FUND_VIEWS:
            self.assertNotIn(_PREFIX + slug, widgets)
            with self.assertRaises(LookupError):
                empty.get(_HTML + slug, {})
        for slug in ("theme_evidence", "feed_status"):
            self.assertIn(_PREFIX + slug, widgets)
            self.assertIn("<html", empty.get(_HTML + slug, {}))
        self.assertFalse(empty.idea_path.exists())
        self.assertNotIn(old["idea_id"], empty.get(_HTML + "knowledge", {}))
        result = empty.submit("manager", _API + "ideas", _IDEA)
        self.assertIn(_IDEA["title"], empty.get(_HTML + "strategy", {"idea_id": result["idea_id"]}))
        for slug in ("brief", "knowledge", "peers", "inbox", "patterns"):
            self.assertIn("<html", empty.get(_HTML + slug, {}))
        self.assertFalse(any("monitor" in route for route in empty.write_routes))

    def test_private_holdings_and_proposal_do_not_inherit_public_pilot(self):
        pilot = ResearchDesk(self.sources, self.pilot, history=self.history)
        old = product_ideas.submit(pilot.idea_path, "writer", _IDEA)
        home, replay = self.private(proposal=True)
        desk = WorkflowDesk(ResearchSources(home, replay, local=False), self.pilot, self.home.parent / "account-team",
                            history=self.history)
        self.assertFalse(desk.reader_routes)
        self.assertNotIn(old["idea_id"], desk.get(_HTML + "knowledge", {}))
        with self.assertRaises(ValueError):
            self.enterContext(make_server(desk, 0, keys=self.managers, reader_key=self.keys["reader"], origin=_ORIGIN))
        self.assertEqual(list(desk.catalog), [_ACTIVE])
        for slug in _FUND_VIEWS:
            view = desk.get("/widgets.json", {})[_PREFIX + slug]
            self.assertNotIn("run_id", {p["paramName"] for p in view["params"]})
            self.assertIn("조회 보류", desk.get(_HTML + slug, {"run_id": self.snapshot["run_id"]}))
        holdings = desk.get(_HTML + "holdings_gap", {"fund_id": _ACTIVE})
        basket = desk.get(_HTML + "creation_basket", {"fund_id": _ACTIVE})
        self.assertIn("Test equity", holdings)
        self.assertNotIn("Basket only", holdings)
        self.assertIn("Basket only", basket)
        self.assertNotIn("Test equity", basket)
        self.assertNotIn("운용역 근거", basket)
        self.assertNotIn("회계 잔고", basket)
        self.assertNotIn("목표 − 현재", holdings)
        selected = desk.sources.fund_view(_ACTIVE, "positions")
        for row in selected["review"]["positions"]["rows"]:
            target = .85 if row["security_id"] == "EQ" else .15
            row.update(target_weight=target, target_gap=target-row["fund_weight"])
        with patch.object(desk.sources, "fund_view", return_value=selected):
            targeted = desk.get(_HTML + "holdings_gap", {"fund_id": _ACTIVE})
            self.assertIn("목표 − 현재 (%p)", targeted)
            self.assertIn("-5.000", targeted)
            self.assertIn("+5.000", targeted)
            self.assertIn("-10.000", targeted)
        runs = desk.catalog[_ACTIVE]["runs"]
        self.assertEqual(set(runs), {"monitor", "proposal"})
        self.assertNotEqual(runs["monitor"], runs["proposal"])
        issuer = desk.get(_HTML + "issuer", {"fund_id": _ACTIVE, "issuer": "EQ"})
        self.assertIn("Test equity", issuer)
        self.assertNotIn("Basket only", issuer)
        page = desk.get(_HTML + "report", {"fund_id": _ACTIVE, "stage": "proposal"})
        self.assertIn(runs["proposal"], page)
        route = _API + _ACTIVE + "/proposal/decision"
        with self.assertRaises(ValueError):
            desk.submit("manager", route, {**_DECISION, "run_id": runs["monitor"]})
        saved = desk.submit("manager", route, {**_DECISION, "run_id": runs["proposal"]})
        self.assertIn(saved["id"], desk.get(_HTML + "knowledge", {}))

    def test_notion_revisions_and_stale_citations_over_http(self):
        excluded = {**_TASK, "source_id": "ignore", "작업유형": "기타", "title": "업무 외 자료"}
        self.assertEqual(self.ingest(_TASK, _THEME, excluded)["added"], 2)
        self.assertEqual(self.ingest(_TASK, _THEME)["unchanged"], 2)
        page = self.page("inbox", kind="theme")
        self.assertIn("가상 전략 &lt;초기안&gt;", page)
        self.assertNotIn(_TASK["title"], page)
        self.assertNotIn(excluded["title"], self.page("inbox"))
        version = idea_inbox.select(self.desk.inbox_path, _THEME["source_id"])["version"]
        ref = "N-" + version[:10]
        self.assertIn(ref, page)
        data = {**_IDEA, "title": "", "source_ref": ref, "brand": "ACE 상품군과의 중복 조사"}
        first = self.request(_API + "ideas", data)
        self.assertFalse(self.request(_API + "ideas", data)["added"])
        key = first["idea_id"]
        self.ingest(_TASK, {**_THEME, "edited_at": "2025-05-03T11:00:00Z", "title": "수정한 원문"})
        self.request(_API + "ideas", data, status=400)
        self.assertIn("수정한 원문", self.page("inbox", query="수정한 원문"))
        revision = self.request(_API + "ideas", {**_IDEA, "idea_id": key, "title": "재검토안"})
        self.assertEqual(revision["version"], 2)
        initial = self.page("strategy", idea_id=key, version="1")
        for token in (_THEME["url"], "가상 전략 &lt;초기안&gt;", version, data["brand"]):
            self.assertIn(token, initial)
        self.assertNotIn("수정한 원문", initial)
        self.assertIn("재검토안", self.page("strategy", idea_id=key))
        self.assertIn("조회 보류", self.page("verdict", idea_id=key, version=3))
        self.assertIn("조회 보류", self.page("validation", idea_id=key, version=1, experiment_id="unknown"))
        review = {"idea_id": key, "version": 1, "verdict": "hold", "rationale": "독립 검토 근거",
                  "next_check": "판매사 확인", "save_record": True}
        self.request(_API + "verdict", {**review, "version": 3}, status=400)
        saved = self.request(_API + "verdict", review, user="reviewer")
        self.assertIn(saved["id"], self.page("knowledge", query="독립 검토 근거"))
        self.assertIn("독립 검토 근거", self.page("verdict", idea_id=key, version=1))
        self.assertNotIn("독립 검토 근거", self.page("verdict", idea_id=key, version=2))

    def test_theme_previews_and_explicit_copy_through_the_five_existing_tabs(self):
        self.ingest(_TASK, _THEME)
        source = idea_inbox.select(self.desk.inbox_path, _THEME["source_id"])
        proposal = {"title": "초안 제목", "market": "시점 <근거>", "assets": "사업 구분", "investor_value": "원래 용도",
                    "reference": "타사 상품", "rule": "구성 원리", "counterargument": "반례",
                    "demand": "수요 확인", "next_check": "추가 검토", "brand": "ACE 중복 확인"}
        ref = "T01-abc12345"
        guide = idea_inbox.select(self.desk.inbox_path, _TASK["source_id"])
        case = {"code": "T01", "source": source, "proposal": proposal}
        batch = {"id": "abc12345" * 8, "guide": guide, "cases": [case]}
        with (patch.object(theme_cases, "_batch", return_value=batch),
              patch.object(theme_cases, "draft", wraps=theme_cases.draft) as draft,
              patch.object(theme_cases, "overview") as overview, patch.object(theme_cases, "selected") as selected):
            overview.side_effect = lambda desk, slug: "<p>목록 " + slug + "</p>"
            selected.side_effect = lambda desk, slug, params: (
                "<html>미리보기 " + slug + "</html>" if params["idea_id"] == "T01" else None)
            for slug in ("inbox", "strategy", "validation", "incubation", "verdict"):
                self.assertIn("목록 " + slug, self.page(slug))
                self.assertEqual(self.page(slug, idea_id="T01"), "<html>미리보기 " + slug + "</html>")
            self.assertFalse(self.desk.idea_path.exists())
            data = {"source_ref": ref, "title": "", "investor_value": "직접 입력한 목적", "market": " ",
                    "assets": "수정한 기업", "save_record": True}
            self.request(_API + "ideas", {**data, "idea_id": "existing"}, status=400)
            self.request(_API + "ideas", {**data, "save_record": False}, status=400)
            draft.assert_not_called()
            self.request(_API + "ideas", {**data, "source_ref": "T01-00000000"}, status=400)
            with patch.dict(proposal, reference="ACE 비허용"):
                self.request(_API + "ideas", data, status=400)
            self.assertFalse(self.desk.idea_path.exists())
            result = self.request(_API + "ideas", data)
            draft.assert_called_with(self.desk, ref)
            self.assertFalse(self.request(_API + "ideas", data)["added"])
            self.ingest(_TASK, {**_THEME, "edited_at": "2025-05-03T12:00:00Z", "title": "원문 변경"})
            self.request(_API + "ideas", data, status=400)
            key = result["idea_id"]
            self.assertTrue(key.startswith("idea-"))
            for slug in ("inbox", "strategy", "verdict"):
                html = self.page(slug, idea_id=key)
                for text in ("초안 제목", "직접 입력한 목적", "시점 &lt;근거&gt;", "수정한 기업", "ACE 중복 확인",
                             "타사 상품", "반례", "수요 확인", "추가 검토", source["version"], ref):
                    self.assertIn(text, html)
                for text in ("원래 용도", "사업 구분", "<근거>"):
                    self.assertNotIn(text, html)
            self.assertIn("등록된 실험이 없습니다", self.page("validation", idea_id=key))
            for db in ("development_reviews.sqlite", "development_lab.sqlite", "proposal_scores.sqlite"):
                self.assertFalse((self.team / db).exists())

    def test_team_outline_revisions_and_independent_score_over_http(self):
        draft = {**_IDEA, "market": "시장 관찰", "assets": "기업 단서"}
        with self.assertRaises(ValueError):
            product_ideas.submit(self.pilot / "ideas.sqlite", "author", draft)
        result = self.request(_API + "ideas", draft)
        key = result["idea_id"]
        public = product_ideas.read(self.desk.idea_path, {})["ideas"][0]["versions"][0]
        self.assertNotIn("market", public)
        self.assertNotIn("assets", public)
        self.assertIn(key, self.page("inbox", query="기업 단서"))
        self.assertIn(key, self.page("knowledge", query="시장 관찰"))
        score = {"idea_id": key, "version": "1", "market": "3", "investor": "4", "assets": "4",
                 "difference": "3", "construction": "4", "rationale": "개선점 대조", "contrary": "집중 위험",
                 "missing": "이전 기록", "next_check": "시점 재검토", "handoff_owner": "자료 담당",
                 "effort": "하루", "save_record": True}
        self.request(_API + "score", score, status=400)
        self.request(_API + "score", {**score, "idea_id": "T01"}, user="reviewer", status=400)
        self.request(_API + "score", {**score, "owner": "other"}, user="reviewer", status=400)
        saved = self.request(_API + "score", score, user="reviewer")
        self.assertFalse(self.request(_API + "score", score, user="reviewer")["added"])
        html = self.page("verdict", idea_id=key)
        for text in ("평가자 1명", "개선점 대조", "자료 담당", "하루", saved["id"]):
            self.assertIn(text, html)
        self.assertNotIn(saved["id"], self.page("strategy", idea_id=key))
        second = self.request(_API + "ideas", {**_IDEA, "idea_id": key})
        self.assertEqual(second["version"], 2)
        self.assertNotIn(saved["id"], self.page("verdict", idea_id=key))
        self.assertIn("1차에서 달라진 항목", self.page("strategy", idea_id=key))
        self.assertIn(saved["id"], self.page("verdict", idea_id=key, version=1))
        self.assertFalse((self.team / "development_reviews.sqlite").exists())

    def test_documented_synthetic_study_and_freeze_via_native_form_endpoints(self):
        doc = Path(__file__).resolve().parents[1] / "docs" / "development-lab.md"
        source = doc.read_text(encoding="utf-8").split("```json", 1)[1].split("```", 1)[0]
        folder = self.team / "study_inputs"
        folder.mkdir()
        (folder / "training.json").write_text(source, encoding="utf-8")
        draft = {**_IDEA, "reference": "타사 분산형", "rule": "동일 비중", "counterargument": "비용 증가 시 기각",
                 "next_check": "규칙별 비용 검토"}
        key = self.request(_API + "ideas", draft)["idea_id"]
        selection = {"idea_id": key, "version": "1", "experiment_id": "trial-01"}
        study = {**selection, "source": "training", "save_record": True}
        self.request(_API + "study", {**study, "source": "unavailable"}, status=400)
        self.request(_API + "study", study)
        validation = self.page("validation", **selection)
        for token in ("합성 자료", "test-one", "sample-parent", "sample-peer"):
            self.assertIn(token, validation)
        freeze = {**selection, "method_id": "test-one", "operation": "freeze", "reason": "비용 검토", "save_record": True}
        self.request(_API + "method", freeze, user="reviewer", status=400)
        self.request(_API + "method", freeze)
        self.assertIn("미사용 구간 검증", self.page("incubation", **selection))
        self.assertIn("출시 시점 판단을 보류", self.page("verdict", **selection))
        self.request(_API + "ideas", {**draft, "idea_id": key, "rule": "규모 비중"})
        self.assertIn("조회 보류", self.page("validation", **{**selection, "version": "2"}))
        self.assertIn("test-one", self.restart().get(_HTML + "incubation", selection))

    def test_cross_desk_notes_and_external_only_comparison(self):
        page = self.page("peers", peer="390390,SMH")
        for label in ("KODEX 미국반도체", "반에크 반도체 ETF", "KRW", "USD"):
            self.assertIn(label, page)
        self.assertNotIn("ACE ", page)
        for name in ("ACE 미국", _ACTIVE, "KINDEX"):
            self.request(_API + "ideas", {**_IDEA, "reference": name}, status=400)
        self.assertFalse(self.desk.idea_path.exists())
        self.request(_API + "note", {**_NOTE, "cites": "other"}, status=400)
        ref = self.request(_API + "note", _NOTE)["id"]
        self.assertFalse(self.request(_API + "note", _NOTE)["added"])
        reply = {**_NOTE, "question": "후속 검증", "cites": ref}
        self.request(_API + "note", reply, user="reviewer")
        page = self.page("knowledge", query=ref)
        for phrase in ("후속 검증", _NOTE["question"], ref, "reviewer", _NOTE["method"]):
            self.assertIn(phrase, page)
        self.assertNotIn("후속 검증", self.page("knowledge", query="없는 검색어"))

    def test_management_selection_report_and_followups_stay_with_one_case(self):
        for ticker in (_ACTIVE, _PASSIVE):
            brief = self.page("brief", fund_id=ticker)
            self.assertIn("변경 브리핑", brief)
            self.assertIn(self.desk.catalog[ticker]["runs"]["monitor"], brief)
            issuer = self.page("issuer", fund_id=ticker, issuer="BASKET")
            self.assertIn(ticker, issuer)
            self.assertIn("Basket only", issuer)
            self.assertIn("종목을 하나로 특정", self.page("issuer", fund_id=ticker, issuer="missing"))
        run = self.desk.catalog[_ACTIVE]["runs"]["monitor"]
        route = _API + _ACTIVE + "/monitor/"
        data = {"run_id": run, "save_record": True}
        for other in (_API + _PASSIVE + "/monitor/", _API + _ACTIVE + "/post/"):
            self.request(other + "report", data, status=400)
            self.request(other + "decision", {**_DECISION, **data}, status=400)
        self.request(route + "report", {**data, "html": "tampered"}, status=400)
        before = self.request(route + "report", data)
        self.assertFalse(self.request(route + "report", data)["added"])
        decision = self.request(route + "decision", {**_DECISION, **data})
        self.assertIn(decision["id"], self.page("knowledge", query=_DECISION["choice"]))
        review = {**data, "target_id": decision["id"], "verdict": "unresolved", "comment": "현금 자료 대기"}
        self.request(route + "review", review, status=400)
        self.request(route + "review", review, user="reviewer")
        after = self.request(route + "report", data)
        self.assertEqual(after["version"], 2)
        report = self.page("report", fund_id=_ACTIVE, stage="monitor")
        for text in (before["id"], after["id"], review["comment"], run):
            self.assertIn(text, report)
        self.assertNotIn(after["id"], self.page("report", fund_id=_PASSIVE, stage="monitor"))
        self.assertNotIn(after["id"], self.page("report", fund_id=_ACTIVE, stage="post"))

    def test_first_migration_preserves_pilot_and_restart_keeps_private_work(self):
        old = ResearchDesk(self.sources, self.pilot, history=self.history)
        ref = product_ideas.submit(old.idea_path, "writer", _IDEA)["idea_id"]
        pilot = {**_IDEA, "title": "기존 공개 실험"}
        product_ideas.submit(old.idea_path, "writer", pilot, evidence="P9-469150-legacy")
        route = _API + _ACTIVE + "/monitor/decision"
        memo = {**_DECISION, "run_id": old.catalog[_ACTIVE]["runs"]["monitor"]}
        old_decision = old.submit("manager", route, memo)
        originals = {p: p.read_bytes() for p in (old.idea_path, old.path)}
        self.team = self.home.parent / "migrated-team"
        migrated = self.restart()
        self.assertIn(old_decision["id"], migrated.get(_HTML + "knowledge", {}))
        self.assertIn(pilot["title"], migrated.get(_HTML + "knowledge", {}))
        self.assertNotIn(pilot["title"], migrated.get(_HTML + "inbox", {}))
        self.assertNotIn(pilot["title"], migrated.get(_HTML + "strategy", {}))
        edited = {**_IDEA, "title": "팀 버전", "idea_id": ref}
        self.assertEqual(migrated.submit("writer", _API + "ideas", edited)["version"], 2)
        new = migrated.submit("manager", route, {**memo, "choice": "팀 전용 보류 근거"})
        restarted = self.restart()
        self.assertIn("팀 버전", restarted.get(_HTML + "strategy", {"idea_id": ref}))
        self.assertIn(new["id"], restarted.get(_HTML + "knowledge", {}))
        self.assertNotIn(new["id"], str(journal.records(old.path)))
        for path, expected in originals.items():
            self.assertEqual(path.read_bytes(), expected)
        with self.assertRaises(ValueError):
            WorkflowDesk(self.sources, self.pilot, self.pilot / "child", history=self.history)
