"""Synthetic, offline audit panel fixtures. No access to filings, network or user data."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

try:
    import duckdb
except ImportError:
    duckdb = None

if __package__:
    from . import audit_sections as audit
else:
    import audit_sections as audit


KR_ID = "00123456"
KR_ACC = "20260316000111"
US_ID = "0000012345"
US_ACC = "0000987654-26-000021"
AUDIT = "V. 회계감사인의 감사의견 등"
FIN = "III. 재무에 관한 사항"
GROUP = "3. 연결재무제표 주석"
SEPARATE = "5. 재무제표 주석"
US_TITLE = "10-K␟Item 8. Financial Statements"
CURRENT = """
<TABLE BORDER="1"><THEAD><TR>
<TH>사업연도</TH><TH>구분</TH><TH>감사인</TH><TH>감사의견</TH>
<TH>계속기업 관련 중요한 불확실성</TH><TH>핵심감사사항</TH>
</TR></THEAD><TBODY>
<TR><TE ROWSPAN="2">제8기(당기)</TE><TD>감사보고서</TD><TE>감사인 갑</TE>
<TU>적정의견</TU><TE>해당사항 없음</TE><TE>매출 인식</TE></TR>
<TR><TD>연결감사보고서</TD><TE>감사인 갑</TE><TU>한정의견</TU>
<TE>주석 참조</TE><TE>영업권 손상</TE></TR>
<TR><TE ROWSPAN="2">제7기(전기)</TE><TD>감사보고서</TD><TE>감사인 을</TE>
<TU>의견거절</TU><TE>-</TE><TE>-</TE></TR>
<TR><TD>연결감사보고서</TD><TE>감사인 을</TE><TU>적정의견</TU>
<TE>-</TE><TE>수익 인식</TE></TR>
</TBODY></TABLE>"""
REPORT = ("Report of Independent Registered Public Accounting Firm "
          "Opinion on the Financial Statements We have audited the accompanying consolidated balance sheets. "
          "In our opinion, the financial statements present fairly the financial position of the company. "
          "Basis for Opinion We conducted our audits in accordance with the standards of the PCAOB. "
          "Critical Audit Matter The critical audit matter communicated below relates to the accounts "
          "or disclosures to which it relates.")


@unittest.skipUnless(duckdb, "DuckDB is needed for panel fixtures")
class TestAudits(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.panel = Path(folder.name) / "sample.parquet"
        self.db = duckdb.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("""
            CREATE TABLE p(rceptNo VARCHAR, corp VARCHAR, blockOrder BIGINT, chapter VARCHAR,
                           sectionPath VARCHAR, blockLeaf VARCHAR, xbrlClass VARCHAR,
                           leafType VARCHAR, contentRaw VARCHAR)
        """)

    def kr(self, seq, chapter, leaf, raw, kind="text", topic="", xbrl=None):
        path = f"{chapter}␟{leaf}" if chapter else ""
        self.db.execute("INSERT INTO p VALUES (?,?,?,?,?,?,?,?,?)",
                        [KR_ACC, "001234", seq, chapter, path, topic, xbrl, kind, raw])

    def cover(self):
        self.kr(0, "", "", f'<COMPANY-NAME AREGCIK="{KR_ID}">주식회사 테스트</COMPANY-NAME>')

    def us(self, seq, text, kind="text", title=US_TITLE):
        self.db.execute("INSERT INTO p VALUES (?,?,?,?,?,?,?,?,?)",
                        [US_ACC, "EXAMPLE", seq, "10-K", title, "", None, kind, text])

    def read(self, kr=True):
        self.db.table("p").write_parquet(str(self.panel))
        args = ("KR", "001234", KR_ID) if kr else ("US", "EXAMPLE", US_ID)
        key = KR_ACC if kr else US_ACC
        return audit.read(*args, self.panel, {key}).get(key, [])

    def test_current_period_is_not_prior_period_or_other_scope(self):
        self.cover()
        self.kr(70, AUDIT, "1. 외부감사에 관한 사항", CURRENT, "table")
        rows = self.read()
        fields = {(s["scope"], s["topic"]): s["text"] for s in rows}
        self.assertEqual(len(rows), len(fields))
        self.assertTrue(all(s["kind"] == "audit" and s["title"].endswith("원문 블록 70") for s in rows))
        self.assertIn("영업권 손상", fields["CFS", "핵심감사사항"])
        self.assertIn("매출 인식", fields["OFS", "핵심감사사항"])
        self.assertIn("해당사항 없음", fields["OFS", "계속기업"])
        self.assertNotIn(("OFS", "비교연도 · 계속기업"), fields)
        self.assertIn("한정의견", fields["CFS", "감사의견"])
        self.assertNotIn("전기", fields["CFS", "감사의견"])
        self.assertIn("의견거절", fields["OFS", "비교연도 · 감사의견"])

    def test_unmarked_year_is_not_assumed_current(self):
        self.cover()
        self.kr(1, AUDIT, "감사", CURRENT.replace("(당기)", ""), "table")
        topics = {s["topic"] for s in self.read()}
        self.assertNotIn("감사의견", topics)
        self.assertIn("연도 미확인 · 감사의견", topics)

    def test_no_separate_scope_in_old_combined_format(self):
        self.cover()
        self.kr(8, AUDIT, "외부감사", "<TABLE><TR><TH>사업연도</TH><TH>감사인</TH><TH>감사의견</TH></TR>"
                "<TR><TD>제8기(당기)</TD><TD>감사인</TD><TD>적정</TD></TR></TABLE>", "table")
        item, = self.read()
        self.assertEqual(item["scope"], "unknown")
        self.assertIn("적정", item["text"])

    def test_layout_table_prose_scoped_and_numeric_cells_excluded(self):
        self.cover()
        self.kr(31, FIN, GROUP, '<TABLE BORDER="0"><TR><TE>연결회사는 기말 환율을 적용합니다.</TE></TR></TABLE>',
                "table", "외화환산", "NT_C_D123")
        self.kr(32, FIN, GROUP, '<TABLE BORDER="1"><TR><TD>123,456</TD></TR></TABLE>', "table")
        self.kr(33, FIN, GROUP, "<P>주요 외화 항목은 별도로 표시합니다.</P>", topic="외화환산", xbrl="NT_C_D123")
        self.kr(35, FIN, SEPARATE, "<P>별도재무제표는 원가법에 따라 작성합니다.</P>", topic="투자주식")
        self.kr(38, FIN, GROUP, "<P>범위가 상충하는 항목입니다.</P>", topic="거래", xbrl="NT_S_D456")
        items = {s["scope"]: s for s in self.read()}
        self.assertEqual(set(items), {"CFS", "OFS"})
        self.assertEqual(items["CFS"]["topic"], "외화환산")
        self.assertIn("원문 블록 31~33", items["CFS"]["title"])
        self.assertNotIn("123,456", items["CFS"]["text"])
        self.assertIn("원가법", items["OFS"]["text"])

    def test_no_invented_audit_opinion_from_omission(self):
        self.cover()
        self.kr(2, AUDIT, "감사", "<P>기업공시서식 작성기준에 따라 분기보고서에는 기재하지 않습니다.</P>")
        self.kr(3, FIN, GROUP, "<P>계속기업 관련 중요한 불확실성이 존재합니다.</P>", topic="위험")
        result = self.read()
        self.assertEqual({(s["kind"], s["topic"]) for s in result},
                         {("boilerplate", "기재 생략"), ("notes", "계속기업")})

    def test_identity_order_and_selection_fail_closed(self):
        self.cover()
        self.kr(1, AUDIT, "감사", CURRENT, "table")
        self.assertTrue(self.read())
        self.assertFalse(audit.read("kr", "001234", "00111111", self.panel, {KR_ACC}))
        self.assertFalse(audit.read("kr", "001234", KR_ID, self.panel, set()))
        self.assertFalse(audit.read("kr", "001234", KR_ID, self.panel, {"20240315000001"}))
        for assignment in ("blockOrder=0", "corp='000011'"):
            self.db.execute("BEGIN")
            self.db.execute(f"UPDATE p SET {assignment} WHERE blockOrder=1")
            self.assertFalse(self.read())
            self.db.execute("ROLLBACK")

    def test_us_explicit_notes_and_no_fabricated_headings(self):
        self.us(2, "NOTES TO CONSOLIDATED FINANCIAL STATEMENTS NOTE 1 — ACCOUNTING POLICIES "
                   "Our statements include subsidiaries. Note 2 – The company issues debt securities.")
        self.us(3, "Further payment details follow in the table.")
        self.us(4, "Item 9. Controls and Procedures", title="Item 9")
        first, second = self.read(False)
        self.assertEqual(first["topic"], "Note 1 · ACCOUNTING POLICIES")
        self.assertEqual(second["topic"], "Note 2")
        self.assertIn("Further payment", second["text"])
        self.assertNotIn("Controls", second["text"])
        self.assertEqual(first["scope"], "CFS")
        self.assertEqual(second["scope"], "CFS")

    def test_us_audit_procedures_and_cam_tables(self):
        self.us(15, REPORT)
        self.us(16, "<TABLE><TR><TD>Inventory Valuation Description of the Matter</TD></TR></TABLE>", "table")
        self.us(17, "<TABLE><TR><TD>How We Addressed the Matter in Our Audit</TD></TR></TABLE>", "table")
        result = {s["topic"]: s for s in self.read(False)}
        self.assertIn("present fairly", result["감사의견"]["text"])
        self.assertNotIn("PCAOB", result["감사의견"]["text"])
        self.assertEqual(result["감사인 책임"]["kind"], "boilerplate")
        self.assertIn("Inventory Valuation", result["핵심감사사항"]["text"])
        self.assertIn("원문 블록 16~17", result["핵심감사사항"]["title"])
        self.assertEqual(result["핵심감사사항 정의"]["kind"], "boilerplate")

    def test_us_cross_references_are_not_audits_or_notes(self):
        self.us(1, "See accompanying Notes to Consolidated Financial Statements. Refer to Note 1 – Policies.")
        self.us(2, "Report of Independent Registered Public Accounting Firm. See page 42.")
        self.us(3, "Report of Independent Registered Public Accounting Firm Opinion on Internal Control "
                   "We have audited internal control over financial reporting.")
        self.assertFalse(self.read(False))


if __name__ == "__main__":
    unittest.main()
