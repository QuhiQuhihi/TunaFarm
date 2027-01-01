"""The Explorer evidence panel reads one revision and never merges different experiments."""
import unittest

import test_development_workspace as fixtures
from tuna_farm import development_workspace as development
from tuna_farm import lab_demo, product_ideas, proposal_score


class ExplorerEvaluationTest(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.DevelopmentTest()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()

    def test_single_study_includes_failures_and_forward_once(self):
        c = self.case
        c.create()
        self.assertEqual(c.run_study()["failed"], 1)
        initial = development.render_evaluation(c.desk, c.selection)
        self.assertNotIn("미사용 구간과 모의 운용", initial)
        self.assertNotIn("출시 검토", initial)
        development.submit_method(c.desk, "analyst", c.method)
        for action, start, count in (("oos", 30, 6), ("forward", 36, 4)):
            sample = lab_demo.sample_step("independent", action, start, count)
            c.write(action, {**sample, "identity": c.origin})
            result = development.submit_method(c.desk, "analyst", {
                **c.method, "operation": action, "source": action, "reason": ""})
            self.assertEqual(result["status"], action)

        def snapshot():
            return {p.name: p.read_bytes() for p in c.home.glob("*.sqlite")}

        before = snapshot()
        page = development.render_evaluation(c.desk, {**c.selection, "theme": "light"})
        self.assertEqual(snapshot(), before)
        for text in ("검증과 판단", "후보별 비용과 제약", "성과와 과적합 진단", "실험 이력과 실패 사유",
                     "미사용 구간과 모의 운용", "출시 검토", "최신 관측과 검토 기록 확인 필요", c.draft["rule"]):
            self.assertEqual(page.count(text), 1, text)
        for text in ("independent", "실패 1", "DSR", "PSR", "PBO", "과거 자료 재현", "표본 외",
                     "비용 차감", "편도", 'class="tf light"'):
            self.assertIn(text, page)
        self.assertNotIn("<form", page)

    def test_proposal_and_study_reviews_keep_their_scope_across_revisions(self):
        c = self.case
        c.create()
        development.submit(c.desk, "writer", {**c.review, "rationale": "공통 근거"})
        proposal_score.submit(c.desk, "reviewer", {
            **c.selection, **{k: "3" for k, _, _ in proposal_score.CRITERIA}, "save_record": True,
            "rationale": "독립 근거", "contrary": "반대 의견", "missing": "추가 자료", "next_check": "추가 검증"})
        draft = development.render_evaluation(c.desk, c.selection)
        self.assertIn("등록된 실험 없음", draft)
        self.assertIn("제안 전체", draft)
        self.assertIn("60점", draft)
        self.assertEqual(draft.count("독립 근거"), 1)
        c.run_study()
        development.submit_study(c.desk, "analyst", {**c.register, "experiment_id": "alternate"})
        for exp, rationale in (("independent", "검토 <img>"), ("alternate", "대체 근거")):
            development.submit(c.desk, "reviewer", {**c.review, "experiment_id": exp, "rationale": rationale})
        overview = development.render_evaluation(c.desk, c.selection)
        self.assertNotIn("후보별 비용과 제약", overview)
        for text in ("실험을 선택", "대체 근거", "공통 근거", "실험 independent", "실험 alternate"):
            self.assertIn(text, overview)
        selected = {**c.selection, "experiment_id": "independent"}
        page = development.render_evaluation(c.desk, selected)
        for text in ("공통 근거", "제안 전체", "검토 &lt;img&gt;", "번 기록까지", "독립 근거"):
            self.assertEqual(page.count(text), 1, text)
        for text in ("대체 근거", "alternate", "<img>"):
            self.assertNotIn(text, page)
        key = c.selection["idea_id"]
        product_ideas.submit(c.desk.idea_path, "writer", {**c.draft, "idea_id": key, "rule": "새 규칙"})
        latest = development.render_evaluation(c.desk, {"idea_id": key})
        for text in ("공통 근거", "독립 근거", "independent"):
            self.assertNotIn(text, latest)
        with self.assertRaises(ValueError):
            development.render_evaluation(c.desk, {**selected, "version": "2"})
        self.assertEqual(development.render_evaluation(c.desk, selected), page)

    def test_latest_scores_only_in_median_and_every_note_once(self):
        c = self.case
        c.create()
        for owner, rating in (("one", "1"), ("two", "3"), ("one", "4")):
            proposal_score.submit(c.desk, owner, {
                **c.selection, **{k: rating for k, _, _ in proposal_score.CRITERIA}, "save_record": True,
                "rationale": "독립 근거 " + rating, "contrary": "반대 의견", "missing": "추가 자료", "next_check": "확인"})
        page = development.render_evaluation(c.desk, c.selection)
        for text in ("평가자 2명", "70 / 100점", "독립 근거 1", "독립 근거 3", "독립 근거 4"):
            self.assertEqual(page.count(text), 1, text)

    def test_validation_fallback_and_private_boundary(self):
        c = self.case
        for params in ({}, {"idea_id": "T01"}):
            self.assertEqual(development.render_evaluation(c.desk, params),
                             development.render(c.desk, "validation", params))
        self.assertFalse(c.desk.idea_path.exists())
        c.create()
        for invalid in ({"version": False}, {"theme": "other"}, {"experiment_id": "absent"}, {"save_record": True}):
            with self.assertRaises(ValueError):
                development.render_evaluation(c.desk, {**c.selection, **invalid})
        c.desk.personal = True
        with self.assertRaises(ValueError):
            development.render_evaluation(c.desk, c.selection)
