"""Product ideas require neither a listed fund nor an experiment."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tuna_farm import product_ideas as notes


class ProductIdeasTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "research" / "ideas.sqlite"
        self.draft = {"title": "반도체 분산형", "investor_value": "집중도 완화",
                      "reference": "국내 상장 반도체 상품과 미국 시장 대표 ETF",
                      "rule": "분기별 기업당 15% 한도", "counterargument": "상위 세 기업 집중도가 낮아지지 않으면 기각",
                      "demand": "판매사 인터뷰로 확인", "next_check": "과거 구성 종목 확보", "save_record": True}

    def test_empty_search_is_pure_and_describes_a_hypothesis_only(self):
        view = notes.read(self.path, {})
        self.assertEqual(view, {"query": "", "ideas": []})
        page = notes.render(view, "light")
        self.assertIn("작성 예시 · 저장되지 않음", page)
        self.assertIn("기각", page)
        self.assertIn("tf light", page)
        search = notes.render(notes.read(self.path, {"query": "<script>", "theme": "dark"}))
        self.assertIn("&lt;script&gt;", search)
        self.assertNotIn("작성 예시", search)
        self.assertFalse(self.path.parent.exists())

    def test_native_form_and_versioning_with_retries(self):
        form = notes.form()
        self.assertEqual(form["endpoint"], "tuna-farm/desk/ideas")
        self.assertEqual({p["paramName"] for p in form["inputParams"]}, self.draft.keys() | {"idea_id"})
        first = notes.submit(self.path, "author", self.draft)
        key = first["idea_id"]
        initial = notes.read(self.path, {})["ideas"][0]["versions"][0]
        self.assertEqual(first["version"], 1)
        self.assertTrue(first["added"])
        notes.submit(self.path, "second", {**self.draft, "title": "별도 가설"})
        second = notes.submit(self.path, "colleague", {**self.draft, "title": "기업 분산형", "idea_id": key})
        self.assertEqual(second["version"], 2)
        for extra in ({}, {"idea_id": key}):
            retry = notes.submit(self.path, "author", {**self.draft, **extra})
            self.assertFalse(retry["added"])
            self.assertEqual(retry["version"], 1)
        full = notes.read(self.path, {})
        self.assertEqual(len(full["ideas"]), 2)
        self.assertEqual(full["ideas"][0]["idea_id"], key)
        selected = notes.read(self.path, {"query": "반도체 분산형"})
        self.assertEqual(selected["ideas"], full["ideas"][:1])
        original, latest = selected["ideas"][0]["versions"]
        self.assertEqual(original, initial)
        self.assertEqual(latest["owner"], "colleague")
        html = notes.render(selected)
        self.assertLess(html.index("기업 분산형"), html.index("반도체 분산형"))
        self.assertIn("1차 · author", html)
        self.assertIn("2차 · colleague", html)
        self.assertNotIn("작성 예시", html)
        self.assertEqual(notes.read(self.path, {"query": "ETf"})["ideas"], full["ideas"])

    def test_only_two_fields_needed_to_start_and_unknown_parent_rejected(self):
        short = {"title": "분산형", "investor_value": "집중도 완화", "save_record": True}
        for data in ({**short, "idea_id": "idea-missing"}, {**short, "investor_value": ""}):
            with self.assertRaises(ValueError):
                notes.submit(self.path, "author", data)
        self.assertFalse(self.path.exists())
        notes.submit(self.path, "author", short)
        html = notes.render(notes.read(self.path, {}))
        self.assertIn("집중도 완화", html)
        self.assertNotIn("예상 수요", html)

    def test_no_spoofing_or_unrequested_writes(self):
        for invalid in ({"owner": "other"}, {"fund_id": "123450"}, {"save_record": 1}, {"title": "  "},
                        {"rule": 1}, {"demand": None}, {"reference": "\0"}, {"idea_id": "../bad"},
                        {"next_check": "x" * 2049}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                notes.submit(self.path, "author", {**self.draft, **invalid})
        for params in ({"fund_id": "x"}, {"theme": "bad"}, {"query": "x" * 257}, {"query": 123}):
            with self.assertRaises(ValueError):
                notes.read(self.path, params)
        self.assertFalse(self.path.exists())

    def test_html_escapes_every_user_field(self):
        fields = {k: '<script type="text/javascript">' for k in self.draft if k != "save_record"}
        notes.submit(self.path, "author", {**fields, "save_record": True})
        out = notes.render(notes.read(self.path, {}))
        self.assertNotIn("<script", out)
        self.assertEqual(out.count("&lt;script"), len(fields))

    def test_focus_on_investor_benefit_and_identify_matching_earlier_version(self):
        original = notes.submit(self.path, "author", self.draft)
        newer = {**self.draft, "idea_id": original["idea_id"], "rule": "새 기준"}
        notes.submit(self.path, "author", newer)
        latest = notes.render(notes.read(self.path, {}))
        summary, details = latest.split("<details", 1)
        self.assertIn(self.draft["investor_value"], summary)
        self.assertNotIn(newer["rule"], summary)
        self.assertIn(newer["rule"], details)
        self.assertIn(f'<code class="ref-id">{original["idea_id"]}</code>', details)
        selected = notes.render(notes.read(self.path, {"query": "15%"}))
        self.assertIn("검색어 일치 · 1차", selected)
        self.assertLess(selected.index("새 기준"), selected.index("분기별 기업당 15% 한도"))
        self.assertNotIn("검색어 일치 · 1차", latest)

    def test_invalid_draft_points_to_the_field_without_leaking_or_saving_it(self):
        for field, value, label in (("title", " ", "아이디어 이름"), ("investor_value", "", "투자자"),
                                    ("demand", "private" * 400, "예상 수요")):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, label) as error:
                notes.submit(self.path, "author", {**self.draft, field: value})
            self.assertNotIn("private", str(error.exception))
        self.assertFalse(self.path.exists())

    def test_invalid_parent_is_localized_after_the_first_save(self):
        notes.submit(self.path, "author", self.draft)
        with self.assertRaisesRegex(ValueError, "기존 아이디어 ID") as error:
            notes.submit(self.path, "author", {**self.draft, "idea_id": "private input"})
        self.assertNotIn("private", str(error.exception))
        self.assertEqual(len(notes.read(self.path, {})["ideas"]), 1)
