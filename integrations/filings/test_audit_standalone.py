"""Offline fixtures for the three DART audit document families."""

import unittest

if __package__:
    from .audit_standalone import extract, period
else:
    from audit_standalone import extract, period


def doc(form, raw):
    return dict(form=form, raw=raw, accession="20260401000123", issuer_id="00123456",
                symbol="123456", filed="2026-04-01", name="예시회사",
                source_path="dart/allFilings/20260401.parquet")


def table(*rows):
    return "<table>" + "".join("<tr>" + "".join(f"<td>{s}</td>" for s in row)
                                 + "</tr>" for row in rows) + "</table>"


NOTICE = ("<html><title>감사보고서 제출</title><body>"
          "[지배회사의 연결재무제표 기준 감사의견 및 재무요건]"
          + table(("구분", "당해 사업연도", "직전사업연도"),
                  ("가. 감사의견", "한정", "부적정"),
                  ("- 계속기업 존속불확실성 사유 해당여부", "미해당", "해당"),
                  ("- 자산총계", "112233", "445566"))
          + "[개별/별도재무제표 관련 감사의견 및 재무내용]"
          + table(("1. 감사의견 및 재무내용", "당해사업연도", "직전사업연도"),
                  ("가. 결산기간", "시작일", "2025-01-01", "2024-01-01"),
                  ("종료일", "2025-12-31", "2024-12-31"),
                  ("- 감사의견", "적정", "의견거절"),
                  ("기타 참고사항", "비공개", "해당사항 없음")) + "</body></html>")

REPORT = """<DOCUMENT>
<DOCUMENT-NAME ACODE="00761">연결감사보고서</DOCUMENT-NAME>
<COMPANY-NAME AREGCIK="00123456">예시회사</COMPANY-NAME>
<TU AUNIT="PERIODFROM" AUNITVALUE="20250101">2025년 1월 1일</TU>
<TU AUNITVALUE="20251231" AUNIT="PERIODTO">2025년 12월 31일</TU>
<TITLE>독립된 감사인의 감사보고서</TITLE>
<P><SPAN USERMARK="B">감사의견</SPAN>우리의 의견으로는 회사의 연결재무제표는 공정하게 표시되어 있습니다.</P>
<P>감사의견근거</P><P>우리는 회계감사기준에 따라 감사를 수행했습니다.</P>
<P>계속기업 관련 중요한 불확실성</P><P>자금 조달 상황은 주석에서 설명하고 있습니다.</P>
<P>핵심감사사항</P><P>핵심감사사항은 전문가적 판단을 통해 선정합니다.</P>
<P>회사의 영업권 평가에 사용한 할인율을 중점적으로 검토했습니다.</P>
<P>연결재무제표감사에 대한 감사인의 책임</P><P>감사인은 계속기업 가정이 적절한지 평가합니다.</P>
<TITLE>(첨부)연결재무제표</TITLE><P>의견거절이라는 잘못된 표제</P>
<TITLE ENG="Notes to the consolidated financial statements">주석</TITLE>
<P>1. 일반사항</P><P>예시회사는 기업용 소프트웨어를 개발합니다.</P>
<P>2. 회계정책</P><P>2.1 주요 기준에 따라 재무제표를 작성합니다.</P>
<TABLE><TR><TD>주주 성명과 보유 주식</TD></TR></TABLE>
<P>주민등록번호 800101-1234567</P><P>연락처 010-0000-0000</P>
<TITLE>외부감사 실시내용</TITLE><P>대표자와 서명 정보는 제외합니다.</P>
</DOCUMENT>"""


