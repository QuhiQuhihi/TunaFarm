"""Offline provenance and selection checks for the US filing importer."""

import gzip
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import us
else:
    import us


class USImport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / "raw").mkdir()
        self.acc = "0000123456-22-123456"
        self.url = us.SEC + "123456/000012345622123456/report.htm"
        self.docs = {self.acc: dict(symbol="ABC", issuer_id="0000123456", filed="2022-01-03",
                                    accession=self.acc, form="10-Q", source_url=self.url)}
        self.row = [self.acc, "0000123456", "ABC", "10-Q", "2022-01-03", self.url,
                    0, "Item 1", "Financial statements"]

    def test_exact_and_padded_cik(self):
        second = self.row[:5] + [self.url.replace("/123456/", "/0000123456/"), 1, "Item 2", "MD&A"]
        selected, failed = us.match(self.docs, [self.row, second])
        self.assertFalse(failed)
        self.assertEqual(selected[self.acc][-1], {"title": "Item 2", "text": "MD&A"})

    def test_bad_section_rejects_document(self):
        for i, value in [(1, "9999999999"), (2, "XYZ"), (3, "10-Q/A"), (4, "2022-01-04"),
                         (5, self.url + ".invalid"), (6, 0), (7, ""), (8, None)]:
            with self.subTest(column=i):
                broken = self.row[:]
                broken[6] = 1
                broken[i] = value
                selected, failed = us.match(self.docs, [self.row, broken])
                self.assertFalse(selected)
                self.assertIn(self.acc, failed)

    def test_no_inferred_text(self):
        selected, failed = us.match(self.docs, [self.row[:-1] + ["  "]])
        self.assertFalse(selected)
        self.assertEqual(failed[self.acc], "missing_extract")
        self.assertEqual(us.match(self.docs, [["unregistered"] + self.row[1:]])[1], failed)

    def test_issuer_inline_filing(self):
        raw = b"""<html xmlns="http://www.w3.org/1999/xhtml"><body>
            <div><hidden>
            <fact name="dei:EntityCentralIndexKey">0000123456</fact>
            <fact name="dei:DocumentType">10-Q</fact>
            <fact name="dei:TradingSymbol">ABC</fact>
            <fact name="dei:DocumentPeriodEndDate">January 31, 2026</fact>
            <fact name="dei:AmendmentFlag">false</fact></hidden></div>
            <div>Introduction</div><div>Item 1. Financial Statements</div>
            <div>The figures are <span>unaudited.</span></div></body></html>"""
        doc = dict(self.docs[self.acc], source_url="abc-20260131.htm")
        sections = us.ix_sections(raw, doc)
        self.assertEqual(sections[0]["text"], "Introduction")
        self.assertIn("The figures are unaudited.", sections[1]["text"])
        with self.assertRaises(ValueError):
            us.ix_sections(raw, dict(doc, source_url="abc-20260130.htm"))
        with self.assertRaises(ValueError):
            us.ix_sections(raw, dict(doc, issuer_id="0000000001"))

    def test_accession_filter_and_dates(self):
        db = sqlite3.connect(self.folder / "current.sqlite")
        db.execute("CREATE TABLE fact(symbol,issuer_id,accession,filed,source)")
        for day, acc in [("2022-01-02", "outside"), ("2022-01-03", self.acc),
                         ("2026-12-24", "0000123456-26-111111"), ("2026-12-25", "outside")]:
            db.execute("INSERT INTO fact VALUES('ABC','0000123456',?,?,'SEC XBRL')", (acc, day))
        db.commit()
        db.close()
        feed = self.folder / "us_financials"
        (feed / "raw").mkdir(parents=True)
        data = us.encode({"cik": "0000123456", "filings": {"recent": {
            "accessionNumber": [self.acc], "form": ["10-Q"], "filingDate": ["2022-01-03"],
            "primaryDocument": ["report.htm"]}}})
        key = us.digest(data)
        (feed / "raw" / (key + ".json.gz")).write_bytes(gzip.compress(data))
        src = dict(sha256=key, source_url="https://data.sec.gov/submissions/CIK0000123456.json")
        (feed / "manifest.json").write_bytes(us.encode({"issuers": {"ABC": {
            "cik": "0000123456", "sources": [src]}}}))
        docs = us.targets(self.folder)["ABC"]
        self.assertEqual(len(docs), 2)
        self.assertEqual(docs[self.acc], self.docs[self.acc])
        self.assertEqual(us.match(docs, [self.row])[1], {"0000123456-26-111111": "missing_submission"})

    def test_raw_integrity_and_immutable_json(self):
        data = b"parquet"
        key = us.digest(data)
        raw = self.folder / "raw" / (key + ".gz")
        raw.write_bytes(gzip.compress(data))
        self.assertEqual(us.unpack(raw, key), data)
        with self.assertRaises(ValueError):
            us.unpack(raw, "0" * 64)
        args = self.folder, self.docs, raw, data, us.BASE + "/edgar/docs/ABC.parquet"
        with patch.object(us, "read_rows", return_value=[self.row]):
            self.assertFalse(us.publish(*args))
            self.assertFalse(us.publish(*args))
            result = json.loads((self.folder / (self.acc + ".json")).read_bytes())
            self.assertEqual(result["sha256"], key)
            self.assertEqual(result["raw_kind"], "dartlab_parquet")
            self.row[-1] = "changed body"
            with self.assertRaises(ValueError):
                us.publish(*args)

    def test_throttle_stops_remaining_source_requests(self):
        docs = {acc: {"accession": acc} for acc in us.IR_FILES}
        failures = {acc: "missing_extract" for acc in docs}
        denied = us.HTTPError("https://ir.applieddigital.com", 429, "stop", {}, None)
        with (patch.object(us, "targets", return_value={"APLD": docs}),
              patch.object(us, "catalog", return_value={"edgar/docs/APLD.parquet": {}}),
              patch.object(us, "capture", return_value=()),
              patch.object(us, "publish", return_value=failures),
              patch.object(us, "issuer_copy", side_effect=denied) as fetch):
            result = us.run(self.folder, self.folder)
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(result["matched"], 0)
            self.assertEqual(result["reasons"]["issuer_HTTP_429"], 1)


if __name__ == "__main__":
    unittest.main()
