"""Synthetic proposal, theme, experiment and review projections in a temporary workspace."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from test_workflow_workspace import _IDEA, _TASK, _THEME

from tuna_farm import (
    idea_inbox,
    lab_log,
    product_ideas,
    proposal_score,
    theme_batch,
    theme_lab,
    theme_universe,
)
from tuna_farm.explorer_ideas import project
from tuna_farm.workflow_workspace import WorkflowDesk


class ExplorerIdeasTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.desk = WorkflowDesk(None, root / "pilot", root / "team", history=root / "history")

    def snapshot(self):
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.desk.team_home.rglob("*") if p.is_file()}

    def read(self, slug="inbox", **params):
        before = self.snapshot()
        data = project(self.desk, slug, params)
        self.assertEqual(before, self.snapshot())
        self.assertEqual(data, json.loads(json.dumps(data, allow_nan=False)))
        return data

    def ingest(self, task=_TASK, theme=_THEME):
        path = self.desk.inbox_path
        idea_inbox.ingest(path, {"captured_at": "2025-05-15T06:00:00Z", "records": [task, theme]})
        return idea_inbox.select(path, theme["source_id"])

    def batch(self):
        source = self.ingest()
        case = {"code": "T01", "source": source, "title": source["title"], "gate": "추가 확인", "score": 61,
                "status": source["status"], "observations": {"us": {"status": "ok"}}, "replay": None,
                "proposal": {"title": _IDEA["title"], "investor_value": _IDEA["investor_value"],
                             "next_check": "추가 공시 점검"}}
        body = {"method": "theme-observation-v1", "as_of": "2025-06-02", "cases": [case],
                "guide": idea_inbox.select(self.desk.inbox_path, _TASK["source_id"])}
        return theme_batch.save(self.desk, {**body, "id": lab_log.digest(body)})

    def test_private_only_and_query_boundary(self):
        for slug in ("inbox", "strategy", "validation", "incubation", "verdict"):
            self.assertEqual(self.read(slug), {"themes": [], "sources": [], "ideas": [], "selected": None})
        for name, params in (("unknown", {}), ("inbox", {"kind": "other"}), ("inbox", {"query": "시" * 257}),
                             ("strategy", {"experiment_id": "old"}), ("validation", {"theme": "public"})):
            with self.assertRaises(ValueError):
                project(self.desk, name, params)
        self.read(query="시" * 256)
        self.desk.personal = True
        with patch.object(idea_inbox, "read", side_effect=AssertionError), self.assertRaises(ValueError):
            project(self.desk, "inbox", {})

    def test_current_source_and_guide_required_for_themed_draft(self):
        batch = self.batch()
        page = self.read()
        theme, = page["themes"]
        self.assertEqual(theme["ref"], "T01-" + batch["id"][:8])
        self.assertEqual(theme["observation"], "타사만 관측")
        self.assertEqual(theme["draft"]["next_check"], "추가 공시 점검")
        self.assertEqual(self.read("strategy", idea_id="t01")["themes"], [theme])
        self.assertFalse(self.read("strategy", idea_id="t01", version="1")["themes"])
        self.assertEqual(self.read(kind="task")["themes"], [])
        source, = self.read(kind="theme", query="선정")["sources"]
        self.assertTrue(source["ref"].startswith("N-"))
        self.assertEqual(source["code"], "T01")
        with patch("tuna_farm.workflow_research._ref", return_value="N-duplicate"):
            self.assertEqual(self.read(query="선정")["sources"][0]["ref"], "")
        self.assertEqual(source["next_check"], _THEME["next"])
        self.assertNotIn("url", source)
        self.assertNotIn("source_id", source)
        self.assertEqual(self.read(idea_id="T01")["sources"][0]["code"], "T01")
        self.assertEqual(self.read(query="모르는 자료")["sources"], [])
        self.ingest(theme={**_THEME, "edited_at": "2025-05-03T00:00:00Z", "status": "변경"})
        updated = self.read(idea_id="T01")
        self.assertEqual(updated["sources"], [])
        self.assertEqual(updated["themes"][0]["ref"], "")
        self.assertEqual(updated["themes"][0]["draft"], {})

    def test_changed_guide_withholds_automatic_proposal_only(self):
        self.batch()
        self.ingest(task={**_TASK, "edited_at": "2025-05-03T00:00:00Z", "status": "변경"})
        page = self.read()
        self.assertEqual(page["themes"][0]["ref"], "")
        self.assertTrue(all(s["ref"] for s in page["sources"]))

    def test_notion_investigation_code_matches_both_plan_and_source(self):
        source = self.ingest()
        root = theme_lab.home(self.desk.team_home)
        row = {"version": source["version"], "code": "N0123456789", "original": False}
        pointer = theme_universe.archive(root / "plans", {"jobs": [row], "batch": ""})
        theme_universe.save(root / "tasks.json", {"key": pointer})
        source, = self.read("validation", idea_id=row["code"])["sources"]
        self.assertEqual(source["title"], _THEME["title"])
        self.ingest(theme={**_THEME, "edited_at": "2025-05-03T00:00:00Z"})
        self.assertFalse(self.read("validation", idea_id=row["code"])["sources"])

    def test_saved_versions_exclude_pilot_and_pin_reviews_to_one_revision(self):
        key = product_ideas.submit(self.desk.idea_path, "author", _IDEA)["idea_id"]
        product_ideas.submit(self.desk.idea_path, "author", {**_IDEA, "title": "파일럿", "idea_id": key},
                             evidence={"source": "pilot"})
        product_ideas.submit(self.desk.idea_path, "author", {**_IDEA, "title": "수정안", "idea_id": key})
        self.assertFalse(self.read(query="파일럿")["ideas"])
        summary, = self.read(query=_IDEA["title"])["ideas"]
        self.assertEqual(summary["title"], "수정안")
        self.assertEqual([v["version"] for v in summary["versions"]], [3, 1])
        self.assertEqual(len(summary["missing"]), 4)
        selected = {"idea_id": key, "version": "1"}
        criteria = {k: "3" for k, _, _ in proposal_score.CRITERIA}
        proposal_score.submit(self.desk, "reviewer", {**selected, **criteria, "rationale": "관측",
                              "contrary": "반론", "missing": "기간", "next_check": "재검토", "save_record": True})
        self.desk.submit("author", "/tuna-farm/desk/verdict", {**selected, "verdict": "hold", "rationale": "기간",
                         "next_check": "사업성 확인", "save_record": True})
        first = self.read("verdict", **selected)["selected"]
        self.assertEqual(first["title"], _IDEA["title"])
        self.assertEqual(first["scores"][0]["total"], 60)
        self.assertFalse(first["reviews"][0]["independent"])
        self.assertEqual(first["reviews"][0]["label"], "보류")
        self.assertEqual(first["reviews"][0]["next_check"], "사업성 확인")
        latest = self.read("verdict", idea_id=key)["selected"]
        self.assertEqual(latest["reviews"], [])
        self.assertEqual(latest["scores"], [])
        with self.assertRaises(ValueError):
            self.read("strategy", idea_id=key, version="2")

    def test_experiment_selection_and_frozen_rule(self):
        doc = Path(__file__).resolve().parents[1] / "docs" / "development-lab.md"
        example = doc.read_text(encoding="utf-8").split("```json", 1)[1].split("```", 1)[0]
        folder = self.desk.team_home / "study_inputs"
        folder.mkdir()
        (folder / "example.json").write_text(example, encoding="utf-8")
        data = {**_IDEA, "reference": "타사 분산형", "rule": "동일 비중",
                "counterargument": "비용 증가 시 기각", "next_check": "규칙별 비용 검토"}
        key = product_ideas.submit(self.desk.idea_path, "author", data)["idea_id"]
        selected = {"idea_id": key, "version": "1", "experiment_id": "trial-01"}
        self.desk.submit("author", "/tuna-farm/desk/study", {**selected, "source": "example", "save_record": True})
        summary = self.read("validation", **selected)["selected"]
        self.assertEqual(summary["missing"], [])
        experiment, = summary["experiments"]
        self.assertEqual(experiment["id"], selected["experiment_id"])
        self.assertEqual(experiment["method_id"], "")
        self.desk.submit("author", "/tuna-farm/desk/method", {**selected, "method_id": "test-one",
                         "operation": "freeze", "reason": "비용 검토", "save_record": True})
        frozen, = self.read("incubation", **selected)["selected"]["experiments"]
        self.assertEqual(frozen["method_id"], "test-one")
        self.assertEqual(frozen["status"], "방법론 고정")
        with self.assertRaises(ValueError):
            self.read("validation", idea_id=key, experiment_id="other")
