"""Synthetic, in-memory checks of the portable team review."""

import re
import unittest
from base64 import b64encode
from hashlib import sha256

from tuna_farm import theme_report
from tuna_farm.history_render import _details, _line, _section, _table


def sample():
    batch = {"as_of": "2026-12-23", "created_at": "2026-12-23T07:30:00Z", "id": "test-batch",
             "guide": {"title": "합성 자료", "edited_at": "2026-12-10T16:00:00+09:00",
                       "url": "https://example.invalid/source"}, "cases": []}
    panels = {}
    for n in range(18):
        key = f"T{n + 1:02}"
        topic = ["반도체 공정 분산", "배당 지속성", "기업 실적 성장"][n % 3]
        batch["cases"].append({"code": key, "title": f"{topic} {n + 1}", "score": [71, 58, 42][n % 3],
                               "status": "조사 중", "action": ["개발 우선 검토", "짧은 확인", "보류·종료 검토"][n % 3],
                               "gate": f"G{n % 4}", "issue": "같은 업종 안에서 비교해도 차이가 남는가?",
                               "headline": "비교 대상의 구성 차이 확인", "replay": None, "proposal": {"title": topic},
                               "ratings": [3, 4, 4, 2, 5]})
        panels[key] = {
            "strategy": _section(f"{key} 기본 가설") + _line("반론", "업종 효과")
                        + _details("입력 자료", "<p>기업 공시</p>"),
            "validation": _table(["검증 항목", "결과"], [["비교군", "보류"]]),
            "incubation": '<svg viewBox="0 0 300 80" role="img"><path d="M0 50 L300 5" stroke="#005"/></svg>',
            "verdict": "<article><h3>다음 질문</h3><p>비용을 반영했는가?</p></article>"}
    return batch, panels


class ThemeReportTests(unittest.TestCase):
    def setUp(self):
        self.batch, self.panels = sample()

    def test_all_panels_overview_keyboard_navigation_and_scoring_basis(self):
        doc = theme_report.document(self.batch, self.panels)
        self.assertEqual(doc.count('class="case"'), 18)
        self.assertEqual(doc.count('class="stage"'), 72)
        for text in ("T01 기본 가설", "T18 기본 가설", "짧은 확인 6", "검토 제안", "모의 운용",
                     "2026-12-23 16:30 KST", "시장·시점 · 25%", "기존 상품 대비 차별점 · 25%", "투자자 목적 · 20%",
                     "기업·기초자산 · 15%", "ETF 구성 적합성 · 15%", "독립 심사 전", "55~69점", "70점 이상", "55점 미만",
                     "ArrowRight", "Escape", "beforeprint", "afterprint", "@media print", 'id="search"'):
            self.assertIn(text, doc)
        self.assertIn("<svg", doc)
        self.assertIn("<article>", doc)

    def test_no_external_fetch_or_user_content_in_script(self):
        hostile = '"><script>example()</script><img src="https://example.invalid/a">'
        self.batch["cases"][0].update(title=hostile, action=hostile, gate=hostile, headline=hostile)
        self.batch["guide"]["url"] = hostile
        self.panels["T01"]["verdict"] = '<a href="https://example.invalid" onclick="remote()">표시만</a>'
        doc = theme_report.document(self.batch, self.panels)
        script, = re.findall(r"<script>(.*?)</script>", doc, re.DOTALL)
        signature = b64encode(sha256(script.encode()).digest()).decode()
        self.assertIn("script-src 'sha256-" + signature + "'", doc)
        self.assertIn("default-src 'none'", doc)
        self.assertIn("&lt;script&gt;", doc)
        for term in (" onclick=", " href=", " src=\"https:", "<img", "localStorage", "sessionStorage",
                     "indexedDB", "innerHTML", "fetch("):
            self.assertNotIn(term, doc)
        for term in ("example()", "T01", "업종 효과"):
            self.assertNotIn(term, script)

    def test_reject_active_or_structurally_invalid_fragments(self):
        for bad in ("<script>no()</script>", "<iframe></iframe>", "<form></form>", "<article>", "</main>"):
            self.panels["T01"]["strategy"] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                theme_report.document(self.batch, self.panels)

    def test_missing_evidence_remains_empty_and_duplicate_ids_fail(self):
        del self.panels["T18"]
        self.batch["cases"][-1].pop("headline")
        doc = theme_report.document(self.batch, self.panels)
        self.assertEqual(doc.count("이 단계에 등록된 근거가 없습니다."), 4)
        self.batch["cases"][-1]["code"] = "T01"
        with self.assertRaises(ValueError):
            theme_report.document(self.batch, self.panels)
