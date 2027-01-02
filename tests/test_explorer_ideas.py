"""Synthetic proposal, theme, experiment and review projections in a temporary workspace."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from test_workflow_workspace import _IDEA, _TASK, _THEME

from tuna_farm import (
    development_workspace,
    idea_inbox,
    lab_log,
    product_ideas,
    proposal_score,
    theme_batch,
    theme_lab,
    theme_universe,
    timing_basket,
    workflow_research,
)
from tuna_farm.explorer_ideas import project
from tuna_farm.workflow_workspace import WorkflowDesk


def _candidate(key="local-candidate"):
    stocks = [dict(symbol=s, name=f"가상 기업 {s}", role=f"공정 {n}", url=f"https://example.org/{s}")
              for n, s in enumerate(("AAA", "BBB", "CCC"), 1)]
    row = dict(key=key, stocks=stocks)
    if key == "local-candidate":
        row.update(title="가상 제조업", investor_value="공정별 분산", next_check="사업 보고서 확인")
    elif key == "ace-469150":
        row.update(title="국내 AI 반도체 분산형", brand="ACE AI반도체TOP3+")
    return row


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

    def curate(self, *rows):
        path = self.desk.team_home / "idea-candidates.json"
        path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")

    def test_curated_sources_keep_order_and_identity_without_importing_other_rows(self):
        theme = self.ingest()
        self.ingest(theme={**_THEME, "source_id": "topic-two", "title": "목록에서 제외"})
        original = self.read()
        self.assertNotIn("curated", original)
        self.assertEqual(len(original["sources"]), 3)
        task_id, theme_id = map(product_ideas.theme_id, (_TASK, theme))
        task = next(row for row in original["sources"] if row["idea_id"] == task_id)
        saved = workflow_research.save_proposal(self.desk, "owner", {**_IDEA, "source_ref": task["ref"]})
        rows = [_candidate(task_id), _candidate(), _candidate(theme_id), _candidate("ace-469150")]
        self.curate(*rows)
        view = self.read()
        self.assertTrue(view["curated"])
        self.assertEqual([s["kind"] for s in view["sources"]], ["task", "local", "theme", "sample"])
        self.assertEqual([s["stocks"] for s in view["sources"]], [r["stocks"] for r in rows])
        current, local, source, sample = view["sources"]
        self.assertEqual((current["idea_id"], current["ref"]), (saved["idea_id"], task["ref"]))
        self.assertTrue(current["saved"])
        self.assertEqual(source["idea_id"], theme_id)
        for row in (local, sample):
            self.assertTrue(row["idea_id"])
            self.assertTrue(row["ref"].startswith("C-"))
        self.assertNotEqual(local["idea_id"], sample["idea_id"])
        self.assertNotEqual(local["ref"], sample["ref"])

    def test_curated_list_cannot_restore_a_withdrawn_source_from_its_dated_case(self):
        self.batch()
        self.curate(_candidate(product_ideas.theme_id(_THEME)), _candidate())
        self.assertEqual([r["kind"] for r in self.read()["sources"]], ["theme", "local"])
        withdrawn = {**_TASK, "작업유형": "기타", "edited_at": "2025-05-04T00:00:00Z"}
        idea_inbox.ingest(self.desk.inbox_path, {"captured_at": "2025-05-15T06:00:00Z", "records": [withdrawn]})
        view = self.read()
        self.assertEqual([r["kind"] for r in view["sources"]], ["local"])
        self.assertEqual(view["themes"], [])

    def test_curated_case_uses_its_saved_basket_when_opened_by_code(self):
        self.batch()
        key = product_ideas.theme_id(_THEME)
        self.curate(_candidate(key))
        source, = self.read()["sources"]
        workflow_research.save_basket(self.desk, "owner", self.basket(), "별도 저장",
                                      idea_id=key, source_ref=source["ref"])
        evidence = self.read(idea_id="T01")
        saved, = evidence["ideas"]
        self.assertEqual((saved["id"], saved["version"]), (key, 1))
        self.assertTrue(saved["basket"]["members"])
        self.assertEqual(evidence["sources"][0]["stocks"], source["stocks"])

    def test_local_candidate_save_preserves_identity_and_rejects_changed_reference(self):
        candidate = _candidate()
        self.curate(candidate)
        row, = self.read()["sources"]
        self.assertFalse(self.desk.idea_path.exists())
        draft = {**_IDEA, "source_ref": row["ref"]}
        saved = workflow_research.save_proposal(self.desk, "owner", draft)
        self.assertEqual(saved["idea_id"], row["idea_id"])
        self.assertEqual(product_ideas.read(self.desk.idea_path, {})["ideas"], [])
        candidate["stocks"][0]["role"] = "공정 변경"
        self.curate(candidate)
        updated, = self.read()["sources"]
        self.assertTrue(updated["saved"])
        self.assertEqual(updated["idea_id"], row["idea_id"])
        self.assertNotEqual(updated["ref"], row["ref"])
        first = development_workspace._ideas(self.desk)[saved["idea_id"]][1]
        self.assertEqual(first["source"]["stocks"], row["stocks"])
        before = self.snapshot()
        with self.assertRaises(ValueError):
            workflow_research.save_proposal(self.desk, "owner", draft)
        self.assertEqual(self.snapshot(), before)

    def test_invalid_curated_stocks_withhold_candidates_without_hiding_saved_ideas(self):
        source = self.ingest()
        saved = workflow_research.save_proposal(self.desk, "owner", _IDEA)
        a, b, c = _candidate()["stocks"]
        for stocks in ([a, b], [a, b, c, dict(c, symbol="DDD")], [a, b, dict(c, symbol="AAA")],
                       [a, b, dict(c, url="javascript:void(0)")], [a, b, dict(c, url="http://example.org")]):
            with self.subTest(stocks=stocks):
                self.curate(_candidate(product_ideas.theme_id(source)), dict(_candidate(), stocks=stocks))
                view = self.read()
                self.assertTrue(view["curated"])
                self.assertEqual(view["sources"], [])
                self.assertEqual([row["id"] for row in view["ideas"]], [saved["idea_id"]])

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
            view = self.read(slug)
            if slug == "inbox":
                demos = view.pop("demos")
                self.assertEqual(set(demos), {"cyber", "semiconductor"})
                self.assertTrue(all(not choices[0]["saved"] for choices in demos.values()))
            self.assertEqual(view, {"themes": [], "sources": [], "ideas": [], "selected": None})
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

    def test_one_theme_id_from_preview_through_updated_source_and_manual_revision(self):
        self.batch()
        preview, = self.read()["themes"]
        original, = self.read(kind="theme")["sources"]
        self.assertFalse(original["saved"])
        self.assertFalse(self.desk.idea_path.exists())
        self.assertEqual(original["idea_id"], preview["idea_id"])
        first = workflow_research.save_proposal(self.desk, "author", {**_IDEA, "source_ref": preview["ref"]})
        self.assertEqual(first["idea_id"], original["idea_id"])
        self.ingest(theme={**_THEME, "edited_at": "2025-05-03T00:00:00Z", "title": "편집된 자료"})
        updated, = self.read(kind="theme")["sources"]
        self.assertNotEqual(updated["ref"], original["ref"])
        self.assertTrue(updated["saved"])
        self.assertEqual(updated["idea_id"], original["idea_id"])
        data = {**_IDEA, "source_ref": updated["ref"], "title": "수정한 가설"}
        second = workflow_research.save_proposal(self.desk, "other", data)
        self.assertFalse(workflow_research.save_proposal(self.desk, "other", data)["added"])
        self.assertEqual((second["idea_id"], second["version"]), (first["idea_id"], 2))
        third = workflow_research.save_proposal(self.desk, "author", {**_IDEA, "idea_id": first["idea_id"]})
        self.assertEqual(third["version"], 3)
        rows = development_workspace._ideas(self.desk)[first["idea_id"]]
        self.assertEqual(rows[1]["source"]["title"], _THEME["title"])
        self.assertEqual(rows[2]["source"]["title"], "편집된 자료")
        self.assertNotIn("source", rows[3])
        linked = workflow_research.save_basket(self.desk, "author", self.basket(), _IDEA["title"],
                                               idea_id=first["idea_id"], version="3")
        self.assertEqual((linked["idea_id"], linked["version"]), (first["idea_id"], 4))
        request = timing_basket.read_basket(self.desk, first["idea_id"], "4", "")
        self.assertEqual(request["theme_basket"], self.basket())
        self.assertEqual(request["experiments"], [])
        self.assertNotIn("theme_basket", timing_basket.read_basket(self.desk, first["idea_id"], "3", ""))
        other = self.ingest(theme={**_THEME, "source_id": "topic-two"})
        self.assertNotEqual(product_ideas.theme_id(other), first["idea_id"])
        self.assertFalse((self.desk.team_home / "development_lab.sqlite").exists())

    def test_existing_theme_identity_preserved_and_ambiguous_history_not_merged(self):
        source = self.ingest()
        draft = {k: _IDEA.get(k, "") for k in product_ideas._FIELDS}
        event = ("old", "draft", {**draft, "source": source})
        lab_log.append(self.desk.idea_path, "live", "legacy", "owner", [event])
        item, = self.read(kind="theme")["sources"]
        self.assertEqual(item["idea_id"], "legacy")
        data = {**_IDEA, "source_ref": item["ref"], "title": "수정"}
        self.assertEqual(workflow_research.save_proposal(self.desk, "owner", data)["idea_id"], "legacy")
        lab_log.append(self.desk.idea_path, "live", "other", "owner", [event])
        item, = self.read(kind="theme")["sources"]
        self.assertEqual(set(item["choices"]), {"legacy", "other"})
        self.assertFalse(item["idea_id"])
        before = self.snapshot()
        with self.assertRaises(ValueError):
            workflow_research.save_proposal(self.desk, "owner", data)
        self.assertEqual(before, self.snapshot())

    def test_private_inbox_keeps_four_counts_and_same_identity_after_source_update(self):
        self.ingest()
        original, = self.read(kind="theme")["sources"]
        result = workflow_research.save_proposal(self.desk, "author", {**_IDEA, "source_ref": original["ref"]})
        self.ingest(theme={**_THEME, "edited_at": "2025-05-03T00:00:00Z", "title": "후속 자료"})
        page = workflow_research.inbox(self.desk, {})
        for label in ("테마 후보", "리서치 작업", "저장한 제안", "작성 중인 제안"):
            self.assertIn(label + " <b>1건</b>", page)
        filtered = workflow_research.inbox(self.desk, {"query": "후속 자료"})
        self.assertIn(result["idea_id"], filtered)
        self.assertNotIn(_IDEA["investor_value"], filtered)

    def basket(self):
        members = [{"symbol": "XX", "name": "가상 설계사", "isin": "US0000000001", "mic": "XNAS", "listing_id": 10},
                   {"symbol": "YY", "name": "가상 <회사>", "isin": "US0000000002", "mic": "XNYS", "listing_id": 11}]
        return {"as_of": "2025-05-02", "snapshot": "a"*64, "window": 126, "members": members}

    def test_basket_membership_pinned_to_version_not_changed_by_text_edits(self):
        basket = self.basket()

        def save(value, **selection):
            return workflow_research.save_basket(self.desk, "owner", value, "가상 설계 테마", **selection)

        key = save(basket)["idea_id"]
        self.assertFalse(save(basket)["added"])
        self.assertEqual(product_ideas.read(self.desk.idea_path, {})["ideas"], [])
        current = self.read("strategy", idea_id=key)["selected"]
        summary = self.read()["ideas"][0]["basket"]
        self.assertEqual(summary, current["basket"])
        self.assertEqual(set(summary), {"period", "as_of", "members"})
        self.assertEqual(current["basket"]["period"], "6개월")
        self.assertEqual(current["basket"]["members"][0], {"symbol": "XX", "name": "가상 설계사"})
        page = development_workspace.render(self.desk, "strategy", {"idea_id": key})
        self.assertIn("가상 &lt;회사&gt; (YY)", page)
        self.assertNotIn("가상 <회사>", page)
        revised = {**basket, "members": basket["members"][:1]}
        second = save(revised, idea_id=key, version="1")
        self.assertEqual((second["idea_id"], second["version"]), (key, 2))
        self.assertFalse(save(revised, idea_id=key, version="1")["added"])
        fields = {**_IDEA, "idea_id": key}
        self.desk.submit("owner", "/tuna-farm/desk/ideas", fields)
        workflow_research.save_proposal(self.desk, "owner", fields, base_version="1")
        versions = development_workspace._ideas(self.desk)[key]
        for version, expected in enumerate((basket, revised, revised, basket), 1):
            self.assertEqual(versions[version]["basket"], expected)
            proposal = timing_basket._proposal(self.desk, key, str(version))
            self.assertEqual(development_workspace._draft_ref(proposal),
                             development_workspace._draft_ref(versions[version]))
        self.assertFalse((self.desk.team_home / "development_lab.sqlite").exists())

    def test_basket_rejects_forged_members_or_missing_revision_without_writing(self):
        b = self.basket()
        m = b["members"][0]
        for modified in ({"members": []}, {"members": [m, m]}, {"members": [dict(m, score=7)]},
                         {"members": [dict(m, listing_id=False)]}, {"snapshot": ""}, {"weight": "other"},
                         {"as_of": "2025-02-29"}, {"window": 42}):
            with self.assertRaises(ValueError):
                workflow_research.save_basket(self.desk, "owner", {**b, **modified}, "가상")
        for selection in (dict(idea_id="unknown"), dict(version="1"), dict(idea_id="unknown", version="1")):
            with self.assertRaises(ValueError):
                workflow_research.save_basket(self.desk, "owner", b, "가상", **selection)
        with self.assertRaises(ValueError):
            workflow_research.save_proposal(self.desk, "owner", {**_IDEA, "basket": b})
        self.desk.personal = True
        with self.assertRaises(ValueError):
            workflow_research.save_basket(self.desk, "owner", b, "가상")
        self.assertFalse(self.desk.idea_path.exists())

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
