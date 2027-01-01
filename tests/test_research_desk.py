"""Exercise the shared FINOS desk over loopback with temporary ACE and replay data."""
import json
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime
from http.client import HTTPConnection
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlencode
from uuid import uuid4

from test_fund_monitor import _ACTIVE, _PASSIVE
from test_research_sources import ResearchFixture

from tuna_farm import journal
from tuna_farm.fund_finos import FundConnector
from tuna_farm.openbb import make_server
from tuna_farm.research_desk import ResearchDesk, _dashboard, _running
from tuna_farm.research_sources import ResearchSources

_ORIGIN = "http://localhost:3000"
_API = "/tuna-farm/desk/"
_MONITOR = _API + _ACTIVE + "/monitor/"
_DECISION = {"choice": "현금 확인까지 보류", "finding": "당일 현금 미확인", "hypothesis": "잔고 차이",
             "counterargument": "결제 시각 차이", "next_check": "원장 확인", "save_record": True}


class ResearchDeskTests(ResearchFixture):
    def setUp(self):
        super().setUp()
        self.desk = ResearchDesk(self.sources, self.path.parent, examples=True)
        self.keys = {actor: secrets.token_hex(24) for actor in ("manager", "reviewer")}
        self.server = self.serve(self.desk)
        self.monitor = self.desk.catalog[_ACTIVE]["runs"]["monitor"]
        self.form = {**_DECISION, "run_id": self.monitor}

    def serve(self, connector, **options):
        server = self.enterContext(make_server(connector, 0, keys=self.keys, origin=_ORIGIN, **options))
        thread = Thread(target=server.serve_forever, args=(.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return server

    def request(self, path, data=None, *, status=200, user="manager", method=None, server=None,
                origin=_ORIGIN, methods=None, mime="application/json"):
        headers = {"Origin": origin, "Content-Type": mime}
        if user:
            headers["X-API-KEY"] = self.keys[user]
        if data is not None and not isinstance(data, bytes):
            data = json.dumps(data).encode()
        with closing(HTTPConnection(*(server or self.server).server_address, timeout=5)) as conn:
            conn.request(method or ("POST" if data is not None else "GET"), path, data, headers)
            response = conn.getresponse()
            raw = response.read()
            self.assertEqual(response.status, status, (path, raw[:180]))
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            if methods:
                self.assertEqual(response.getheader("Access-Control-Allow-Methods"), methods)
            if origin != _ORIGIN:
                self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
            for key in self.keys.values():
                self.assertNotIn(key.encode(), raw)
            self.assertNotIn(self.path.parent.parent.name.encode(), raw)
            if response.headers.get_content_type() == "text/html":
                self.assertNotIn(b"<script", raw.lower())
                return raw.decode()
            return json.loads(raw or b"null")

    def read(self, tab, ticker=_ACTIVE, **params):
        return self.request(_API + tab + "?" + urlencode({"fund_id": ticker, **params}))

    def test_links_route_by_task_and_still_open_legacy_tabs(self):
        self.assertTrue(_running(self.server.server_port, _ORIGIN, workflow=False))
        self.assertFalse(_running(self.server.server_port, _ORIGIN, workflow=True))
        home = self.path.parent
        research, review = str(uuid4()), str(uuid4())
        self.assertEqual(_dashboard(home, _ORIGIN), _ORIGIN + "/app")
        (home / "finos-app.id").write_text(research, encoding="ascii")
        self.assertEqual(_dashboard(home, _ORIGIN, "evidence"), f"{_ORIGIN}/app/{research}?tab=evidence")
        (home / "finos-review.id").write_text(review, encoding="ascii")
        for app, uid in zip(self.request("/apps.json"), (research, review), strict=True):
            for tab in app["tabs"]:
                self.assertEqual(_dashboard(home, _ORIGIN, tab), f"{_ORIGIN}/app/{uid}?tab={tab}")

    def test_discovery_scopes_forms_and_groups(self):
        self.assertEqual(self.request("/")["scope"], "public")
        self.assertEqual(self.request("/agents.json"), {})
        app, review = self.request("/apps.json")
        widgets = self.request("/widgets.json")
        self.assertEqual(app["name"], "Tuna Farm Research")
        self.assertEqual(review["name"], "Tuna Farm Review")
        self.assertEqual(list(app["tabs"]), ["overview", "funds", "security", "market", "quality"])
        self.assertEqual(list(review["tabs"]), ["evidence", "decision", "followup", "history"])
        self.assertFalse(review["prompts"])
        tabs = {**app["tabs"], **review["tabs"]}
        groups = {key: {wid for a in (app, review) for g in a["groups"] if g["paramName"] == key
                        for wid in g["widgetIds"]} for key in ("fund_id", "stage")}
        self.assertCountEqual([w["i"] for tab in tabs.values() for w in tab["layout"]], list(widgets))
        for board in (app, review):
            ids = {w["i"] for tab in board["tabs"].values() for w in tab["layout"]}
            self.assertEqual(ids, {k for k, w in widgets.items() if w["category"] == board["name"]})
            for group in board["groups"]:
                self.assertEqual(set(group["widgetIds"]), groups[group["paramName"]] & ids)
        self.assertEqual([w["i"] for w in app["tabs"]["overview"]["layout"]],
                         ["tuna_farm_desk_overview", "tuna_farm_desk_ideas"])
        self.assertEqual([k for k, w in widgets.items() if not w["disableRetrievalForCopilot"]],
                         ["tuna_farm_desk_overview"])
        self.assertTrue(app["prompts"])
        all_runs = {run for cfg in self.desk.catalog.values() for run in cfg["runs"].values()}
        routes = {_API + "ideas"}
        for tab, settings in tabs.items():
            layout = settings["layout"][0]
            widget = widgets[layout["i"]]
            self.assertEqual(widget["type"], "html")
            self.assertEqual(widget.get("raw", False), tab == "overview")
            self.assertFalse(widget["exportable"])
            self.assertEqual(layout["i"] in groups["fund_id"], tab not in ("market", "quality"))
            self.assertEqual(layout["i"] in groups["stage"], tab in ("evidence", "decision", "followup"))
            for form in (p for p in widget["params"] if p["type"] == "form"):
                fields = {field["paramName"]: field for field in form["inputParams"]}
                self.assertNotIn("owner", fields)
                self.assertTrue(fields["save_record"]["value"])
                self.assertEqual({o["value"] for o in fields["run_id"]["options"]}, all_runs)
                for ticker, config in self.desk.catalog.items():
                    for stage in config["runs"]:
                        routes.add("/" + form["endpoint"].format(fund_id=ticker, stage=stage))
        self.assertEqual(routes, set(self.desk.write_routes))
        self.assertEqual(len(routes), 2 * 5 * 3 + 1)

    def test_public_comparison_never_joins_the_decision_journal(self):
        params = {"fund_id": _ACTIVE, "peer_id": _PASSIVE}
        url = "/finos/desk/overview?raw=true&" + urlencode(params)
        self.request(url, user=None, status=401)
        with patch("tuna_farm.decisions.history", side_effect=AssertionError("private data")):
            html = self.desk.get("/finos/desk/overview", params)
            rows = self.request(url)["results"]
        self.assertEqual([r["종목코드"] for r in rows], [_ACTIVE, _PASSIVE])
        for r in rows:
            self.assertIn(r["상품명"], html)
            self.assertIn("설정 바스켓", r["자료"])
        for key in ("unreviewed", "decisions", "run_id", "source_refs", "검토 대기", "일상 점검"):
            self.assertNotIn(key, html + str(rows))
        self.request(url + "&owner=manager", status=400)
        for slug in ("ideas", "history", "decision", "funds"):
            self.request("/finos/desk/" + slug + "?raw=true", status=400)

    def test_transmission_notice_is_only_shown_in_the_agent_comparison(self):
        from tuna_farm.agent_guardrails import NOTICE
        from tuna_farm.research_agent import DisplayedComparison

        params = {"fund_id": _ACTIVE, "peer_id": _PASSIVE}
        route = "/finos/desk/overview"
        self.assertNotIn(NOTICE, self.desk.get(route, params))
        self.desk.displayed = DisplayedComparison(str(uuid4()))
        self.assertEqual(self.desk.get(route, params).count(NOTICE), 1)
        self.assertNotIn(NOTICE, str(self.desk.get(route, dict(params, raw="true"))))
        self.assertNotIn(NOTICE, self.desk.get("/finos/desk/ideas", {}))

    def test_product_idea_is_independent_of_a_fund_or_decision(self):
        form = self.request("/widgets.json")["tuna_farm_desk_ideas"]["params"][-1]
        draft = {p["paramName"]: "신상품 전략" for p in form["inputParams"]}
        draft.update(idea_id="", save_record=True)
        route = "/" + form["endpoint"]
        self.assertFalse(self.desk.idea_path.exists())
        self.assertIn("작성 예시", self.desk.get("/finos/desk/ideas", {}))
        self.assertFalse(self.desk.idea_path.exists())
        self.request(route, draft, user=None, status=401)
        self.request(route, {**draft, "owner": "other"}, status=400)
        before = journal.records(self.desk.path)
        first = self.request(route, draft)
        self.assertEqual(self.request(route, {**draft, "idea_id": first["idea_id"], "title": "수정안"})["version"], 2)
        html = self.desk.get("/finos/desk/ideas", {"query": "수정안"})
        for text in ("신상품 전략", "수정안", "manager", first["idea_id"]):
            self.assertIn(text, html)
        self.assertEqual(before, journal.records(self.desk.path))

    def test_authentication_preflight_and_read_only_source_boundaries(self):
        write = _MONITOR + "decision"
        self.request(write, method="OPTIONS", status=204, user=None, methods="POST, OPTIONS")
        self.request(_API + "history", method="OPTIONS", status=204, user=None, methods="GET, OPTIONS")
        for endpoint in (_API + "funds", "/finos/desk/funds"):
            self.request(endpoint, method="OPTIONS", status=204, user=None, methods="GET, OPTIONS")
            self.request(endpoint, user=None, status=401)
            self.request(endpoint, self.form, status=405)
        self.request(write, status=404)
        self.request(_API + "history", user=None, status=401)
        self.request(write, self.form, user=None, status=401)
        self.request(write, self.form, origin="https://other.invalid", status=403)
        self.request(write, self.form, mime="text/plain", status=415)
        self.request(write, b'{"run_id":"one","run_id":"two"}', status=400)
        for endpoint in (_API + "history", "/tuna-farm/notes", "/tuna-farm/research/advance",
                         write + "?stage=post", _MONITOR + "approve", "/finos/desk/decision"):
            self.request(endpoint, self.form, status=405)
        self.assertIn("funds", self.request("/tuna-farm/funds/summary"))
        self.assertEqual(self.read("history", owner="manager")["decisions"], [])

    def test_source_reader_is_never_a_manager(self):
        with self.assertRaises(ValueError):
            make_server(self.desk, 0, keys=self.keys, origin=_ORIGIN, reader_key=self.keys["manager"])
        token = secrets.token_hex(24)
        server = self.serve(self.desk, reader_key=token)
        # The read credential is sent by the client, never in the manager map.
        opts = {"server": server}
        self.keys = {**self.keys, "reader": token}
        reader = {**opts, "user": "reader"}
        source = "/tuna-farm/funds/summary"
        self.assertEqual(self.request(source, **reader), self.request(source, **opts))
        for route in self.desk.reader_routes:
            with self.subTest(route=route):
                self.request(route, status=401, user=None, **opts)
                self.request(route, method="OPTIONS", status=204, user=None, methods="GET, OPTIONS", **opts)
                self.request(route, self.form, status=405, **opts)
                self.request(route, self.form, status=403, **reader)
        self.request(source + "?theme=light&theme=dark", status=400, **reader)
        self.request("/tuna-farm/rebalance/stage?stage=post&stage=forecast", status=400, **reader)
        self.request("/tuna-farm/rebalance/stage", origin="https://outside.invalid", status=403, **reader)
        with patch.object(self.desk, "submit", side_effect=AssertionError("reader submitted a form")):
            for route in self.desk.write_routes:
                self.request(route, self.form, status=403, **reader)
        with patch.object(self.desk, "get", side_effect=AssertionError("reader reached private data")):
            for route in self.desk.read_routes - self.desk.reader_routes:
                self.request(route, status=403, **reader)
        self.assertFalse(self.desk.idea_path.exists())

    def test_reader_access_to_fund_and_rebalance_reports(self):
        token = secrets.token_hex(24)
        server = self.serve(self.desk, reader_key=token)
        self.keys = {**self.keys, "reader": token}

        def get(route, status=200):
            return self.request(route, status=status, user="reader", server=server)

        for slug in ("summary", "positions", "nav"):
            params = "?fund_id=" + _ACTIVE if slug != "summary" else ""
            view = get("/tuna-farm/funds/" + slug + params)
            self.assertEqual(view["sha256"], self.snapshot["sha256"])
            page = get("/finos/funds/" + slug + params)
            self.assertIn(self.snapshot["run_id"], page)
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
        get("/tuna-farm/funds/nav?window=20", 400)
        get("/tuna-farm/funds/positions?fund_id=BAD", 400)
        get("/tuna-farm/funds/summary?run_id=../private", 400)
        params = "?fund_id=" + _ACTIVE + "&stage=post"
        stage = get("/tuna-farm/rebalance/stage" + params)
        self.assertEqual(stage["run_id"], self.desk.catalog[_ACTIVE]["runs"]["post"])
        page = get("/finos/rebalance/trading" + params + "&participation=5")
        self.assertIn("가정 참여율 5.00%", page)
        self.assertIn("SIM-" + _ACTIVE, page)

    def test_market_inputs_follow_the_registered_audit_and_the_selected_listing(self):
        def projection(slug, params):
            return {"audit_id": params["audit_id"], "snapshot_id": "snapshot", "slug": slug, "params": params}

        with patch.object(self.desk.markets, "get", side_effect=projection):
            for ticker in self.sources.tickers:
                check = self.snapshot["funds"][ticker]["market_check"]
                result = self.read("security", ticker)
                self.assertEqual(result["params"], {"audit_id": check["audit_id"], "listing": str(check["listing_id"])})
                custom = self.read("security", ticker, listing="005930.XKRX", date="2026-04-08")
                self.assertEqual(custom["params"]["listing"], "005930.XKRX")
                self.assertEqual(custom["params"]["date"], "2026-04-08")
                other = self.read("security", ticker, audit_id="audit-other")
                self.assertEqual(other["params"], {"audit_id": "audit-other", "listing": ticker + ".XKRX"})
            for slug in ("market", "quality"):
                self.assertEqual(self.request(_API + slug)["audit_id"], "audit-one")
                self.request(_API + slug + "?fund_id=" + _ACTIVE, status=400)

        with patch.object(self.desk.markets, "get", return_value={"audit_id": "audit-one", "snapshot_id": "mismatch"}):
            self.request(_API + "market", status=400)
            self.assertIn("조회 보류", self.desk.get("/finos/desk/quality", {}))
        for slug in ("market", "security", "quality"):
            self.request(_API + slug, self.form, status=405)
            self.request(_API + slug, user=None, status=401)
            self.request(_API + slug + "?stage=post", status=400)

    def test_fund_views_use_the_replay_snapshot_unless_a_public_run_is_requested(self):
        source = FundConnector(self.home, public_only=True)
        original = self.snapshot["run_id"]
        newer = self.build()["run_id"]
        before = self.read("history")
        for ticker in self.sources.tickers:
            self.assertEqual(self.read("funds", ticker)["run_id"], original)
            for view in ("summary", "positions", "nav"):
                with self.subTest(ticker=ticker, view=view):
                    route = "/tuna-farm/funds/" + view
                    params = {} if view == "summary" else {"fund_id": ticker}
                    pinned = self.read("funds", ticker, view=view)
                    self.assertTrue(pinned["pinned"])
                    self.assertEqual(pinned, source.get(route, {**params, "run_id": original}))
                    selected = self.read("funds", ticker, view=view, run_id=newer)
                    self.assertEqual(selected, source.get(route, {**params, "run_id": newer}))
            self.assertEqual(self.read("evidence", ticker, stage="monitor")["fund"]["run_id"], original)
        self.assertEqual(self.read("history"), before)

    def test_participation_changes_only_the_selected_replay_scenario(self):
        for ticker in self.sources.tickers:
            forecast = self.read("evidence", ticker, stage="forecast", participation="5")
            self.assertNotIn("scenario", forecast["view"])
            for stage in ("implementation", "post"):
                baseline = self.read("evidence", ticker, stage=stage, participation="base")["view"]
                registered = baseline.pop("scenario")
                self.assertEqual(registered["rate"], baseline["result"]["market"]["participation_rate"])
                for setting in ("5", "10", "20"):
                    with self.subTest(ticker=ticker, stage=stage, participation=setting):
                        view = self.read("evidence", ticker, stage=stage, participation=setting)["view"]
                        scenario = view.pop("scenario")
                        self.assertEqual(view, baseline)
                        self.assertEqual(view["fund_id"], ticker)
                        self.assertEqual(scenario["rate"], int(setting) / 100)
                        self.assertAlmostEqual(scenario["longest"] * scenario["rate"],
                                               registered["longest"] * registered["rate"])
                        self.assertAlmostEqual(scenario["stress"], 2 * scenario["longest"])

    def test_examples_survive_restart_and_keep_the_actual_monitor_separate(self):
        overview = self.read("overview")
        self.assertEqual({r["fund_id"] for r in overview["team"]}, {_ACTIVE, _PASSIVE})
        self.assertTrue(all((r["decisions"], r["unreviewed"]) == (1, 1) for r in overview["team"]))
        for ticker in self.sources.tickers:
            daily = self.read("evidence", ticker, stage="monitor")
            self.assertEqual(daily["event"], self.public[ticker])
            self.assertEqual(daily["summary"]["data_kind"], "historical")
            self.assertTrue(daily["summary"]["unresolved"])
            self.assertNotIn("view", daily)
            self.assertEqual(self.read("decision", ticker, stage="monitor")["decisions"], [])
            decision, = self.read("history", ticker)["decisions"]
            self.assertEqual(decision["reviews"], [])
            self.assertEqual(decision["snapshot"]["data_kind"], "synthetic")
            self.assertEqual(decision["snapshot"]["target_turnover"] is not None, ticker == _ACTIVE)
            result, = decision["outcomes"]
            self.assertEqual(result["snapshot"]["stage"], "post")
            self.assertEqual(result["snapshot"]["fill_pct"], 100)
            self.assertAlmostEqual(result["snapshot"]["index_turnover"], .24)
        self.request(_MONITOR + "decision", self.form)
        saved = self.read("history")
        reopened = ResearchDesk(ResearchSources(self.home, self.rebalance, local=True), self.path.parent, examples=True)
        self.assertEqual(reopened.get(_API + "history", {"fund_id": _ACTIVE}), saved)
        self.assertEqual(len(saved["decisions"]), 2)
        self.assertEqual(saved["decisions"][-1]["snapshot"]["nav"], overview["fund"]["latest"]["nav"])

    def test_earlier_stages_do_not_disclose_later_results_or_other_fund_data(self):
        for ticker in self.sources.tickers:
            later = self.desk.catalog[ticker]["runs"]["post"]
            for stage in ("forecast", "announcement", "implementation"):
                evidence = self.read("evidence", ticker, stage=stage)
                self.assertFalse({"fund", "nav", "event"} & evidence.keys())
                self.assertNotIn("tracking", evidence["view"]["result"])
                if stage == "forecast":
                    self.assertEqual(set(evidence["view"]["result"]["index"]["sources"]),
                                     {"prior_drifted", "forecast"})
                    self.assertNotIn("execution", evidence["view"]["result"])
                for response in (evidence, self.read("decision", ticker, stage=stage),
                                 self.read("followup", ticker, stage=stage)):
                    self.assertNotIn(later, json.dumps(response))
                    self.assertFalse({"difference_bp", "fill_pct", "cost_bp"} & response["summary"].keys())
                    for decision in response.get("decisions", []):
                        self.assertEqual(decision["fund_id"], ticker)
                        self.assertEqual(decision["outcomes"], [])

    def test_reject_wrong_route_body_owner_and_foreign_sources_without_insertion(self):
        baseline = self.read("history")
        for fields in ({"owner": "reviewer"}, {"action": "review"}, {"fund_id": _PASSIVE}, {"save_record": False},
                       {"source_refs": "not-a-reference"}, {"choice": ""}, {"target_id": "d-other"},
                       {"run_id": self.desk.catalog[_ACTIVE]["runs"]["forecast"]},
                       {"run_id": self.desk.catalog[_PASSIVE]["runs"]["monitor"]}):
            with self.subTest(fields=fields):
                self.request(_MONITOR + "decision", {**self.form, **fields}, status=400)
        self.request(_API + _ACTIVE + "/forecast/decision", self.form, status=400)
        self.request(_API + _PASSIVE + "/monitor/decision", self.form, status=400)
        self.request(_MONITOR + "decision", {**self.form, "source_refs": self.read("evidence", stage="post")["refs"]},
                     status=400)
        for route in ("history?status=bogus", "history?recorded_before=2026-02-01", "history?stage=post",
                      "decision?fund_id=unknown", "overview?stage=announcement", "evidence?stage=proposal",
                      "funds?view=unknown", "funds?view=nav&fund_id=unknown", "funds?stage=post",
                      "funds?view=nav&window=bogus", "funds?view=nav&page=0", "funds?run_id=../outside",
                      "evidence?stage=post&participation=99", "decision?participation=5",
                      "evidence?stage=post&stage=monitor", "evidence?run_id=wrong"):
            with self.subTest(route=route):
                self.request(_API + route, status=400)
        self.assertEqual(self.read("history"), baseline)

    def test_only_blank_sources_default_to_the_stage_input(self):
        write = _MONITOR + "decision"
        for malformed in (False, 0, {}, [""], [None], ",", self.monitor + ",", ["invalid"]):
            with self.subTest(sources=malformed):
                self.request(write, {**self.form, "source_refs": malformed}, status=400)
        self.assertEqual(self.read("history", owner="manager")["decisions"], [])
        result = self.request(write, self.form)
        for blank in (None, "", "   ", []):
            with self.subTest(sources=blank):
                repeated = self.request(write, {**self.form, "source_refs": blank})
                self.assertEqual(repeated["id"], result["id"])
                self.assertFalse(repeated["added"])
        stored, = self.read("history", owner="manager")["decisions"]
        self.assertEqual(stored["source_refs"], [self.monitor])

    def test_managers_review_outcome_search_and_recorded_cutoff(self):
        clock = self.enterContext(patch("tuna_farm.journal.datetime"))
        clock.now.return_value = datetime.fromisoformat("2026-12-27T02:00:00Z")
        write = _MONITOR + "decision"
        first = self.request(write, self.form)
        self.assertTrue(first["added"])
        self.assertFalse(self.request(write, self.form)["added"])
        clock.now.return_value = datetime.fromisoformat("2026-12-27T03:00:00Z")
        filters = {"owner": "manager"}

        def rows(status, **options):
            return self.read("history", **filters, status=status, **options)["decisions"]

        pending, = rows("open")
        self.assertEqual(pending["id"], first["id"])
        self.assertEqual(pending["owner"], "manager")
        self.assertEqual(pending["source_refs"], [self.monitor])
        self.assertEqual(rows("pending"), [pending])
        self.assertEqual(rows("reported"), [])
        self.assertEqual(self.read("history", _PASSIVE, **filters)["decisions"], [])
        followup = {"run_id": self.monitor, "save_record": True, "target_id": first["id"], "comment": "다음 날 확인"}
        review = {**followup, "verdict": "unresolved"}
        self.request(_MONITOR + "review", review, status=400)
        self.request(_MONITOR + "review", {**review, "verdict": "approved"}, user="reviewer", status=400)
        self.request(_MONITOR + "review", review, user="reviewer")
        self.assertEqual(rows("open"), [])
        self.assertEqual(rows("revisit")[0]["reviews"][0]["owner"], "reviewer")
        self.request(_MONITOR + "review", {**review, "verdict": "checked"}, user="reviewer")
        self.assertEqual(rows("revisit"), [])
        self.request(_MONITOR + "outcome", {**followup, "comment": "결제 결과 대조"})
        self.assertEqual(rows("pending"), [])
        current, = rows("reported", query="결제 결과")
        self.assertEqual(len(current["reviews"]), 2)
        self.assertEqual(len(current["outcomes"]), 1)
        self.assertEqual(rows("open", recorded_before=pending["recorded_at"]), [pending])
        self.assertEqual(rows("reported", recorded_before=pending["recorded_at"]), [])

    def test_changed_decision_context_is_withheld_and_never_replaced_at_restart(self):
        case = self.desk.catalog[_PASSIVE]["runs"]["forecast"]
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE decision_context SET payload=json_set(payload,'$.input_sha256','changed') WHERE run_id=?",
                       (case,))
        self.request(_API + "history?fund_id=" + _PASSIVE, status=400)
        self.assertEqual(len(self.read("history")["decisions"]), 1)
        with self.assertRaises(ValueError):
            ResearchDesk(self.sources, self.path.parent, examples=True)

    def test_changed_numeric_outcome_blocks_the_affected_history_only(self):
        post = self.desk.catalog[_ACTIVE]["runs"]["post"]
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE decision_context SET payload=json_set(payload,'$.cost_bp',99999) WHERE run_id=?",
                       (post,))
        self.request(_API + "history?fund_id=" + _ACTIVE, status=400)
        self.request(_API + "followup?fund_id=" + _ACTIVE + "&stage=post", status=400)
        earlier, = self.read("followup", stage="forecast")["decisions"]
        self.assertEqual(earlier["outcomes"], [])
        self.assertEqual(len(self.read("history", _PASSIVE)["decisions"]), 1)
        with self.assertRaises(ValueError):
            ResearchDesk(self.sources, self.path.parent, examples=True)

    def test_private_proposal_has_no_sample_entries_or_public_access(self):
        home, replay = self.private(proposal=True)
        sources = ResearchSources(home, replay, local=False)
        private = self.path.parent.parent / "account-decisions"
        with self.assertRaises(ValueError):
            ResearchDesk(sources, private, examples=True)
        with self.assertRaises(ValueError):
            ResearchDesk(sources, self.path.parent)
        desk = ResearchDesk(sources, private)
        self.assertEqual(set(desk.catalog), {_ACTIVE})
        self.assertEqual(set(desk.catalog[_ACTIVE]["runs"]), {"monitor", "proposal"})
        server = self.serve(desk)
        self.assertEqual(self.request(_API + "history", server=server)["decisions"], [])
        self.assertEqual(self.request("/", server=server)["scope"], "private")
        summary = self.request(_API + "funds?view=summary", server=server)
        self.assertEqual([f["fund_id"] for f in summary["funds"]], [_ACTIVE])
        self.assertEqual(summary["scope"], "accounts")
        self.request(_API + "funds?view=positions&fund_id=" + _PASSIVE, server=server, status=400)
        self.request(_API + "funds?view=nav&run_id=" + summary["run_id"], server=server, status=400)
        run_id = desk.catalog[_ACTIVE]["runs"]["proposal"]
        self.request(_API + _ACTIVE + "/proposal/decision", {**_DECISION, "run_id": run_id}, server=server)
        self.assertEqual(len(self.request(_API + "history", server=server)["decisions"]), 1)
        self.assertEqual(self.read("history", owner="manager")["decisions"], [])
        self.request(_API + "evidence?stage=forecast", server=server, status=400)
        self.request(_API + "history?fund_id=" + _PASSIVE, server=server, status=400)

    def test_versioned_materials_and_multiple_sources_omit_private_path(self):
        journal.record(self.path, {"id": "rule-2", "category": "material", "version": "2", "title": "기준 확인",
                                   "kind": "resource", "scope": "pilot", "location_ref": "hidden-path", "owner": "pm"})
        refs = self.read("decision")["refs"]
        self.request(_MONITOR + "decision", {**self.form, "source_refs": ", ".join(refs), "resource_ids": "rule-2"})
        row, = self.read("history", owner="manager")["decisions"]
        self.assertEqual(row["source_refs"], sorted(refs))
        self.assertEqual(row["resources"][0]["version"], "2")
        self.assertNotIn("hidden-path", json.dumps(self.read("decision")))
