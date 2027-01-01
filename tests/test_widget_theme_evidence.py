"""Synthetic team records only. Rendering must leave every archive and journal unchanged."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from tuna_farm import (
    idea_inbox,
    lab_log,
    product_ideas,
    theme_batch,
    theme_cases,
    theme_lab,
    theme_universe,
)
from tuna_farm import widget_theme_evidence as widget


class ThemeEvidenceWidgetTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.desk = SimpleNamespace(team_home=self.home, personal=False, idea_path=self.home / "ideas.sqlite",
                                    inbox_path=self.home / "notion.sqlite")

    def source(self, day="01", summary="원안 자료 <script>"):
        stamp = f"2026-04-{day}T11:30:00+09:00"
        rows = [
            {"source_id": "task", "kind": "task", "작업유형": "리서치", "title": "지침",
             "url": "https://www.notion.so/task", "edited_at": "2026-03-31T01:00:00Z"},
            {"source_id": "theme", "kind": "theme", "parent_id": "task", "title": "가상 테마",
             "url": "https://www.notion.so/theme", "edited_at": stamp, "summary": summary, "next": "원문 확인"},
        ]
        idea_inbox.ingest(self.desk.inbox_path, {"captured_at": stamp, "records": rows})
        return idea_inbox.select(self.desk.inbox_path, "theme")

    def batch(self, src, tag="첫 관찰"):
        case = {"code": "T01", "source": src, "title": src["title"], "source_id": src["source_id"],
                "source_version": src["version"], "shortfall": "누락 비중", "next": "운용사 자료 확인",
                "references": [], "proposal": {}, "us": "XX", "us_name": "가상 미국", "kr": "-", "kr_name": "-",
                "observations": {
                    "us": {"status": "ok", "currency": "USD", "members": [{"symbol": "XX"}],
                           "start": "2026-04-03", "end": "2026-04-07", "return_pct": 4, "max_drawdown_pct": -2.5},
                    "owns": {"status": "withheld", "diagnostics": ["시세 누락"]}}}
        body = {"method": "theme-observation-v1", "start": "2026-04-03", "as_of": "2026-04-08",
                "guide": idea_inbox.select(self.desk.inbox_path, "task"),
                "market": {"snapshot_id": tag, "first_seen_at": "2026-04-09T09:24:00Z", "audit_id": "audit-a",
                           "audit_status": "review"}, "instruments": {}, "cases": [case]}
        return theme_batch.save(self.desk, {**body, "id": lab_log.digest(body)})

    def save(self, source=None, key=""):
        item = {"title": "가상 제안", "investor_value": "분산", "idea_id": key, "save_record": True}
        return product_ideas.submit(self.desk.idea_path, "author", item, source=source)["idea_id"]

    def snapshot(self):
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.home.rglob("*") if p.is_file()}

    def test_empty_and_unverified_selections_never_create_records(self):
        self.assertIn("등록된 테마와 조사 후보가 없습니다", widget.render(self.desk, {}))
        for params in ({"idea_id": "T01"}, {"version": "1"}, {"idea_id": "idea-unknown"},
                       {"idea_id": "N0123456789"}, {"theme": "bad"}, {"experiment_id": "test"}):
            with self.subTest(params=params):
                self.assertIn("보류", widget.render(self.desk, params))
        self.assertEqual(list(self.home.iterdir()), [])

    def test_team_only_and_read_only(self):
        self.batch(self.source())
        self.desk.personal = True
        with patch.object(theme_cases, "_batch", side_effect=AssertionError):
            body = widget.render(self.desk, {"idea_id": "T01", "theme": "light"})
        self.assertIn('class="tf light"', body)
        self.assertNotIn("가상 테마", body)
        self.assertIn("비공개 팀", body)
        self.desk.personal = False
        before = self.snapshot()
        listing = widget.render(self.desk, {"theme": "light"})
        self.assertIn("가상 테마", listing)
        self.assertIn("누락 비중", listing)
        self.assertNotIn("원안 자료", listing)
        self.assertIn("보류", widget.render(self.desk, {"idea_id": "T01", "version": "2"}))
        body = widget.render(self.desk, {"idea_id": "t01"})
        for item in ("원안 자료 &lt;script&gt;", "시세 누락", "누락 비중", "사후 관찰", "가상 미국",
                     "USD", "+4.00%", "-2.50%", "2026-04-03 ~ 2026-04-07", "2026-04-09T09:24:00Z"):
            self.assertIn(item, body)
        self.assertNotIn("<script>", body)
        self.assertEqual(before, self.snapshot())

    def test_saved_proposal_uses_only_its_own_source_and_batch(self):
        batch = self.batch(self.source())
        citation, _ = theme_cases.draft(self.desk, theme_cases._token(batch, batch["cases"][0]))
        key = self.save(citation)
        new = self.source("02", "새 원문")
        self.batch(new, "새 시세")
        self.save(new, key)
        before = self.snapshot()
        with patch.object(theme_cases, "_batch", side_effect=AssertionError):
            old = widget.render(self.desk, {"idea_id": key, "version": "1"})
            latest = widget.render(self.desk, {"idea_id": key})
        self.assertIn("원안 자료", old)
        self.assertIn("첫 관찰", old)
        self.assertIn(batch["id"], old)
        self.assertNotIn("새 원문", old)
        self.assertNotIn("새 시세", old)
        self.assertIn("새 원문", latest)
        self.assertNotIn("새 시세", latest)
        for version in ("0", "-1", "3", "1.0"):
            self.assertIn("보류", widget.render(self.desk, {"idea_id": key, "version": version}))
        self.assertEqual(self.snapshot(), before)
        (self.home / "theme-review" / (batch["id"] + ".json")).write_text("{}", encoding="utf-8")
        lost = widget.render(self.desk, {"idea_id": key, "version": "1"})
        self.assertIn("원안 자료", lost)
        self.assertIn("보류", lost)
        self.assertNotIn("새 시세", lost)

    def test_candidate_separates_later_metrics_and_recovery_from_pinned_evidence(self):
        batch = self.batch(self.source())
        citation, _ = theme_cases.draft(self.desk, theme_cases._token(batch, batch["cases"][0]))
        key = self.save(citation)
        with (patch.object(widget.issuer_watch_view, "render", return_value="추가 기업 실적") as metrics,
              patch.object(widget.theme_recovery_view, "render", side_effect=ValueError) as recovery):
            current = widget.render(self.desk, {"idea_id": "T01"})
            self.assertIn("추가 기업 실적", current)
            self.assertIn("후속 조사본", current)
            self.assertIn("첫 관찰", current)
            saved = widget.render(self.desk, {"idea_id": key})
            self.assertIn("첫 관찰", saved)
            self.assertNotIn("추가 기업 실적", saved)
            metrics.assert_called_once()
            recovery.assert_called_once()

    def test_uncited_revision_does_not_inherit_earlier_original(self):
        key = self.save(self.source())
        self.save(key=key)
        body = widget.render(self.desk, {"idea_id": key})
        self.assertIn("2차", body)
        self.assertIn("보류", body)
        self.assertNotIn("원안 자료", body)

    def test_mismatched_source_blocks_only_the_dependent_observations(self):
        batch = self.batch(self.source())
        updated = self.source("02", "새 원문")
        citation = {**updated, "preview_version": batch["id"],
                    "preview_ref": theme_cases._token(batch, batch["cases"][0])}
        key = self.save(citation)
        body = widget.render(self.desk, {"idea_id": key})
        self.assertIn("새 원문", body)
        self.assertIn("보류", body)
        self.assertNotIn("첫 관찰", body)
        self.assertNotIn("원안 자료", body)

    def test_unverified_follow_up_does_not_hide_the_known_original(self):
        src = self.source()
        batch = self.batch(src)
        job = theme_lab.plan(src, batch["cases"][0], {})
        job.update(version="0" * 64, issue="다른 버전의 조사")
        root = theme_lab.home(self.home)
        plan = theme_universe.archive(root / "plans", {"jobs": [job], "batch": batch["id"]})
        theme_universe.save(root / "tasks.json", {"key": plan})
        body = widget.render(self.desk, {"idea_id": "T01"})
        self.assertIn("원안 자료", body)
        self.assertIn("첫 관찰", body)
        self.assertIn("보류", body)
        self.assertNotIn("다른 버전의 조사", body)

    def test_new_investigation_keeps_original_and_review_clocks_separate(self):
        src = self.source()
        job = theme_lab.plan(src, None, {})
        root = theme_lab.home(self.home)
        plan = theme_universe.archive(root / "plans", {"jobs": [job], "batch": ""})
        theme_universe.save(root / "tasks.json", {"key": plan})
        self.assertIn(job["code"], widget.render(self.desk, {}))
        params = {"idea_id": job["code"]}
        self.assertIn("조사 상태", widget.render(self.desk, params))
        report = {"ticket": job["ticket"], "version": job["version"], "complete": False,
                  "question": "검증 질문", "observed": "2026-05-08", "due": "2026-06-08",
                  "reason": "검증 이유", "next": "재검토", "sources": []}
        name = theme_universe.archive(root / "reports", report)
        theme_universe.save(root / "current" / (job["ticket"] + ".json"), {"key": name})
        before = self.snapshot()
        body = widget.render(self.desk, params)
        for item in (job["version"], job["as_of"], report["observed"], "대조 보류", "검증 질문"):
            self.assertIn(item, body)
        self.assertEqual(before, self.snapshot())
        self.assertNotIn("검증 질문", widget.render(self.desk, {**params, "version": "1"}))
        self.batch(src)
        self.assertIn("보류", widget.render(self.desk, params))
        self.assertNotIn("검증 질문", widget.render(self.desk, params))
