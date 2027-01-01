"""Independent scoring uses temporary proposals and no market or team records."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from tuna_farm import product_ideas
from tuna_farm import proposal_score as scores


class ProposalScoreTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.desk = SimpleNamespace(team_home=self.root, personal=False, idea_path=self.root / "ideas.sqlite")
        self.proposal = {"title": "합성 제안", "investor_value": "산업 집중 완화", "save_record": True}
        self.key = product_ideas.submit(self.desk.idea_path, "author", self.proposal)["idea_id"]
        self.evaluation = {"idea_id": self.key, "version": "1", "market": 3, "investor": "3",
                           "difference": 3, "assets": 3, "construction": 3, "rationale": "구성 종목 확인",
                           "contrary": "업종 집중이 남음", "missing": "이전 편입 이력", "next_check": "비중 확인",
                           "save_record": True}

    def save(self, actor="reviewer", **changes):
        return scores.submit(self.desk, actor, {**self.evaluation, **changes})

    def test_weights_medians_half_up_and_priority_thresholds(self):
        self.assertEqual(scores.CRITERIA, [("market", "시장·시점", 25), ("investor", "투자자 목적", 20),
                                          ("difference", "기존 상품 대비 차별점", 25), ("assets", "기업·기초자산", 15),
                                          ("construction", "ETF 구성 적합성", 15)])
        self.assertEqual(scores.total([1] * 5), 20)
        self.assertEqual(scores.total([5] * 5), 100)
        self.assertEqual(scores.total([3.5, 3, 3, 3, 3]), 63)  # 62.5 rounds once, at the end.
        self.assertEqual(scores.total([3.5, 3, 3.5, 3, 3]), 65)
        for points, label in ((54, "보류·종료 검토"), (55, "짧은 확인"), (69, "짧은 확인"), (70, "개발 우선 검토")):
            self.assertEqual(scores.band(points), label)
        for bad in ([0] * 5, [6] * 5, [4] * 4, [2] * 6, [True] * 5, [float("nan")] * 5, [3.2] * 5):
            with self.assertRaises(ValueError):
                scores.total(bad)

    def test_form_requires_explicit_ratings_and_save(self):
        form = scores.form()
        self.assertEqual(form["endpoint"], "tuna-farm/desk/score")
        fields = {f["paramName"]: f for f in form["inputParams"]}
        self.assertEqual(set(fields), self.evaluation.keys() | {"handoff_owner", "effort"})
        self.assertIs(fields["save_record"]["value"], True)
        for key, _, _ in scores.CRITERIA:
            self.assertIsNone(fields[key]["value"])
            self.assertEqual([v["value"] for v in fields[key]["options"]], list("12345"))

    def test_no_self_scores_forged_assignments_or_invalid_drafts(self):
        for change in ({"version": ""}, {"version": 2}, {"version": True}, {"idea_id": "D-preview"},
                       {"save_record": 1}, {"save_record": False}, {"owner": "other"}, {"approved": True},
                       {"market": 5.0}, {"investor": "01"}, {"difference": 0}, {"assets": 6},
                       {"construction": True}, {"rationale": ""}, {"contrary": " "}, {"missing": ""},
                       {"next_check": None}, {"handoff_owner": []}, {"effort": "길" * 161}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.save(**change)
        for field in self.evaluation:
            with self.subTest(field=field), self.assertRaises(ValueError):
                scores.submit(self.desk, "reviewer", {k: v for k, v in self.evaluation.items() if k != field})
        with self.assertRaisesRegex(ValueError, "작성자"):
            self.save("AUTHOR")
        legacy = product_ideas.submit(self.desk.idea_path, "author", self.proposal, evidence="P9-old")
        with self.assertRaises(ValueError):
            self.save(idea_id=legacy["idea_id"])
        self.assertIn("평가자 0명", scores.render(self.desk, self.key, 1))
        self.assertFalse((self.root / "proposal_scores.sqlite").exists())

    def test_no_reads_or_writes_in_personal_or_non_team_workspaces(self):
        self.save()
        for desk in (SimpleNamespace(personal=True, team_home=self.root),
                     SimpleNamespace(personal=False, team_home=None), SimpleNamespace()):
            with self.assertRaises(ValueError):
                scores.submit(desk, "other", self.evaluation)
            self.assertEqual(scores.render(desk, self.key, 1), "")
            self.assertEqual(scores.history(desk, self.key, 1), [])
        self.desk.team_home = self.root / "different"
        with self.assertRaises(ValueError):
            self.save("other")
        self.assertFalse(self.desk.team_home.exists())

    def test_retries_history_and_no_authority(self):
        first = self.save()
        self.assertTrue(first["added"])
        self.assertEqual((first["total"], first["band"]), (60, "짧은 확인"))
        snapshot = scores.history(self.desk, self.key, 1)
        second = self.save(version=1, market="3", handoff_owner="", effort="")
        self.assertFalse(second["added"])
        self.assertEqual(first["id"], second["id"])
        self.save(market=5, difference=5, rationale="추가 근거")
        self.assertFalse(self.save()["added"])
        history = scores.history(self.desk, self.key, "1")
        self.assertEqual(history[:1], snapshot)
        self.assertEqual(len(history), 2)
        self.assertIn("80 / 100점 · 개발 우선 검토", scores.render(self.desk, self.key, 1))
        self.assertEqual({p.name for p in self.root.iterdir()}, {"ideas.sqlite", "proposal_scores.sqlite"})
        self.assertEqual(len(product_ideas.read(self.desk.idea_path, {})["ideas"][0]["versions"]), 1)

    def test_disagreement_visibility_escaped_reasons_and_latest_per_reviewer(self):
        self.save(market=1, rationale="좁은 노출 <근거>", handoff_owner="<검토자>", effort="2시간")
        self.save("other", market=4, rationale="시장 범위 확대")
        html = scores.render(self.desk, self.key, 1)
        for part in ("평가자 2명", "2.5점", "58 / 100점", "논의 필요 · 3점 차", "좁은 노출 &lt;근거&gt;",
                     "시장 범위 확대", "업종 집중이 남음", "이전 편입 이력", "&lt;검토자&gt;", "2시간", "비중 확인"):
            self.assertIn(part, html)
        self.assertNotIn("<검토자>", html)
        self.save("reviewer", market=2, rationale="재확인")
        self.assertIn("논의 필요 · 2점 차", scores.render(self.desk, self.key, 1))
        self.save("REVIEWER", market=3, rationale="새 자료 확인")
        html = scores.render(self.desk, self.key, 1)
        self.assertIn("평가자 2명", html)
        self.assertIn("63 / 100점", html)
        self.assertIn("평가 이력 4건", html)
        self.assertNotIn("논의 필요", html)
        self.assertIn("좁은 노출", html)

    def test_item_medians_are_not_medians_of_totals_and_do_not_follow_revisions(self):
        self.save("one", market=5)
        self.save("two", investor=5)
        self.save("three", assets=5)
        self.assertIn("60 / 100점", scores.render(self.desk, self.key, 1))
        product_ideas.submit(self.desk.idea_path, "one", {**self.proposal, "idea_id": self.key, "title": "다음 버전"})
        self.assertFalse(scores.history(self.desk, self.key, 2))
        with self.assertRaises(ValueError):
            self.save("one", version=2)
        self.save("other", version=2, rationale="두 번째 제안 평가")
        self.assertNotIn("두 번째 제안 평가", scores.render(self.desk, self.key, 1))
        self.assertIn("두 번째 제안 평가", scores.render(self.desk, self.key, 2))
