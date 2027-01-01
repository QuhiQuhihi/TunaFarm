"""Offline checks of published quarterly and prior-year columns in two 6-K exhibits.

https://www.sec.gov/Archives/edgar/data/1003935/000117891321003489/exhibit_99-1.htm
https://www.sec.gov/Archives/edgar/data/1003935/000117891322003925/exhibit_99-1.htm
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tuna_farm import theme_financials as sec
from tuna_farm import theme_supplement as supplement

_CIK = "0001003935"
_ORIGINAL = "0001178913-21-003489"
_LATER = "0001178913-22-003925"
_DOC = {
    "cik": _CIK, "symbol": "NICE", "captured_at": "2026-12-26T12:55:03+00:00",
    "basis": "US GAAP", "section": "Consolidated Statements of Income",
    "unit": "USD thousands except per share", "exhibit": "99.1",
    "releases": [
        {"accession": _ORIGINAL, "end": "2021-09-30", "release_date": "2021-11-11",
         "source_url": "https://www.sec.gov/Archives/edgar/data/1003935/000117891321003489/exhibit_99-1.htm",
         "current": {"revenue": 490404, "gross_profit": 329561, "operating_income": 64169, "net_income": 47228,
                     "eps_basic": .75, "eps_diluted": .7}},
        {"accession": _LATER, "end": "2022-09-30", "release_date": "2022-11-10",
         "source_url": "https://www.sec.gov/Archives/edgar/data/1003935/000117891322003925/exhibit_99-1.htm",
         "current": {"revenue": 554724, "gross_profit": 383942, "operating_income": 90295, "net_income": 71246,
                     "eps_basic": 1.12, "eps_diluted": 1.07},
         "prior_year": {"revenue": 493829, "gross_profit": 332986, "operating_income": 67594, "net_income": 50653,
                        "eps_basic": .8, "eps_diluted": .75}},
    ],
}


class SupplementalTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.primary, self.folder = root / "us_financials", root / "us_supplement"
        self.folder.mkdir()
        self.enterContext(patch.object(sec, "_now", return_value=_DOC["captured_at"]))
        self.enterContext(patch.object(sec, "_download", side_effect=AssertionError("unexpected request")))
        recent = {"accessionNumber": [_ORIGINAL, _LATER], "form": ["6-K", "6-K"],
                  "filingDate": ["2021-11-12", "2022-11-10"], "reportDate": ["2021-11-12", "2022-11-10"],
                  "acceptanceDateTime": ["2021-11-12T11:10:38.000Z", "2022-11-10T13:05:35.000Z"]}
        source = sec._archive(self.primary, "raw", sec._encode({"cik": _CIK, "filings": {"recent": recent}}))
        source["source_url"] = "https://data.sec.gov/submissions/CIK0001003935.json"
        self.raw = self.primary / source["path"]
        entity = {"name": "NICE LTD.", "cik": _CIK, "sources": [source], "status": "ok"}
        (self.primary / "manifest.json").write_bytes(sec._encode({"issuers": {"NICE": entity}}))
        self.path = self.folder / "releases.json"
        self.path.write_bytes(sec._encode(_DOC))

    def test_original_and_later_comparative_are_dated_and_scaled_independently(self):
        result = supplement.refresh(self.folder)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["quarterly_periods"], 2)
        self.assertEqual((result["current"], result["comparative"], result["differences"]), (12, 6, 6))
        path = self.folder / result["issuers"]["NICE"]["path"]
        records = json.loads(path.read_text(encoding="utf-8"))["records"]
        original, later = [r for r in records if r["metric"] == "revenue" and r["end"] == "2021-09-30"]
        self.assertEqual(original["value"], 490404000)
        self.assertEqual(original["release_date"], "2021-11-11")
        self.assertEqual(original["filed"], "2021-11-12")
        self.assertIsNone(original["available_at"])
        self.assertEqual(later["first_filed"], original["filed"])
        self.assertEqual(later["filed"], "2022-11-10")
        self.assertEqual(later["value"], 493829000)
        self.assertTrue(later["differs_from_original"])
        self.assertEqual([r["value"] for r in records if r["metric"] == "eps_diluted"], [.70, .75, 1.07])
        self.assertEqual(result, supplement.refresh(self.folder, bootstrap=True))

    def test_no_unverified_exhibit_or_missing_fact(self):
        for changes in ({"accession": _LATER}, {"source_url": ""}, {"end": "2021-10-01"}, {"current": {}}):
            doc = {**_DOC, "releases": [{**_DOC["releases"][0], **changes}]}
            self.path.write_bytes(sec._encode(doc))
            result = supplement.refresh(self.folder)
            self.assertEqual(result["status"], "withheld")
            self.assertFalse(result["records"])

    def test_source_integrity_failure_preserves_previously_checked_version(self):
        result = supplement.refresh(self.folder)
        prior = self.folder / result["issuers"]["NICE"]["path"]
        body = prior.read_bytes()
        self.raw.write_bytes(b"")
        self.assertEqual(supplement.refresh(self.folder)["status"], "withheld")
        self.assertEqual(prior.read_bytes(), body)
