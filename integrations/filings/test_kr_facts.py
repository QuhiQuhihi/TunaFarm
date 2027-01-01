"""Offline synthetic checks of DART current-period columns and archive linkage."""

import hashlib
import json
import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
if __package__:
    from . import kr_facts
else:
    import kr_facts


def table(*rows):
    return "<table>" + "".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows
    ) + "</table>"


ASSETS = table(["연결 재무상태표"], ["제 3기 반기말 2025.06.30 현재"], ["(단위:원)"]) + table(
    ["", "제3기반기말", "제2기말"], ["자산총계", "2,000", "1,000"], ["자본과부채총계", "2,000", "1,000"]
)
CASH = table(["반기연결현금흐름표"], ["제3기반기2025년1월1일부터2025년6월30일까지"], ["(단위:천원)"]) + table(
    ["과목", "주석", "제3기반기", "제2기반기"], ["영업활동으로인한현금흐름", "", "", "(1,230)", "", "300"]
)


class ExtraFacts(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.feed = Path(tmp.name)
        self.archive = self.feed / "kr_financials"
        self.path = self.archive / "123456" / "20250814000001-42.html"
        self.path.parent.mkdir(parents=True)

    def put(self, html):
        self.path.write_bytes(html.encode())
        item = dict(accession="20250814000001", report="2025-06-30", filed="2025-08-14",
                    acquired_at="2025-08-15T12:00:00+00:00", path="123456/" + self.path.name,
                    source_url="https://dart.fss.or.kr/report/viewer.do?rcpNo=20250814000001&dcmNo=42",
                    sha256=hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.manifest = {"issuers": {"123456": {"corp": "98765432", "reports": [item]}}}
        (self.archive / "current.json").write_text(json.dumps(self.manifest), encoding="utf-8")
        with closing(sqlite3.connect(self.feed / "current.sqlite")) as db:
            db.execute("""CREATE TABLE fact(symbol,issuer_id,source,period_end,filed,accepted_at,
                          available_at,acquired_at,accession,source_url,source_version)""")
            db.execute("""INSERT INTO fact VALUES ('123456','98765432','DART',:report,:filed,
                         NULL,NULL,:acquired_at,:accession,:source_url,:sha256)""", item)
            db.commit()

    def test_closing_balance_negative_ytd_and_original_fields(self):
        self.put(ASSETS + CASH)
        balance, cash = list(kr_facts.extra(self.feed))
        self.assertEqual((balance["period_kind"], balance["value"]), ("instant", 2000))
        self.assertEqual(balance["period_start"], balance["period_end"])
        self.assertEqual((cash["period_kind"], cash["value"]), ("six_month", -1230000))
        self.assertEqual(cash["period_start"], "2025-01-01")
        self.assertIsNone(cash["available_at"])
        fields = json.loads(cash["original_fields"])
        self.assertEqual((fields["raw"], fields["scale"]), ("(1,230)", 1000))
        for key in ("metric", "concept", "unit", "accession", "value", "source_url"):
            self.assertEqual(fields[key], cash[key])

    def test_duplicate_and_unbalanced_are_suppressed_independently(self):
        self.put(ASSETS.replace("2,000", "2,001", 1) + CASH)
        self.assertEqual([v["metric"] for v in kr_facts.extra(self.feed)], ["operating_cash_flow"])
        for invalid in (CASH + CASH, CASH.replace("1월1일", "4월1일"),
                        CASH.replace("천원", "천달러"), CASH.replace("(1,230)", "-"),
                        CASH.replace("제2기반기", "제3기반기")):
            with self.assertRaises(ValueError):
                kr_facts.parse(invalid, kr_facts.date(2025, 6, 30), "operating_cash_flow")

    def test_archive_tamper_is_rejected(self):
        self.put(ASSETS + CASH)
        self.path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "해시"):
            list(kr_facts.extra(self.feed))

    def test_xbrl_heading_outside_table_needs_consolidated_scope(self):
        special = ("<p>2. 연결 재무제표</p><P class='table-group-xbrl'>재무상태표</P>"
                   + ASSETS.replace("<tr><td>연결 재무상태표</td></tr>", ""))
        self.put(special)
        self.assertEqual([row["value"] for row in kr_facts.extra(self.feed)], [2000])
        with self.assertRaises(ValueError):
            kr_facts.parse(special.replace("연결", "별도"), kr_facts.date(2025, 6, 30), "assets")

    def test_mislinked_issuer_is_rejected(self):
        self.put(ASSETS)
        self.manifest["issuers"]["123456"]["corp"] = "00000001"
        (self.archive / "current.json").write_text(json.dumps(self.manifest), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "식별자"):
            list(kr_facts.extra(self.feed))
