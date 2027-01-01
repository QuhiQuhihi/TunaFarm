"""Exercise the local DartLab reader without any live service or financial files."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import duckdb

if __package__:
    from . import market_kr as kr
else:
    import market_kr as kr


ACC = "20250814000001"
DAY = "2025-08-14"
SYMBOL = "123456"
ISSUER = "00000123"
HEADER = ('<DOCUMENT-NAME ACODE="11012">반기보고서</DOCUMENT-NAME>'
          '<COMPANY-NAME AREGCIK="00000123">예시기업</COMPANY-NAME>')
PERIOD = ('<TD>사업연도</TD><TU AUNIT="PERIODFROM" AUNITVALUE="20250101"/>'
          '<TU AUNIT="PERIODTO" AUNITVALUE="20250630"/>')
FILING = '<TD>금융위원회 한국거래소 귀중</TD><TD>2025년 8월 14일</TD>'


class MarketKorea(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.finance = Path(tmp.name) / "finance.parquet"
        self.panel = Path(tmp.name) / "panel.parquet"
        with duckdb.connect(":memory:") as db:
            db.execute("""create table panel(rceptNo varchar, corp varchar, chapter varchar,
                        sectionPath varchar, leafType varchar, blockOrder int, contentRaw varchar, period varchar)""")
            for i, raw in enumerate([HEADER, PERIOD, FILING, "<P>클라우드 사업입니다.</P>", "<TABLE>secret</TABLE>"]):
                db.execute("insert into panel values (?,?,?,?,?,?,?,?)", [
                    ACC, SYMBOL, "" if i<3 else "II. 사업의 내용", "사업", "text" if i in (0,3) else "table",
                    i, raw, "2025Q2"])
            db.execute("""create table finance (rcept_no varchar, stock_code varchar, corp_code varchar,
                    fs_div varchar, bsns_year varchar, reprt_code varchar, sj_div varchar,
                    account_id varchar, account_nm varchar, thstrm_amount varchar,
                    thstrm_add_amount varchar, currency varchar, collect_status varchar)""")
            for scope, stmt, concept, value, cumulative in [
                ("CFS","IS","ifrs-full_Revenue","100","210"),
                ("OFS","IS","ifrs-full_Revenue","999","888"),
                ("CFS","CF","ifrs-full_CashFlowsFromUsedInOperatingActivities","-56",None),
                ("CFS","BS","ifrs-full_Assets","1234",None),
            ]:
                db.execute("insert into finance values (?,?,?,?,?,?,?,?,?,?,?,?,?)", [
                    ACC,SYMBOL,ISSUER,scope,"2025","11012",stmt,concept,concept,
                    value,cumulative,"KRW","collected"])
            db.table("panel").write_parquet(str(self.panel))
            db.table("finance").write_parquet(str(self.finance))

    def test_same_accession_statement_and_quarter_columns(self):
        doc, = kr.read(SYMBOL, ISSUER, self.finance, self.panel, DAY, DAY)
        self.assertEqual(doc["sections"][0]["text"], "클라우드 사업입니다.")
        self.assertEqual(doc["filed"], DAY)
        self.assertEqual({(r["metric"],r["value"],r["period_start"]) for r in doc["facts"]}, {
            ("assets",1234,"2025-06-30"), ("operating_cash_flow",-56,"2025-01-01"),
            ("revenue",100,"2025-04-01"), ("revenue",210,"2025-01-01")})

    def test_identity_and_date_boundaries(self):
        for symbol, issuer, end in [(SYMBOL,"12345678",DAY),("111111",ISSUER,DAY),
                                    (SYMBOL,ISSUER,"2025-08-13")]:
            self.assertFalse(kr.read(symbol, issuer, self.finance, self.panel, "2025-08-01", end))
        doc, = kr.read(SYMBOL, ISSUER, None, self.panel, DAY, DAY)
        self.assertTrue(doc["sections"])
        self.assertFalse(doc["facts"])
        self.assertFalse(kr.read(SYMBOL, ISSUER, self.finance, None, DAY, DAY))

    def test_cover_and_ambiguity(self):
        self.assertIsNone(kr._cover([HEADER, PERIOD, FILING], ISSUER, "20250815000001"))
        valid = kr._cover([HEADER, PERIOD, FILING], ISSUER, ACC)
        first = ["2025","11012","IS","ifrs-full_Revenue","매출액","8","12","KRW"]
        second = [*first[:5],"9","12","KRW"]
        accepted, = kr._facts([first,second], valid["term"])
        self.assertEqual(accepted["period_kind"], "six_month")
        no_date = kr._cover([HEADER, FILING], ISSUER, ACC)
        self.assertFalse(kr._facts([first], no_date["term"]))
