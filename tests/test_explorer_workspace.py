"""Explorer controls against synthetic evidence and temporary team journals."""

from pathlib import Path

from test_fund_monitor import _ACTIVE, _PASSIVE
from test_research_desk import _DECISION
from test_research_sources import ResearchFixture

from tuna_farm import development_workspace, product_ideas
from tuna_farm.explorer_workspace import ExplorerWorkspace
from tuna_farm.research_sources import ResearchSources
from tuna_farm.workflow_workspace import MANAGEMENT_TABS, TABS, WorkflowDesk

_IDEA = {"title": "가상 연구", "investor_value": "편중 완화", "assets": "가상 종목군", "market": "합성 시점"}
_SAVE = {"op": "submit", "widget": "inbox", "form": "idea_form", "params": {}, "values": _IDEA, "confirm": True}


class ExplorerWorkspaceTest(ResearchFixture):
    def setUp(self):
        super().setUp()
        self.desk = WorkflowDesk(self.sources, self.path.parent, self.home.parent / "team", history=self.history)
        self.handle = ExplorerWorkspace(self.desk).handle

    def test_placed_views_with_registered_funds_and_stage_dates(self):
        catalog = self.handle({"op": "catalog"})
        self.assertEqual(catalog["owner"], "local-analyst")
        self.assertEqual(tuple(t["id"] for t in catalog["tabs"]), TABS)
        self.assertEqual(tuple(t["id"] for t in catalog["tabs"] if t["manage"]), MANAGEMENT_TABS)
        self.assertEqual(catalog["ideas"], [])
        for fund in catalog["funds"]:
            ticker = fund["id"]
            self.assertEqual(fund["name"], self.desk.catalog[ticker]["name"])
            for stage in fund["stages"]:
                run = self.sources.context(ticker, stage["id"])["run"]
                self.assertEqual((stage["run_id"], stage["as_of"]), (run["run_id"], run["context"]["as_of"]))
        for tab in catalog["tabs"]:
            for widget in tab["widgets"]:
                self.assertNotIn("endpoint", widget)
                for field in widget["params"]:
                    self.assertNotIn("endpoint", field)
                params = {f["paramName"]: f["value"] for f in widget["params"] if f["type"] != "form"}
                view = self.handle({"op": "view", "widget": widget["id"], "params": params})
                self.assertIn("<html", view["html"])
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
        with self.assertRaises(ValueError):
            self.handle(review)  # Latest changed while the form was open.
        self.assertEqual(development_workspace.review_history(self.desk), [])
        self.handle({**review, "params": {"idea_id": key, "version": "1"}})
        record, = development_workspace.review_history(self.desk)
        self.assertFalse(record["independent"])
        self.assertEqual(record["version"], 1)

    def test_lab_freeze_independent_score_and_cross_desk_note(self):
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
        self.assertEqual(self.handle(study)["experiment_id"], "trial-01")
        freeze = {**study, "widget": "incubation", "form": "method_form",
                  "values": {**params, "method_id": "test-one", "operation": "freeze", "reason": "비용 검토"}}
        with self.assertRaises(ValueError):
            self.handle({**freeze, "params": {**params, "experiment_id": "other"}})
        self.handle(freeze)
        self.assertIn("미사용 구간 검증", self.handle({"op": "view", "widget": "incubation", "params": params})["html"])
        score = {**study, "widget": "verdict", "form": "score_form",
                 "values": {"idea_id": key, "version": "1", "market": "3", "investor": "4", "assets": "4",
                            "difference": "3", "construction": "4", "rationale": "개선점 대조", "contrary": "집중 위험",
                            "missing": "이전 기록", "next_check": "시점 재검토"}}
        with self.assertRaises(ValueError):
            self.handle(score)
        self.assertTrue(ExplorerWorkspace(self.desk, owner="reviewer").handle(score)["added"])
        note = {**_SAVE, "widget": "peers", "form": "note_form",
                "values": {"question": "중복 여부", "method": "분기말 기준", "finding": "차이 확인",
                           "challenge": "시점 차이", "next_check": "공시일 검토"}}
        ref = self.handle(note)["id"]
        self.assertIn(ref, self.handle({"op": "view", "widget": "knowledge_m", "params": {"query": ref}})["html"])

    def test_decisions_reviews_and_reports_stay_bound_to_the_selected_run(self):
        run = self.desk.catalog[_ACTIVE]["runs"]["monitor"]
        params = {"fund_id": _ACTIVE, "stage": "monitor"}
        values = {k: v for k, v in _DECISION.items() if k != "save_record"}
        decision = {"op": "submit", "widget": "decision", "form": "decision_form", "params": params,
                    "values": {**values, "run_id": run}, "confirm": True}
        report = {**decision, "widget": "report", "form": "report_form", "values": {"run_id": run}}
        for request in (decision, report):
            for wrong in ({"fund_id": _PASSIVE, "stage": "monitor"}, {"fund_id": _ACTIVE, "stage": "post"}):
                with self.assertRaises(ValueError):
                    self.handle({**request, "params": wrong})
        note = self.handle(decision)
        review = {**decision, "widget": "followup", "form": "review_form",
                  "values": {"run_id": run, "target_id": note["id"], "verdict": "unresolved", "comment": "검토 중"}}
        with self.assertRaises(ValueError):
            self.handle(review)
        ExplorerWorkspace(self.desk, owner="reviewer").handle(review)
        outcome = {"run_id": run, "target_id": note["id"], "comment": "현금 자료 확인"}
        self.assertTrue(self.handle({**review, "form": "outcome_form", "values": outcome})["added"])
        saved = self.handle(report)
        self.assertFalse(self.handle(report)["added"])
        current = self.handle({"op": "view", "widget": "report", "params": params})["html"]
        for text in (saved["id"], note["id"], "검토 중", "현금 자료 확인", run):
            self.assertIn(text, current)
        self.assertNotIn(saved["id"], self.desk.get("/finos/desk/report", {**params, "stage": "post"}))

    def test_fundless_and_private_proposal_catalogues(self):
        desk = WorkflowDesk(None, self.path.parent, self.home.parent / "empty", history=self.history)
        empty = ExplorerWorkspace(desk)
        self.assertEqual(empty.handle({"op": "catalog"})["funds"], [])
        self.assertTrue(empty.handle(_SAVE)["added"])
        with self.assertRaises(ValueError):
            empty.handle({"op": "view", "widget": "decision", "params": {}})
        funds, replay = self.private(proposal=True)
        private = WorkflowDesk(ResearchSources(funds, replay, local=False), self.path.parent,
                               self.home.parent / "private", history=self.history)
        catalog = ExplorerWorkspace(private).handle({"op": "catalog"})
        monitor, proposal = catalog["funds"][0]["stages"]
        self.assertEqual((monitor["id"], proposal["id"]), ("monitor", "proposal"))
        self.assertNotEqual(monitor["run_id"], proposal["run_id"])
        self.assertEqual(catalog["ideas"], [])
