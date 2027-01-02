"""A stock SVD attachment stays with its original intake ID and proposal version."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tuna_farm import (
    development_workspace,
    explorer_ideas,
    idea_inbox,
    lab_log,
    product_ideas,
    timing_basket,
    workflow_research,
)
from tuna_farm.workflow_workspace import WorkflowDesk


class SvdIdeaLinkTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.desk = WorkflowDesk(None, root / "pilot", root / "team", history=root / "history")
        self.task = dict(source_id="private-task", title="가상 사이버 보안 / 조사 - 양자 내성 암호",
                         kind="task", 작업유형="리서치", url="https://www.notion.so/task",
                         edited_at="2025-02-02T00:00:00Z", summary="내부 가설")
        self.theme = dict(source_id="private-theme", parent_id=self.task["source_id"], title="가상 사이버 보안",
                          kind="theme", url="https://www.notion.so/theme", edited_at=self.task["edited_at"])
        self.ingest(self.task, self.theme)
        self.choice, = explorer_ideas.intake_choices(self.desk, "사이버보안 양자내성암호")
        self.basket = dict(method="stock_pc1", window=504, seeds=["XX", "YY", "ZZ"], start="2024-01-02",
                           as_of="2026-01-02", snapshot="f"*64, market_corr=.92, tracking_error=.042, eligible=85,
                           members=[dict(symbol="AA", name="가상 설계사", isin="US0000000001", mic="XNAS", listing_id=1),
                                    dict(symbol="BB", name="가상 제조사", isin="US0000000002", mic="XNYS", listing_id=2)])

    def ingest(self, *sources):
        idea_inbox.ingest(self.desk.inbox_path, dict(captured_at="2025-03-01T00:00:00Z", records=list(sources)))

    def save(self, *, choice=None, **updates):
        source = choice or self.choice
        return workflow_research.save_basket(self.desk, "author", {**self.basket, **updates}, "가상 상품",
                                             source_ref=source["ref"], idea_id=source["idea_id"],
                                             version=source["version"])

    def weighted(self, **changes):
        params = dict(method="stock_pc1_weighted", weighting="optimized", seeds=["AA", "YY", "ZZ"],
                      seed_pct=30, weights=[.3, .7], equal_te=.06, optimized_te=.042)
        return {**params, **changes}

    def test_demo_choices_reuse_the_real_task_and_a_separate_stable_local_identity(self):
        demos = explorer_ideas.demo_choices(self.desk)
        self.assertEqual(demos["cyber"], [self.choice])
        chip, = demos["semiconductor"]
        self.assertEqual((chip["kind"], chip["ref"], chip["version"]), ("demo", "demo-semiconductor", ""))
        self.assertNotEqual(chip["idea_id"], self.choice["idea_id"])
        self.assertEqual(set(chip), set(self.choice))
        self.assertFalse(self.desk.idea_path.exists())
        with self.assertRaises(ValueError):
            self.save(choice={**chip, "ref": "demo-cyber"}, **self.weighted())
        with self.assertRaises(ValueError):
            self.save(choice={**chip, "ref": "demo-unknown"}, **self.weighted())
        for case in (chip, self.choice):
            first = self.save(choice=case, **self.weighted())
            self.assertEqual((first["idea_id"], first["version"]), (case["idea_id"], 1))
            self.assertFalse(self.save(choice=case, **self.weighted())["added"])
            workflow_research.save_proposal(self.desk, "analyst", dict(
                idea_id=case["idea_id"], title="새 이름", investor_value="수정된 가설", save_record=True), base_version="1")
        self.ingest(dict(self.task, title="원본 이름 변경", edited_at="2025-02-12T00:00:00Z"))
        raw = self.desk.idea_path.read_bytes()
        choices = explorer_ideas.demo_choices(self.desk)
        self.assertEqual(raw, self.desk.idea_path.read_bytes())
        for key, case in (("cyber", self.choice), ("semiconductor", chip)):
            selected, = choices[key]
            self.assertEqual(selected["idea_id"], case["idea_id"])
            self.assertEqual((selected["title"], selected["version"], selected["saved"]), ("새 이름", "2", True))
            self.assertNotIn("source_id", selected)
            self.assertEqual(self.save(choice=selected, **self.weighted(seed_pct=0, weights=[0., 1.]))["version"], 3)
        self.assertNotIn("노션 원문", workflow_research.inbox(self.desk, {"idea_id": chip["idea_id"]}))
        self.assertEqual(product_ideas.read(self.desk.idea_path, {})["ideas"], [])
        self.assertFalse((self.desk.team_home / "development_lab.sqlite").exists())

    def test_demo_fallback_and_exact_theme_only(self):
        self.ingest(dict(self.task, title="다른 리서치", edited_at="2025-02-12T00:00:00Z"),
                    dict(self.theme, title="반도체 설계 장비", edited_at="2025-02-12T00:00:00Z"))
        demos = explorer_ideas.demo_choices(self.desk)
        cyber, = demos["cyber"]
        chip, = demos["semiconductor"]
        self.assertEqual((cyber["ref"], chip["ref"]), ("demo-cyber", "demo-semiconductor"))
        self.ingest(dict(self.task, title="다른 리서치", edited_at="2025-02-12T00:00:00Z"),
                    dict(self.theme, title="반도체-설계", edited_at="2025-02-13T00:00:00Z"))
        current, = explorer_ideas.demo_choices(self.desk)["semiconductor"]
        theme, = explorer_ideas.intake_choices(self.desk, "반도체설계")
        self.assertEqual(current, theme)
        with self.assertRaises(ValueError):
            self.save(choice=chip, **self.weighted())
        self.assertFalse(self.desk.idea_path.exists())
        self.assertEqual(self.save(choice=cyber, **self.weighted())["idea_id"], cyber["idea_id"])
        self.desk.personal = True
        with self.assertRaises(ValueError):
            explorer_ideas.demo_choices(self.desk)

    def test_weighting_switch_preserves_earlier_rules_weights_and_zeros(self):
        key = self.save()["idea_id"]
        changes = (self.weighted(seed_pct=100, weights=[1, 0]),
                   self.weighted(seed_pct=100, weighting="equal", weights=[.5, .5], tracking_error=.06),
                   self.weighted(seeds=["AA", "BB", "YY"], weights=[.7, .3]),
                   self.weighted(seeds=["XX", "YY", "ZZ"], weights=[.7, .3]))
        for n, change in enumerate(changes, 2):
            choice, = explorer_ideas.demo_choices(self.desk)["cyber"]
            self.assertEqual(self.save(choice=choice, **change)["version"], n)
        rows = development_workspace._ideas(self.desk)[key]
        self.assertIn("동일비중", rows[1]["rule"])
        self.assertIn("최소화", rows[2]["rule"])
        self.assertIn("동일비중", rows[3]["rule"])
        for n, change in enumerate(({}, *changes), 1):
            proposal = explorer_ideas.project(self.desk, "inbox", {"idea_id": key, "version": str(n)})["selected"]
            for field, value in change.items():
                self.assertEqual(proposal["basket"][field], value)
            self.assertEqual(timing_basket.read_basket(self.desk, key, str(n), "")["theme_basket"],
                             {**self.basket, **change})
        page = development_workspace.render(self.desk, "strategy", {"idea_id": key, "version": "2"})
        for text in ("추적오차 최적화 바스켓", "100.00%", ">0.00%", "4.20%", "6.00%"):
            self.assertIn(text, page)
        overview = explorer_ideas.project(self.desk, "inbox", {})
        self.assertEqual(overview["ideas"][0]["basket"], proposal["basket"])
        self.assertEqual(overview["demos"], explorer_ideas.demo_choices(self.desk))

    def test_six_month_revision_preserves_the_original_120_session_basket(self):
        original = self.save(window=120, start="2025-07-14")
        choice, = explorer_ideas.demo_choices(self.desk)["cyber"]
        revised = self.save(choice=choice, window=126, start="2025-07-03")
        key = original["idea_id"]
        self.assertEqual((revised["idea_id"], revised["version"]), (key, 2))
        for version, window, label in (("1", 120, "6개월 (기존)"), ("2", 126, "6개월")):
            proposal = explorer_ideas.project(self.desk, "inbox", {"idea_id": key, "version": version})["selected"]
            self.assertEqual(proposal["basket"]["period"], label)
            self.assertEqual(timing_basket.read_basket(self.desk, key, version, "")["theme_basket"]["window"], window)

    def test_new_quarterly_attachment_keeps_the_daily_version_and_analyst_rules(self):
        key = self.save(**self.weighted())["idea_id"]
        before = development_workspace._ideas(self.desk)[key][1]
        choice, = explorer_ideas.demo_choices(self.desk)["cyber"]
        changes = self.weighted(method="stock_pc1_quarterly", tracking_error=.04, optimized_te=.04)
        self.assertEqual(self.save(choice=choice, **changes)["version"], 2)
        versions = development_workspace._ideas(self.desk)[key]
        self.assertEqual(versions[1], before)
        self.assertIn("매일", versions[1]["rule"])
        self.assertIn("분기 리밸런싱", versions[2]["rule"])
        summary = explorer_ideas.project(self.desk, "inbox", {})["ideas"][0]["basket"]
        self.assertEqual(summary["method"], "stock_pc1_quarterly")
        self.assertEqual(summary["tracking_error"], .04)
        workflow_research.save_proposal(self.desk, "author", dict(
            idea_id=key, title="검토안", investor_value="수정된 가설", rule="분기 조정 수요 검토", save_record=True))
        choice, = explorer_ideas.demo_choices(self.desk)["cyber"]
        self.assertEqual(self.save(choice=choice, **changes)["version"], 4)
        self.assertEqual(development_workspace._ideas(self.desk)[key][4]["rule"], "분기 조정 수요 검토")

    def test_invalid_weighted_attachments_never_write(self):
        for change in (dict(weighting="other"), dict(seed_pct=True), dict(seed_pct=30.), dict(seed_pct=-1),
                       dict(seed_pct=101), dict(weights=[.2, .8]), dict(weights=[.3, .6]), dict(weights=[1.]),
                       dict(weights=[float("nan"), .7]), dict(weights=[1.01, -.01]), dict(weights=[True, 0]),
                       dict(weights="bad"), dict(equal_te=float("inf")), dict(optimized_te=-.1),
                       dict(optimized_te=None), dict(tracking_error=.06), dict(weighting="equal", tracking_error=.06)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.save(**self.weighted(**change))
        self.assertFalse(self.desk.idea_path.exists())

    def test_task_choice_carries_opaque_id_and_current_version_only(self):
        key = self.choice["idea_id"]
        self.assertEqual(self.choice["kind"], "task")
        self.assertTrue(key.startswith("idea-"))
        self.assertEqual(self.choice["version"], "")
        self.assertEqual(set(self.choice), {"kind", "ref", "saved", "idea_id", "title", "version"})
        row, = explorer_ideas.project(self.desk, "inbox", {"kind": "task"})["sources"]
        self.assertEqual(row["idea_id"], key)
        self.assertEqual(len(explorer_ideas.intake_choices(self.desk, "사이버-보안")), 2)
        self.assertFalse(self.desk.idea_path.exists())
        initial = self.save()
        self.assertEqual((initial["idea_id"], initial["version"]), (key, 1))
        self.assertFalse(self.save()["added"])
        with self.assertRaises(ValueError):
            self.save(window=252)
        current, = explorer_ideas.intake_choices(self.desk, "양자내성")
        self.assertTrue(current["saved"])
        self.assertEqual((current["idea_id"], current["version"]), (key, "1"))
        saved = explorer_ideas.project(self.desk, "strategy", {"idea_id": key})["selected"]["basket"]
        self.assertEqual(saved["period"], "24개월")
        for k in ("method", "window", "seeds", "tracking_error", "market_corr", "eligible", "start"):
            self.assertEqual(saved[k], self.basket[k])
        self.assertNotIn("snapshot", saved)
        self.assertIn("4.20%", development_workspace.render(self.desk, "strategy", {"idea_id": key}))
        self.assertEqual(product_ideas.read(self.desk.idea_path, {})["ideas"], [])
        self.assertFalse((self.desk.team_home / "development_lab.sqlite").exists())

    def test_edited_task_revision_preserves_the_selected_period_and_membership(self):
        key = self.save()["idea_id"]
        self.ingest(dict(self.task, title="이름 변경", edited_at="2025-02-11T00:00:00Z"))
        with self.assertRaises(ValueError):
            self.save()
        changed, = explorer_ideas.intake_choices(self.desk, "이름 변경")
        self.assertEqual(changed["idea_id"], key)
        self.assertNotEqual(changed["ref"], self.choice["ref"])
        revised = dict(window=252, start="2025-01-02", members=self.basket["members"][:1],
                       seeds=["AA", "BB", "CC", "DD", "EE"], market_corr=1., tracking_error=0.)
        new = self.save(choice=changed, **revised)
        self.assertEqual((new["idea_id"], new["version"]), (key, 2))
        self.assertFalse(self.save(choice=changed, **revised)["added"])
        workflow_research.save_proposal(self.desk, "author", dict(title="수정안", investor_value="분산 효과",
                                        idea_id=key, save_record=True), base_version="1")
        rows = development_workspace._ideas(self.desk)[key]
        self.assertEqual(rows[1]["source"]["title"], self.task["title"])
        self.assertEqual(rows[2]["source"]["title"], "이름 변경")
        self.assertNotIn("source", rows[3])
        for n, basket in enumerate([self.basket, {**self.basket, **revised}, self.basket], 1):
            saved = timing_basket.read_basket(self.desk, key, str(n), "")
            self.assertEqual(saved["theme_basket"], basket)
            self.assertEqual(saved["experiments"], [])

    def test_wrong_id_ambiguous_ref_or_unavailable_task_never_appends(self):
        choices = explorer_ideas.intake_choices(self.desk)
        theme, = [row for row in choices if row["kind"] == "theme"]
        with self.assertRaises(ValueError):
            self.save(choice={**self.choice, "idea_id": theme["idea_id"]})
        with patch.object(workflow_research, "_ref", return_value=self.choice["ref"]):
            self.assertFalse(explorer_ideas.intake_choices(self.desk))
            with self.assertRaises(ValueError):
                self.save()
        self.desk.personal = True
        with self.assertRaises(ValueError):
            self.save()
        with self.assertRaises(ValueError):
            explorer_ideas.intake_choices(self.desk)
        self.assertFalse(self.desk.idea_path.exists())

    def test_legacy_task_uses_original_key_and_ambiguous_task_has_no_preselection(self):
        original = idea_inbox.select(self.desk.inbox_path, self.task["source_id"])
        draft = {k: "기존 제안" for k in product_ideas._FIELDS}
        event = ("old", "draft", {**draft, "source": original})
        lab_log.append(self.desk.idea_path, "live", "original", "writer", [event])
        legacy, = explorer_ideas.intake_choices(self.desk, "양자내성")
        self.assertEqual((legacy["idea_id"], legacy["version"]), ("original", "1"))
        self.assertEqual(self.save(choice=legacy)["idea_id"], "original")
        lab_log.append(self.desk.idea_path, "live", "duplicate", "other", [event])
        self.assertFalse(explorer_ideas.intake_choices(self.desk, "양자내성"))
        with self.assertRaises(ValueError):
            self.save(choice=legacy)

    def test_only_recognized_methods_and_valid_diagnostics_can_be_persisted(self):
        for change in (dict(seeds=["X", "Y"]), dict(seeds=list("ABCDEF")), dict(seeds=["A", "B", "B"]),
                       dict(seeds=["A", "", "B"]), dict(seeds=["A", "B", 1]), dict(method="unknown"),
                       dict(window=127), dict(start="2026-01-02"), dict(market_corr=1.01),
                       dict(market_corr=-.1), dict(market_corr=float("nan")), dict(tracking_error=float("inf")),
                       dict(tracking_error=-.1), dict(eligible=0), dict(eligible=True), dict(weights=[.5, .5])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.save(**change)
        self.assertFalse(self.desk.idea_path.exists())
