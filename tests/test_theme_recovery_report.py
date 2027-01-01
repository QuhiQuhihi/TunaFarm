"""Offline report layout and point-in-time guards with synthetic examples only."""
import re
import unittest
from base64 import b64encode
from hashlib import sha256

from tuna_farm import theme_recovery_report as report


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.row = {
            "name": "합성 기업", "symbol": "SAMPLE", "stage": "추가 확인", "initial": False, "final": True,
            "evidence": "자료 대조", "market": "시험 거래소", "identifier": "example-id",
            "quote_date": "2020-03-05", "currency": "EUR", "close": 51.28,
            "filing": {"filed": "2020-03-04", "end": "2019-12-31", "form": "보고서",
                       "url": "https://example.org/report?a=1&b=2"},
        }
        self.case = {
            "title": "검증용 자료", "discovery": "2020-03-05", "map_date": "2020-03-06", "headline": "초기 기록 확인",
            "documented": 0, "screen_count": 3, "final_count": 1, "roster": [self.row],
            "related": [{"date": "2020-03-08", "title": "나중 원문"}, {"date": "2020-02-03", "title": "먼저 쓴 글"}],
            "peers": [{"name": "비교 상품", "code": "fund", "kind": "pcf", "date": "2020-03-06",
                       "basis": "requested", "count": 3, "names": ["확인된 이름"]},
                      {"name": "비교 상품", "code": "fund", "kind": "holdings", "date": "2020-03-01",
                       "filed": "2020-03-07", "basis": "reported", "count": 1}],
        }
        self.doc = {"generated_at": "2020-03-07T23:20:00+00:00", "cases": {"first": self.case, "next": {"title": "별도 자료"}}}

    def test_dates_counts_and_unconfirmed_names_stay_separate(self):
        html = report.render(self.doc)
        self.assertEqual(html.count('role="tab"'), 2)
        self.assertEqual(html.count('role="tabpanel"'), 2)
        self.assertEqual(html.count('data-initial="0" data-final="1"'), 1)
        self.assertNotIn('data-initial="1"', html)
        for item in ("초기 명단 복원</dt><dd>0", "검증 메모</dt><dd>3", "최종 후보</dt><dd>1",
                     "2020-03-08 08:20 KST", "초기 명단과 검증 메모의 수가 다릅니다", "51.28 EUR",
                     'class="stage"', 'type="search"', "초기화", "https://example.org/report?a=1&amp;b=2",
                     "설정·환매 바스켓 (PCF)", "보유 내역", "조회 요청일", "원문 적용일 미확인", "발굴 당일 또는 이후 공시"):
            self.assertIn(item, html)
        self.assertLess(html.index("먼저 쓴 글"), html.index("나중 원문"))
        self.assertIn("확인할 수 있는 후보 명단이 없습니다", html)

    def test_late_filing_missing_currency_and_mismatched_close_are_withheld(self):
        for filed in ("2020-03-05", "2020-03-22", None):
            self.row["filing"]["filed"] = filed
            self.assertNotIn("example.org/report", report.render(self.doc))
        for delta in ({"quote_date": "2020-03-06"}, {"currency": None}, {"close": float("nan")}):
            self.case["roster"] = [{**self.row, **delta}]
            html = report.render(self.doc)
            self.assertNotIn("51.28", html)
            self.assertIn("종가 확인 보류", html)

    def test_individual_names_above_recorded_total_are_not_treated_as_missing(self):
        self.case.update(documented=5, screen_count=4)
        html = report.render(self.doc)
        self.assertIn("후보 조정표는 개별 이름을, 검증 메모는 집계 수를 기준으로 표시합니다.", html)
        self.assertNotIn("최종 후보에서 가져와", html)
        self.assertIn("초기 명단 복원</dt><dd>5", html)
        self.assertIn("검증 메모</dt><dd>4", html)

    def test_escaped_data_https_only_and_fixed_executable_content(self):
        unsafe = '<script>untrusted()</script><img src=x>'
        self.row.update(stage=unsafe, name=unsafe, evidence=unsafe)
        self.case["title"] = unsafe
        self.case["references"] = [{"title": "안전한 표시", "url": url} for url in (
            "javascript:bad()", "http://example.org", "https://user:pw@unsafe.invalid/",
            "https://unsafe.invalid/?token=hidden", "file:///private.html", 'https://unsafe.invalid/"onclick="x')]
        self.doc["steps"] = [r"C:\private\user\file.xlsx", "API_KEY=do-not-publish"]
        html = report.render(self.doc)
        self.assertIn("&lt;script&gt;", html)
        self.assertEqual(html.count("href="), 1)
        for value in ("unsafe.invalid", "private", "do-not-publish", "<img", "javascript:", "fetch(", "innerHTML",
                      "localStorage", "sessionStorage", "eval("):
            self.assertNotIn(value, html)
        for tag in ("style", "script"):
            content, = re.findall(f"<{tag}>(.*?)</{tag}>", html, re.DOTALL)
            self.assertNotIn("untrusted", content)
            digest = b64encode(sha256(content.encode()).digest()).decode()
            self.assertIn(f"{tag}-src 'sha256-{digest}'", html)
        self.assertIn("default-src 'none'", html)

    def test_empty_report_never_injects_a_default_theme(self):
        html = report.render({})
        self.assertIn("확인할 수 있는 테마가 없습니다", html)
        self.assertNotIn('role="tabpanel"', html)
