"""Exercise the fund-independent workspace with temporary records and generated inputs."""
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tuna_farm import development_workspace as development
from tuna_farm import index_engine, lab, lab_demo, product_ideas


class DevelopmentTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.home = Path(root.name)
        self.desk = SimpleNamespace(idea_path=self.home / "ideas.sqlite", team_home=self.home, personal=False,
                                    catalog={}, sources=SimpleNamespace(scope="public"))
        self.draft = {"title": "현금흐름 가설", "investor_value": "수익성 악화 위험에 덜 노출된다.",
                      "reference": "국내외 타사 대안", "rule": "수익성 상위부터 고른다.", "counterargument": "금리 효과라면 기각",
                      "next_check": "비용 확인", "save_record": True}
        self.origin = {"peer_issuer": "타사운용", "benchmark_provider": "지수사", "universe_provider": "거래소",
                       "universe_id": "KR-SHARES", "universe_kind": "equity"}
        # The fixtures exercise the historical branch offline, without future observation dates.
        clock = patch.object(lab_demo, "ORIGIN", datetime(2020, 1, 1, tzinfo=UTC))
        clock.start()
        self.addCleanup(clock.stop)

    def write(self, name, payload):
        folder = self.home / "study_inputs"
        folder.mkdir(exist_ok=True)
        (folder / (name + ".json")).write_text(json.dumps(payload), encoding="utf-8")

    def create(self, draft=None):
        result = product_ideas.submit(self.desk.idea_path, "writer", draft or self.draft)
        self.selection = {"idea_id": result["idea_id"], "version": "1"}
        self.review = {**self.selection, "verdict": "hold", "rationale": "원가 확인 필요",
                       "next_check": "수수료 갱신 후 검토", "save_record": True}
        self.register = {**self.selection, "experiment_id": "independent", "source": "train", "save_record": True}
        self.bundle = lab_demo.study("base", "조사", "quality")
        self.bundle["idea"]["data_kind"] = "historical"
        self.bundle["periods"] = self.bundle["periods"][:30]
        self.bundle["idea"]["as_of"] = lab_demo.close(30)
        self.bundle["identity"] = dict(self.origin)
        rules = index_engine.generate(self.bundle["idea"])
        self.bundle["methods"] = [rules[9], rules[7]]
        self.method = {**self.register, "source": "", "method_id": rules[9]["method_id"],
                       "reason": "제약 확인", "operation": "freeze"}

    def run_study(self):
        self.write("train", self.bundle)
        return development.submit_study(self.desk, "analyst", self.register)

    def test_blank_no_fund_no_experiment_and_legacy_separation(self):
        for slug in ("strategy", "validation", "incubation", "verdict"):
            page = development.render(self.desk, slug, {})
            self.assertIn("아이디어 발굴", page)
            self.assertNotIn("ACE", page)
            self.assertFalse(self.desk.idea_path.exists())
        legacy = product_ideas.submit(self.desk.idea_path, "pilot", self.draft, evidence="P9-469150-legacy")
        self.assertNotIn(legacy["idea_id"], development.render(self.desk, "strategy", {}))
        with self.assertRaises(ValueError):
            development.render(self.desk, "validation", {"idea_id": legacy["idea_id"]})
        with self.assertRaises(ValueError):
            development.render(self.desk, "incubation", {"fund_id": "469150"})

    def test_render_revisions_and_html_escaping(self):
        self.create()
        key = self.selection["idea_id"]
        product_ideas.submit(self.desk.idea_path, "writer", {**self.draft, "idea_id": key, "title": "<img src=x>"})
        self.assertIn(key, development.render(self.desk, "strategy", {}))
        latest = development.render(self.desk, "strategy", {"idea_id": key, "theme": "light"})
        self.assertIn("2차", latest)
        self.assertIn("&lt;img src=x&gt;", latest)
        self.assertNotIn("<img src=x>", latest)
        self.assertNotIn("2차", development.render(self.desk, "strategy", self.selection))
        for selection in ({"version": "1"}, {**self.selection, "version": "0"}, {**self.selection, "version": "3"}):
            with self.assertRaises(ValueError):
                development.render(self.desk, "strategy", selection)

    def test_explicit_review_is_idempotent_and_versioned(self):
        self.create()
        first = development.submit(self.desk, "WRITER", self.review)
        self.assertTrue(first["added"])
        self.assertFalse(development.submit(self.desk, "WRITER", self.review)["added"])
        for verdict in ("revise", "reject", "develop"):
            development.submit(self.desk, "reviewer", {**self.review, "verdict": verdict})
        records = development.review_history(self.desk)
        self.assertEqual(len(records), 4)
        self.assertIsNone(records[0]["experiment_id"])
        self.assertFalse(records[0]["independent"])
        self.assertTrue(records[-1]["independent"])
        self.assertEqual(records[-1]["actor"], "reviewer")
        self.assertTrue(records[-1]["recorded_at"])
        self.assertIn("독립 검토", development.render(self.desk, "verdict", self.selection))
        key = self.selection["idea_id"]
        product_ideas.submit(self.desk.idea_path, "writer", {**self.draft, "title": "수정안", "idea_id": key})
        self.assertNotIn("원가 확인 필요", development.render(self.desk, "verdict", {"idea_id": key}))
        self.assertIn("원가 확인 필요", development.render(self.desk, "verdict", self.selection))
        self.assertFalse((self.home / "development_lab.sqlite").exists())

    def test_review_refuses_forged_or_incomplete_request(self):
        self.create()
        for change in ({"save_record": 1}, {"idea_id": "other"}, {"verdict": "approved"}, {"actor": "other"},
                       {"next_check": ""}, {"version": ""}, {"version": True}, {"rationale": " "}):
            with self.assertRaises(ValueError):
                development.submit(self.desk, "reviewer", {**self.review, **change})
        self.assertFalse(development.review_history(self.desk))

    def test_no_input_or_unfinished_proposal_never_generates_results(self):
        self.create({**self.draft, "reference": ""})
        self.assertIn("실험 등록 전 보완", development.render(self.desk, "strategy", self.selection))
        with self.assertRaises(ValueError):
            self.run_study()
        self.create()
        (self.home / "study_inputs/train.json").unlink()
        self.assertIn("study_inputs", development.render(self.desk, "validation", self.selection))
        for source in ("train", "..", "../outside", "C:/elsewhere"):
            with self.assertRaises(ValueError):
                development.submit_study(self.desk, "analyst", {**self.register, "source": source})
        self.assertFalse((self.home / "development_lab.sqlite").exists())

    def test_input_is_private_and_only_when_personal_agent_is_disabled(self):
        self.create()
        self.desk.team_home = None
        with self.assertRaises(ValueError):
            self.run_study()
        self.desk.team_home, self.desk.personal = self.home, True
        with self.assertRaises(ValueError):
            self.run_study()
        self.assertNotIn("train", development.render(self.desk, "validation", self.selection))

    def test_reject_own_brand_aliases_universe_and_unknown_provenance(self):
        self.create()
        self.desk.catalog = {"TEST-ETF": {}}
        for section, field, value in (("idea", "peer_id", "469150"), ("idea", "benchmark_id", "ACE-XYZ"),
                                      ("idea", "input_ref", "P9-method"), ("idea", "peer_id", "KR7469150007"),
                                      ("idea", "peer_id", "TEST-ETF"),
                                      ("identity", "peer_issuer", "한국투자신탁운용"),
                                      ("identity", "universe_id", "KINDEX/old"),
                                      ("identity", "universe_kind", "basket"),
                                      ("identity", "universe_provider", "unknown")):
            with (self.subTest(field=field, value=value), patch.dict(self.bundle[section], {field: value}),
                  self.assertRaises(ValueError)):
                self.run_study()
        with patch.dict(self.bundle["periods"][0]["stocks"][0], security_id="469150"), self.assertRaises(ValueError):
            self.run_study()
        self.bundle.pop("identity")
        with self.assertRaises(ValueError):
            self.run_study()
        self.assertFalse((self.home / "development_lab.sqlite").exists())

    def test_reference_guard_and_internal_brand_note(self):
        development.check_reference(self.desk, "Aerospace ETF · 국내 타사 대안")
        for own in ("ＡＣＥ 반도체", "ace 미국", "반도체(469150)", "구 KINDEX", "한국투자신탁운용"):
            with self.assertRaises(ValueError):
                development.check_reference(self.desk, own)
        self.create()
        result = product_ideas.submit(self.desk.idea_path, "writer", self.draft, brand="ACE 중복 <검토>")
        self.register["idea_id"] = result["idea_id"]
        self.run_study()
        page = development.render(self.desk, "strategy", {"idea_id": result["idea_id"]})
        self.assertIn("ACE 중복 &lt;검토&gt;", page)
        saved = lab.research(self.home / "development_lab.sqlite", "historical")["independent"]
        self.assertNotIn("ACE 중복", str(saved["idea"]))

    def test_market_master_blocks_additional_house_ids_in_notes_and_studies(self):
        self.create()
        codes = frozenset({"1234B0", "KR71234B0000", "123450"})
        with patch.object(development.house_patterns, "verified_symbols", return_value=codes) as lookup:
            development.check_reference(self.desk, "Aerospace ETF / US1234500000")
            lookup.assert_not_called()
            for own in ("타사 (1234b0.XKRX)", "KR71234B0000", "A123450", "１２３４５０.KS",
                        "Korea Investment Trust Management Co."):
                with self.subTest(value=own), self.assertRaisesRegex(ValueError, "자사 상품"):
                    development.check_reference(self.desk, own)
            development.check_reference(self.desk, "타사 종목 123451.XKRX / KR7123451000")
            for source, field, value in ((self.bundle["idea"], "peer_id", "1234B0"),
                                         (self.bundle["idea"], "benchmark_id", "KR71234B0000"),
                                         (self.bundle["idea"], "resource_refs", ["disclosure-123450"]),
                                         (self.bundle["identity"], "universe_id", "KR-123450"),
                                         (self.bundle["periods"][0], "source_ref", "A123450"),
                                         (self.bundle["periods"][0]["stocks"][0], "security_id", "123450")):
                with (self.subTest(field=field), patch.dict(source, {field: value}),
                      self.assertRaisesRegex(ValueError, "자사 상품")):
                    self.run_study()
        self.assertFalse((self.home / "development_lab.sqlite").exists())

    def test_unavailable_registry_keeps_non_domestic_ideas_usable(self):
        self.desk.markets = SimpleNamespace(home=self.home / "absent")
        development.check_reference(self.desk, "SOXX / Aerospace ETF")
        with self.assertRaisesRegex(ValueError, "자사 상품"):
            development.check_reference(self.desk, "469150.XKRX")
        with self.assertRaisesRegex(ValueError, "상품코드 확인 보류"):
            development.check_reference(self.desk, "1234B0.XKRX")

    def test_private_notion_citation_has_strict_https_host_and_escaped_text(self):
        source = {"title": "시장 <점검>", "source_id": "test", "edited_at": "2026-01-01T00:00:00Z",
                  "version": "v1", "url": "https://app.notion.com/p/sample?a=b&c=d"}
        result = product_ideas.submit(self.desk.idea_path, "writer", self.draft, source=source)
        for slug in ("strategy", "validation", "incubation", "verdict"):
            page = development.render(self.desk, slug, {"idea_id": result["idea_id"]})
            self.assertIn("시장 &lt;점검&gt;", page)
            self.assertIn('href="https://app.notion.com/p/sample?a=b&amp;c=d"', page)
            self.assertIn(source["edited_at"], page)
        for url in ("https://notion.so@evil.invalid/a", "http://www.notion.so/b", "javascript:invalid"):
            self.assertNotIn("href=", development._citation({**source, "url": url}))
        self.desk.personal = True
        self.assertNotIn("notion.com", development.render(self.desk, "strategy", {"idea_id": result["idea_id"]}))

    def test_explicit_synthetic_study_is_labeled_and_isolated(self):
        self.create()
        self.bundle["idea"]["data_kind"] = "synthetic"
        self.run_study()
        self.assertIn("합성 자료", development.render(self.desk, "validation", self.selection))
        self.assertFalse(lab.research(self.home / "development_lab.sqlite", "historical"))
        self.bundle["idea"]["data_kind"] = "historical"
        with self.assertRaises(ValueError):
            self.run_study()

    def test_lab_matches_immutable_version_and_shows_failed_rules(self):
        self.create()
        result = self.run_study()
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["failed"], 1)
        self.assertEqual(self.run_study(), result)
        page = development.render(self.desk, "validation", self.selection)
        for text in ("independent", "실패", "DSR", "PSR", "PBO", "과거 자료 재현"):
            self.assertIn(text, page)
        key = self.selection["idea_id"]
        product_ideas.submit(self.desk.idea_path, "writer", {**self.draft, "idea_id": key, "rule": "새 규칙"})
        self.assertNotIn("independent", development.render(self.desk, "validation", {"idea_id": key}))
        with self.assertRaises(ValueError):
            development.render(self.desk, "incubation", {"idea_id": key, "experiment_id": "independent"})
        with self.assertRaises(ValueError):
            development.submit_method(self.desk, "analyst", {**self.method, "version": "2"})
        self.assertIn("independent", development.render(self.desk, "incubation", self.selection))
        self.desk.personal = True
        self.assertNotIn("independent", development.render(self.desk, "validation", self.selection))

    def test_separate_freeze_holdout_and_forward(self):
        self.create()
        self.run_study()
        with self.assertRaises(ValueError):
            development.submit_method(self.desk, "other", self.method)
        method = {**self.method, "source": "holdout", "operation": "oos", "reason": ""}
        with self.assertRaises(ValueError):
            development.submit_method(self.desk, "analyst", method)
        self.assertEqual("freeze", development.submit_method(self.desk, "analyst", self.method)["status"])
        self.assertNotIn("oos", lab.research(self.home / "development_lab.sqlite", "historical")["independent"])
        sample = lab_demo.sample_step("independent", "oos", 30, 6)
        with (patch.object(development.house_patterns, "verified_symbols", return_value={"1234B0"}),
              patch.dict(sample["periods"][0]["stocks"][0], security_id="1234B0"),
              self.assertRaisesRegex(ValueError, "자사 상품")):
            self.write("holdout", {**sample, "identity": self.origin})
            development.submit_method(self.desk, "analyst", method)
        self.assertNotIn("oos", lab.research(self.home / "development_lab.sqlite", "historical")["independent"])
        self.write("holdout", {**sample, "identity": {**self.origin, "universe_id": "other"}})
        with self.assertRaises(ValueError):
            development.submit_method(self.desk, "analyst", method)
        self.write("holdout", {**sample, "identity": self.origin})
        self.assertEqual("oos", development.submit_method(self.desk, "analyst", method)["status"])
        self.assertTrue(development.submit_method(self.desk, "analyst", method)["replayed"])
        forward = lab_demo.sample_step("independent", "forward", 36, 4)
        self.write("paper", {**forward, "identity": self.origin})
        self.assertEqual("forward", development.submit_method(
            self.desk, "analyst", {**method, "source": "paper", "operation": "forward"})["status"])
        page = development.render(self.desk, "incubation", self.selection)
        self.assertIn("과거 자료로 재현", page)
        self.assertIn("표본 외", page)
        self.assertIn("비용 차감", page)
        study = lab.research(self.home / "development_lab.sqlite", "historical")["independent"]
        self.assertEqual(len(lab.live_rows(study)), 4)
        self.assertEqual(study["oos"]["summary"]["n"], 6)

    def test_review_cites_exact_experiment_and_records_original_stage(self):
        self.create()
        self.run_study()
        with self.assertRaises(ValueError):
            development.submit(self.desk, "reviewer", {**self.review, "experiment_id": "elsewhere"})
        review = {**self.review, "experiment_id": "independent"}
        development.submit(self.desk, "analyst", review)
        before = development.review_history(self.desk)[0]
        self.assertEqual(before["experiment_id"], "independent")
        self.assertFalse(before["independent"])
        development.submit_method(self.desk, "analyst", self.method)
        development.submit(self.desk, "reviewer", review)
        first, after = development.review_history(self.desk)
        self.assertEqual(before, first)
        self.assertGreater(after["study_seq"], first["study_seq"])
        self.assertTrue(after["independent"])

    def test_retirement_and_rejected_rule_remain_in_history(self):
        self.create()
        self.run_study()
        failed = self.bundle["methods"][-1]["method_id"]
        with self.assertRaises(ValueError):
            development.submit_method(self.desk, "analyst", {**self.method, "method_id": failed})
        development.submit_method(self.desk, "analyst", self.method)
        development.submit_method(self.desk, "analyst", {**self.method, "operation": "retire", "reason": "자료 변경"})
        page = development.render(self.desk, "incubation", self.selection)
        self.assertIn("검증 중단", page)
        self.assertIn("자료 변경", page)
        self.assertIn("실패", page)

    def test_forms_require_confirmation(self):
        for form, route in ((development.form, "verdict"), (development.study_form, "study"),
                            (development.method_form, "method")):
            self.assertEqual(form()["endpoint"], "tuna-farm/desk/" + route)
            self.assertEqual([p["paramName"] for p in form()["inputParams"] if p["type"] == "button"], ["save_record"])
