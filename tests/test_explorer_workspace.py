"""Explorer controls against synthetic evidence and temporary team journals."""

from pathlib import Path
from unittest.mock import patch

from test_fund_monitor import _ACTIVE
from test_research_desk import _DECISION
from test_research_sources import ResearchFixture

from tuna_farm import development_workspace, product_ideas, timing_basket
from tuna_farm.explorer_workspace import ExplorerWorkspace
from tuna_farm.research_sources import ResearchSources
from tuna_farm.workflow_workspace import WorkflowDesk

_IDEA = {"title": "가상 연구", "investor_value": "편중 완화", "assets": "가상 종목군", "market": "합성 시점"}
_SAVE = {"op": "submit", "widget": "inbox", "form": "idea_form", "params": {}, "values": _IDEA, "confirm": True}


class ExplorerWorkspaceTest(ResearchFixture):
    def setUp(self):
        super().setUp()
        self.desk = WorkflowDesk(self.sources, self.path.parent, self.home.parent / "team", history=self.history)
        self.handle = ExplorerWorkspace(self.desk).handle

    @patch("tuna_farm.timing_data.load_panel", side_effect=ValueError("no delivery"))
    def test_development_and_general_lookups_only(self, _panel):
        catalog = self.handle({"op": "catalog"})
        self.assertEqual(catalog["owner"], "local-analyst")
        self.assertEqual([t["id"] for t in catalog["tabs"]],
                         ["inbox", "venture", "strategy", "timing", "compare", "knowledge", "filings"])
        self.assertEqual({p["paramName"] for t in catalog["tabs"] for w in t["widgets"]
                          for p in w["params"] if p["type"] == "form"}, {"idea_form", "note_form"})
        timing, = [t["widgets"][0] for t in catalog["tabs"] if t["id"] == "timing"]
        self.assertTrue({"idea_id", "version", "experiment_id", "timing_method"} <=
                        {p["paramName"] for p in timing["params"]})
        self.assertNotIn("funds", catalog)
        compare, = [t for t in catalog["tabs"] if t["id"] == "compare"]
        self.assertEqual([w["id"] for w in compare["widgets"]], ["peers", "market", "quality"])
        self.assertEqual(catalog["ideas"], [])
        for tab in catalog["tabs"]:
            self.assertNotIn("manage", tab)
            for widget in tab["widgets"]:
                self.assertFalse(widget["id"].endswith("_m"))
                self.assertNotIn("endpoint", widget)
                for field in widget["params"]:
                    self.assertNotIn(field["paramName"], ("fund_id", "stage", "run_id"))
                    self.assertNotIn("endpoint", field)
                params = {f["paramName"]: f["value"] for f in widget["params"] if f["type"] != "form"}
                view = self.handle({"op": "view", "widget": widget["id"], "params": params})
                self.assertIn("<html", view["html"])
                if widget["id"] == "inbox":
                    self.assertEqual(set(view["overview"]["demos"]), {"semiconductor", "cyber"})
        self.assertFalse(self.desk.idea_path.exists())

    def test_reject_unplaced_views_and_unconfirmed_or_forged_writes(self):
        for request in (None, {}, {"op": []}, {"op": "catalog", "owner": "other"},
                        {"op": "view", "widget": "fund_status", "params": {"fund_id": _ACTIVE}},
                        {"op": "view", "widget": "/widgets.json"},
                        {"op": "view", "widget": "inbox", "params": {"raw": "true"}},
                        {"op": "view", "widget": "funds", "params": {}},
                        {"op": "view", "widget": "report", "params": {"fund_id": _ACTIVE, "stage": "proposal"}},
                        {"op": "prefill", "idea_id": {}}, {"op": "prefill", "idea_id": "missing", "version": []},
                        {**_SAVE, "confirm": 1}, {**_SAVE, "widget": "peers"}, {**_SAVE, "form": "note_form"},
                        {**_SAVE, "owner": "other"}, {**_SAVE, "route": "/tuna-farm/desk/ideas"},
                        {**_SAVE, "values": {**_IDEA, "owner": "other"}},
                        {**_SAVE, "values": {**_IDEA, "save_record": "true"}},
                        {**_SAVE, "values": {**_IDEA, "source_ref": []}}):
            with self.subTest(request=request), self.assertRaises(ValueError):
                self.handle(request)
        self.assertFalse(self.desk.idea_path.exists())

    def test_prefill_revision_and_review_preserve_numbering_and_exclude_pilot_attachments(self):
        key = self.handle(_SAVE)["idea_id"]
        request = {"op": "prefill", "idea_id": key}
        fields = self.handle(request)["values"]
        self.assertEqual({k: fields[k] for k in _IDEA}, _IDEA)
        self.assertEqual(fields["idea_id"], key)
        self.assertNotIn("owner", fields)
        pilot = {"title": "공개 예시", "investor_value": "예시", "idea_id": key, "save_record": True}
        product_ideas.submit(self.desk.idea_path, "pilot", pilot, evidence={"pilot": "attachment"})
        with self.assertRaises(ValueError):
            self.handle({**request, "version": "2"})
        self.assertEqual(self.handle(request)["version"], 1)
        second = self.handle({**_SAVE, "widget": "strategy", "params": {"idea_id": key},
                              "values": {**fields, "title": "새 가설"}})
        self.assertEqual((second["idea_id"], second["version"]), (key, 3))
        self.assertEqual(self.handle(request)["values"]["title"], "새 가설")
        self.assertEqual(self.handle({**request, "version": 1})["values"], fields)
        self.assertEqual(self.handle({"op": "catalog"})["ideas"][0]["versions"], [1, 3])
        self.assertIn("새 가설", self.desk.get("/finos/desk/strategy", {"idea_id": key}))
        review = {"op": "submit", "widget": "verdict", "form": "verdict_form", "confirm": True,
                  "params": {"idea_id": key, "version": ""},
                  "values": {"idea_id": key, "version": "1", "verdict": "hold",
                             "rationale": "과거 자료 미확인", "next_check": "조사 기간 확인"}}
        self.desk.submit("local-analyst", "/tuna-farm/desk/verdict", {**review["values"], "save_record": True})
        for slug in ("verdict", "evaluation"):
            with self.subTest(slug=slug), self.assertRaises(ValueError):
                self.handle({**review, "widget": slug, "params": {"idea_id": key, "version": "1"},
                             "values": {**review["values"], "rationale": "다른 내용"}})
        for slug in ("strategy", "inbox"):
            summary = self.handle({"op": "view", "widget": slug, "params": {"idea_id": key, "version": "1"}})
            self.assertEqual(summary["overview"]["selected"]["version"], 1)
            self.assertTrue({"reviews", "scores", "experiments"}.isdisjoint(summary["overview"]["selected"]))
        record, = development_workspace.review_history(self.desk)
        self.assertFalse(record["independent"])
        self.assertEqual(record["version"], 1)
        self.assertEqual(record["rationale"], review["values"]["rationale"])

    def test_finos_experiment_remains_selectable_for_timing_without_explorer_evaluation(self):
        doc = Path(__file__).resolve().parents[1] / "docs" / "development-lab.md"
        example = doc.read_text(encoding="utf-8").split("```json", 1)[1].split("```", 1)[0]
        folder = self.desk.team_home / "study_inputs"
        folder.mkdir()
        (folder / "training.json").write_text(example, encoding="utf-8")
        draft = {**_IDEA, "reference": "타사 분산형", "rule": "동일 비중", "counterargument": "비용 증가 시 기각",
                 "next_check": "규칙별 비용 검토"}
        key = self.handle({**_SAVE, "values": draft})["idea_id"]
        params = {"idea_id": key, "version": "1", "experiment_id": "trial-01"}
        study = {**_SAVE, "widget": "validation", "form": "study_form", "params": params,
                 "values": {**params, "source": "training"}}
        for slug in ("validation", "incubation", "verdict", "evaluation"):
            with self.subTest(slug=slug), self.assertRaises(ValueError):
                self.handle({"op": "view", "widget": slug, "params": params})
        for slug in ("validation", "evaluation"):
            with self.subTest(slug=slug), self.assertRaises(ValueError):
                self.handle({**study, "widget": slug})
        registered = self.desk.submit("local-analyst", "/tuna-farm/desk/study",
                                      {**study["values"], "save_record": True})
        self.assertEqual(registered["experiment_id"], "trial-01")
        freeze = {**study, "widget": "incubation", "form": "method_form",
                  "values": {**params, "method_id": "test-one", "operation": "freeze", "reason": "비용 검토"}}
        for slug in ("validation", "incubation", "evaluation"):
            with self.subTest(slug=slug), self.assertRaises(ValueError):
                self.handle({**freeze, "widget": slug})
        self.desk.submit("local-analyst", "/tuna-farm/desk/method", {**freeze["values"], "save_record": True})
        self.assertIn("미사용 구간 검증", self.desk.get("/finos/desk/incubation", params))
        basket = timing_basket.read_basket(self.desk, key, "1", "trial-01", "test-one")
        self.assertEqual(basket["experiments"], ["trial-01"])
        self.assertEqual(basket["method_id"], "test-one")
        score = {**study, "widget": "verdict", "form": "score_form",
                 "values": {"idea_id": key, "version": "1", "market": "3", "investor": "4", "assets": "4",
                            "difference": "3", "construction": "4", "rationale": "개선점 대조", "contrary": "집중 위험",
                            "missing": "이전 기록", "next_check": "시점 재검토"}}
        reviewer = ExplorerWorkspace(self.desk, owner="reviewer")
        for slug in ("verdict", "evaluation"):
            with self.subTest(slug=slug), self.assertRaises(ValueError):
                reviewer.handle({**score, "widget": slug})
        self.assertTrue(self.desk.submit("reviewer", "/tuna-farm/desk/score",
                                         {**score["values"], "save_record": True})["added"])

    def test_cross_desk_note(self):
        note = {**_SAVE, "widget": "peers", "form": "note_form",
                "values": {"question": "중복 여부", "method": "분기말 기준", "finding": "차이 확인",
                           "challenge": "시점 차이", "next_check": "공시일 검토"}}
        ref = self.handle(note)["id"]
        self.assertIn(ref, self.handle({"op": "view", "widget": "knowledge", "params": {"query": ref}})["html"])

    def test_managed_routes_stay_on_finos_and_never_enter_explorer(self):
        params = {"fund_id": _ACTIVE, "stage": "monitor"}
        run = self.desk.catalog[_ACTIVE]["runs"]["monitor"]
        record = self.desk.submit("manager", f"/tuna-farm/desk/{_ACTIVE}/monitor/decision",
                                  {**_DECISION, "run_id": run, "save_record": True})
        before = self.desk.path.read_bytes()
        for slug in ("brief", "funds", "issuer", "security", "postlaunch", "evidence", "decision", "report",
                     "followup", "history", "knowledge_m", "peers_m", "filings_m"):
            with self.subTest(slug=slug), self.assertRaises(ValueError):
                self.handle({"op": "view", "widget": slug, "params": params})
            with self.subTest(slug=slug), self.assertRaises(ValueError):
                self.handle({**_SAVE, "widget": slug, "params": params, "form": slug + "_form",
                             "values": {"run_id": run}})
        with patch("tuna_farm.workflow_research._history", side_effect=AssertionError):
            view = self.handle({"op": "view", "widget": "knowledge"})
        self.assertNotIn("출시 상품", view["html"])
        self.assertNotIn(record["id"], view["html"])
        self.assertEqual(self.desk.path.read_bytes(), before)
        self.assertIn(record["id"], self.desk.get("/finos/desk/report", params))
        self.assertIn(record["id"], self.desk.get("/finos/desk/knowledge", {}))

    def test_general_lookups_remain_independent_of_registered_funds(self):
        desk = WorkflowDesk(None, self.path.parent, self.home.parent / "empty", history=self.history)
        empty = ExplorerWorkspace(desk)
        self.assertNotIn("funds", empty.handle({"op": "catalog"}))
        self.assertTrue(empty.handle(_SAVE)["added"])
        for slug in ("market", "quality"):
            request = {"op": "view", "widget": slug}
            with patch.object(desk.markets, "get", wraps=desk.markets.get) as get:
                self.assertIn("<html", empty.handle(request)["html"])
                get.assert_called_once_with(slug, {})
            with self.assertRaises(ValueError):
                empty.handle({**request, "params": {"fund_id": _ACTIVE}})
        self.assertFalse(desk.path.exists())
        funds, replay = self.private(proposal=True)
        private = WorkflowDesk(ResearchSources(funds, replay, local=False), self.path.parent,
                               self.home.parent / "private", history=self.history)
        catalog = ExplorerWorkspace(private).handle({"op": "catalog"})
        self.assertNotIn("funds", catalog)
        self.assertEqual(catalog["ideas"], [])
        for fund in private.catalog.values():
            for run_id in fund["runs"].values():
                self.assertNotIn(run_id, str(catalog))