class Standalone(unittest.TestCase):
    def test_notice_scope_current_column_and_period(self):
        item = doc("감사보고서제출", NOTICE)
        out = extract(item)
        self.assertEqual([(s["scope"], s["topic"]) for s in out],
                         [("CFS", "감사의견"), ("CFS", "계속기업 사유 해당여부"), ("OFS", "감사의견")])
        self.assertTrue(all(s["kind"] == "audit" and "제출 안내" in s["title"] for s in out))
        self.assertIn("한정", out[0]["text"])
        self.assertIn("적정", out[-1]["text"])
        self.assertNotRegex(str(out), r"부적정|의견거절|112233|비공개")
        self.assertEqual(period(item), {"period_start": "2025-01-01", "period_end": "2025-12-31"})

    def test_notice_without_explicit_current_column_is_withheld(self):
        item = doc("감사보고서제출", NOTICE.replace("당해 사업연도", "비교").replace("당해사업연도", "비교"))
        self.assertEqual(extract(item), [])
        self.assertEqual(period(item), {})

    def test_direct_notice_date_and_distinct_going_concern_fields(self):
        matter = ("<tr><td>감사의견과 관련 없는 계속기업 존속 불확실성 기재여부</td>"
                  "<td>기재</td><td>미기재</td></tr>")
        item = doc("감사보고서제출", NOTICE.replace("</table>", matter + "</table>", 1))
        item["source_path"] = "dart/direct/" + item["accession"] + ".html"
        topics = {s["topic"]: s["text"] for s in extract(item)}
        self.assertIn("미해당", topics["계속기업 사유 해당여부"])
        self.assertTrue(topics["계속기업 기재여부"].endswith(" | 기재"))
        item["filed"] = "2026-04-02"
        self.assertEqual(extract(item), [])
        item["source_path"] = "dart/allFilings/20260402.parquet"
        self.assertTrue(extract(item))

    def test_notice_reversed_columns_and_subsidiary(self):
        item = doc("감사보고서제출", NOTICE.replace("당해 사업연도", "직전").replace(
            "직전사업연도", "당해사업연도"))
        self.assertIn("부적정", extract(item)[0]["text"])
        item["form"] += "(자회사의 주요경영사항)"
        self.assertEqual(extract(item), [])
        self.assertEqual(period(item), {})

    def test_report_split_and_private_rows(self):
        item = doc("연결감사보고서 (2025.12)", REPORT)
        rows = extract(item)
        self.assertTrue(all(s["scope"] == "CFS" for s in rows))
        selected = {(s["kind"], s["topic"]): s for s in rows}
        self.assertIn("공정하게", selected["audit", "감사의견"]["text"])
        self.assertIn("자금 조달", selected["audit", "계속기업"]["text"])
        self.assertNotIn("가정", selected["audit", "계속기업"]["text"])
        self.assertIn("할인율", selected["audit", "핵심감사사항"]["text"])
        self.assertIn(("boilerplate", "감사인 책임"), selected)
        self.assertIn(("boilerplate", "핵심감사사항 정의"), selected)
        self.assertIn(("notes", "1. 일반사항"), selected)
        self.assertIn(("notes", "2. 회계정책"), selected)
        self.assertNotRegex(str(rows), r"대표자|의견거절|성명|연락처|800101|010-0000")
        self.assertEqual(period(item), {"period_start": "2025-01-01", "period_end": "2025-12-31"})

    def test_explicit_modified_basis_and_separate_scope(self):
        raw = REPORT.replace("00761", "00760").replace("연결", "").replace(
            "consolidated", "separate").replace("감사의견근거", "한정의견근거").replace(
            "우리는 회계감사기준에 따라 감사를 수행했습니다.", "재고실사에 입회하지 못했습니다.")
        rows = extract(doc("감사보고서 (2025.12)", raw))
        self.assertTrue(all(s["scope"] == "OFS" for s in rows))
        self.assertTrue(any(s["topic"] == "의견변형사유" and s["kind"] == "audit" for s in rows))

    def test_only_explicit_original_filing_and_proven_dates(self):
        raw = REPORT.replace("<DOCUMENT>", "<DOCUMENT>" + table(("2. 최초제출일 :", "2026년 3월 16일")))
        item = doc("[기재정정]연결감사보고서 (2025.12)", raw)
        self.assertEqual(period(item)["original_filed"], "2026-03-16")
        item["raw"] = raw.replace("2026년 3월 16일", "2026년 4월 3일")
        self.assertNotIn("original_filed", period(item))
        item["raw"] = raw.replace("20251231", "20251111")
        self.assertEqual(period(item), {})

    def test_ticker_reuse_bad_sources_and_missing_attachment(self):
        for item in [doc("연결감사보고서", REPORT.replace("00123456", "00999999")),
                     doc("감사보고서", REPORT), doc("감사보고서제출", REPORT),
                     doc("감사보고서", "감사보고서는 붙임을 참조하십시오."),
                     dict(doc("연결감사보고서", REPORT), fetch_status="error"),
                     dict(doc("연결감사보고서", REPORT), source_path="dart/allFilings/20260101.parquet")]:
            with self.subTest(form=item["form"]):
                self.assertEqual(extract(item), [])
                self.assertEqual(period(item), {})

    def test_delay_requires_disclosed_reason_and_matching_title(self):
        raw = table(("1. 제목", "감사보고서 제출 연기에 대한 안내"),
                    ("2. 주요내용", "기말 회계자료 확인에 시간이 더 필요하여 감사보고서 제출이 지연되고 있습니다."))
        item = doc("기타경영사항(자율공시)(감사보고서 제출 연기)", raw)
        record, = extract(item)
        self.assertEqual((record["scope"], record["topic"]), ("unknown", "감사보고서 제출 지연"))
        self.assertEqual(period(item), {})
        item["raw"] = raw.replace("제출 연기에 대한 안내", "수령")
        self.assertFalse(extract(item))


if __name__ == "__main__":
    unittest.main()
