"""Offline DART narrative fixtures. Run python -B integrations/filings/test_kr.py."""

import gzip
import hashlib
import json
import sqlite3
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__:
    from . import kr
else:
    import kr


ITEM = dict(accession="20230304000001", issuer_id="12345678", symbol="123456",
            filed="2023-03-04", form="사업보고서", document_id="75")


def node(n, title, element):
    fields = dict(text=title, rcpNo=ITEM["accession"], dcmNo="75", eleId=element,
                  offset=500, length=400, dtd="dart4.xsd")
    return f"var node{n} = {{}};" + "".join(
        f"""node{n}['{key}'] = "{value}";""" for key, value in fields.items()
    )


TOC = (
    "<title>테스트/사업보고서/2023.03.04</title>openCorpInfoNew('12345678',"
    + node(1, "Ⅱ. 사업의 내용", 1)
    + node(2, "1. 사업의 개요", 2)
    + node(1, "IV. 이사의 경영진단 및 분석의견", 3)
).encode()
BUSINESS = """<body>
<p class='section-1'>Ⅱ. 사업의 내용</p>
<p class='section-2'><a name='toc2'>1. 사업의 개요</a></p>
<p>서비스&nbsp;사업을 <span>영위합니다.</span><br>연구 개발</p>
<script>ignored</script>
<table><tr><td>매출</td><td>2</td></tr></table>
</body>""".encode()
MANAGEMENT = """<body><p class='section-1'>IV. 이사의 경영진단 및 분석의견</p>
<p>다음 분기에는 고객 수요가 증가할 전망입니다.</p></body>""".encode()


class DartTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder / (ITEM["accession"] + ".json")

    def capture(self, toc=TOC, business=BUSINESS, management=MANAGEMENT, item=ITEM):
        responses = iter((toc, business, management))
        return kr.collect(self.folder, item, lambda url: next(responses))

    def test_verified_idempotent_annual(self):
        self.assertEqual(self.capture(), "saved")
        data = json.loads(self.path.read_bytes())
        business, review = data["sections"]
        self.assertEqual([business["section_id"], review["section_id"]], ["2", "3"])
        self.assertIn("서비스 사업을 영위합니다.\n연구 개발", business["text"])
        self.assertNotIn("ignored", business["text"])
        self.assertIn("전망", review["text"])
        self.assertIn("eleId=3", review["source_url"])
        for key, raw in [("sha256", BUSINESS), ("management_sha256", MANAGEMENT), ("toc_sha256", TOC)]:
            self.assertEqual(data[key], hashlib.sha256(raw).hexdigest())
            archive = self.folder / "raw" / (data[key] + ".gz")
            self.assertEqual(gzip.decompress(archive.read_bytes()), raw)
        self.assertEqual(kr.collect(self.folder, ITEM, self.fail), "cached")

    def test_wrong_issuer_document_or_unsafe_parameter(self):
        for old, new in [(b"12345678", b"12345679"), (b'"75"', b'"99"'),
                         (b"2023.03.04", b"2023.03.05"), (b"dart4.xsd", b"dart4.xsd&k=1")]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                self.capture(toc=TOC.replace(old, new))
        self.assertFalse(self.path.exists())

    def test_incomplete_and_table_only_are_not_published(self):
        bad = [BUSINESS.split(b"</body>")[0],
               BUSINESS.replace("사업의 개요".encode(), "기타 자료".encode()),
               BUSINESS[:BUSINESS.index(b"<p>")] + BUSINESS[BUSINESS.index(b"<table>"):],
               MANAGEMENT]
        for raw in bad:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.capture(business=raw)
        with self.assertRaises(ValueError):
            self.capture(management=BUSINESS)
        self.assertFalse(self.path.exists())

    def test_quarter_does_not_fetch_annual_review(self):
        toc = TOC.replace("사업보고서".encode(), "분기보고서".encode())
        urls = []
        responses = iter((toc, BUSINESS))
        def fetch(url):
            urls.append(url)
            return next(responses)
        kr.collect(self.folder, dict(ITEM, form="분기보고서"), fetch)
        self.assertEqual(len(urls), 2)
        self.assertNotIn("management_sha256", json.loads(self.path.read_bytes()))

    def test_cache_tamper_rejected_before_request(self):
        self.capture()
        raw = self.folder / "raw" / (hashlib.sha256(MANAGEMENT).hexdigest() + ".gz")
        raw.write_bytes(gzip.compress(BUSINESS))
        with self.assertRaisesRegex(ValueError, "해시"):
            kr.collect(self.folder, ITEM, self.fail)

    def test_archive_text_and_timestamp_revalidated(self):
        self.capture()
        prior = json.loads(self.path.read_bytes())
        for change in (dict(retrieved_at="2023-03-04T08:00:00"), dict(sections=[])):
            self.path.write_text(json.dumps(prior | change), encoding="utf-8")
            with self.assertRaises(ValueError):
                kr.collect(self.folder, ITEM, self.fail)

    def test_duplicate_section_id_rejected(self):
        duplicate = TOC.replace(b"""node2['eleId'] = "2";""", b"""node2['eleId'] = "1";""")
        with self.assertRaises(ValueError):
            self.capture(toc=duplicate)
        self.assertFalse(self.path.exists())

    def test_boundary_and_duplicate_facts(self):
        db = self.folder / "source.sqlite"
        fields = (ITEM["accession"], ITEM["issuer_id"], ITEM["symbol"], ITEM["filed"],
                  "2022-12-31", kr._VIEW + "rcpNo=" + ITEM["accession"] + "&dcmNo=75")
        with closing(sqlite3.connect(db)) as con:
            con.execute("CREATE TABLE fact(source, accession, issuer_id, symbol, filed, period_end, source_url)")
            con.executemany("INSERT INTO fact VALUES('DART',?,?,?,?,?,?)", [fields, fields])
            con.commit()
        day = date(2023, 3, 4)
        self.assertEqual(kr.receipts(db, day, day), {ITEM["accession"]: ITEM})
        self.assertFalse(kr.receipts(db, day.replace(day=5), day.replace(day=6)))
        with closing(sqlite3.connect(db)) as con:
            con.execute("INSERT INTO fact VALUES('DART',?,?,?,?,?,?)", (*fields[:-1], fields[-1] + "1"))
            con.commit()
        with self.assertRaises(ValueError):
            kr.receipts(db, day, day)


if __name__ == "__main__":
    unittest.main()
