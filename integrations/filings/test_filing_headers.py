"""Synthetic periodic report corrections. No live account or network calls."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import filing_headers as fh


SYMBOL = "123450"
JOBS = {SYMBOL: dict(id="kr-00000123", issuer_id="00000123", country="kr", symbol=SYMBOL)}
ACC = "20241226000001"
DOC = ('<DOCUMENT-NAME ACODE="11014">분기보고서</DOCUMENT-NAME>'
       '<COMPANY-NAME AREGCIK="00000123">예시 주식회사</COMPANY-NAME>')
HEADER = DOC + "<P>정 정 신 고 (보고)</P>"
FILED = "<TD>2024년 12월 26일</TD>"
TERM = ('사업연도<TU AUNIT="PERIODFROM" AUNITVALUE="20240101"/>'
        '<TU AUNIT="PERIODTO" AUNITVALUE="20240930"/>')
TARGET = "<P>1. 정정대상 공시서류 : 제30기 3분기보고서</P>"
LABEL = "<TD>2. 정정대상 공시서류의 최초제출일 :</TD>"
DATE = "<TD>2024년 11월 14일</TD>"
TEXT = TARGET + LABEL + DATE + "<P>3. 정정사항</P>"


def cover(*blocks):
    return fh.covers([(SYMBOL, ACC, [HEADER, FILED, *blocks, TERM])], JOBS)[ACC]


class FilingHeaders(unittest.TestCase):
    def test_paragraph_table_and_same_day(self):
        for blocks in [[TEXT], [TARGET, "<P/>", LABEL + DATE], [TARGET, LABEL, DATE],
                       [TEXT, TEXT], [TARGET + LABEL + "2024.11.14. 3. 정정사유"],
                       [TARGET + LABEL + "<SPAN>2024-11-14</SPAN>"]]:
            with self.subTest(blocks=blocks):
                header = cover(*blocks)
                self.assertEqual(header["original_filed"], "2024-11-14")
                self.assertEqual(header["period_end"], "2024-09-30")
                self.assertTrue(header["amendment"])
        self.assertEqual(cover(LABEL + FILED)["original_filed"], "2024-12-26")

    def test_withhold_ambiguous_invalid_and_unrelated_dates(self):
        for blocks in [
            [DATE], [TARGET, LABEL], [TARGET, "최초제출일 : 2024년 11월 14일"],
            [LABEL + "2024년 11월 31일"], [LABEL + "2024.12.27"],
            [LABEL + "2024년 9월 30일"], [LABEL + "24.11.14"],
            [LABEL + "2024.11.14 또는 2024.11.15"],
            [TEXT, LABEL + "2024년 11월 15일"], [TEXT, *["<P/>"] * 12, LABEL + "2024.11.15"],
            [TEXT.replace("분기보고서", "사업보고서")],
            [TEXT.replace("분기보고서", "감사보고서")],
            [*["<P/>"] * 12, TEXT],
        ]:
            with self.subTest(blocks=blocks):
                self.assertNotIn("original_filed", cover(*blocks))

    def test_issuer_receipt_and_amendment_required(self):
        for symbol, header, filed in [
            ("000000", HEADER, FILED),
            (SYMBOL, HEADER.replace("00000123", "00000124"), FILED),
            (SYMBOL, HEADER.replace("11014", "11011"), FILED),
            (SYMBOL, HEADER, FILED.replace("26일", "25일")),
        ]:
            self.assertEqual(fh.covers([(symbol, ACC, [header, filed, TEXT, TERM])], JOBS), {})
        for header in [DOC, DOC + "정정문서 작성시 정정신고(보고)-대표이사등의확인.LCommon"]:
            result = fh.covers([(SYMBOL, ACC, [header, "귀중 " + FILED, TEXT, TERM])], JOBS)
            self.assertNotIn("original_filed", result[ACC])

    def test_printed_date_is_preserved_without_asserting_a_link(self):
        amended = SYMBOL, ACC, [HEADER, FILED, TEXT, TERM]
        peer = SYMBOL, "20241114000111", [DOC, "귀중 " + DATE, TERM]
        different = SYMBOL, peer[1], [DOC, "귀중 " + DATE, TERM.replace("2024", "2023")]
        duplicate = SYMBOL, "20241114000222", peer[2]
        for rows in [[peer, amended], [amended, different], [amended, peer, duplicate]]:
            self.assertEqual(fh.covers(rows, JOBS)[ACC]["original_filed"], "2024-11-14")

    def test_versioned_cache_isolated_from_legacy(self):
        with TemporaryDirectory() as folder, patch.object(fh.source, "ROOT", Path(folder)):
            root = Path(folder)
            path = root / "sample.parquet"
            with duckdb.connect() as db:
                db.execute("CREATE TABLE t(corp VARCHAR, rceptNo VARCHAR, chapter VARCHAR, blockOrder INTEGER, contentRaw VARCHAR)")
                db.executemany("INSERT INTO t VALUES (?, ?, '', ?, ?)", [
                    (SYMBOL, ACC, i, b) for i, b in enumerate([HEADER, FILED, TEXT, TERM])])
                db.table("t").write_parquet(str(path))
            digest = sha256(path.read_bytes()).hexdigest()
            (root / "kr").mkdir()
            path.rename(root / "kr" / (digest + ".parquet"))
            legacy = root / "headers" / (digest + ".json")
            legacy.parent.mkdir()
            legacy.write_text("{}", encoding="utf-8")
            plan = dict(jobs=[dict(JOBS[SYMBOL], panel=dict(sha=digest))])
            records = fh.korea(plan)
            self.assertEqual(records[ACC]["original_filed"], "2024-11-14")
            self.assertEqual(fh.korea(plan), records)
            changed = dict(plan["jobs"][0], id="kr-00000999", issuer_id="00000999")
            self.assertEqual(fh.korea(dict(jobs=[changed])), {})
            self.assertEqual(json.loads(legacy.read_bytes()), {})
