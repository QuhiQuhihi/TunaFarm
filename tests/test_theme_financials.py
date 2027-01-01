"""Offline SEC checks using individual reported facts from the public Apple filings.

https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json
https://data.sec.gov/submissions/CIK0000320193.json
"""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tuna_farm import theme_financials as feed

_CIK = "0000320193"
_CONCEPT = "RevenueFromContractWithCustomerExcludingAssessedTax"
_QUARTER = {"start": "2026-03-29", "end": "2026-06-27", "val": 109417000000, "accn": "0000320193-26-000020",
            "fy": 2026, "fp": "Q3", "form": "10-Q", "filed": "2026-07-31", "frame": "CY2026Q2"}
_YTD = {"start": "2025-09-28", "end": "2026-06-27", "val": 364357000000, "accn": "0000320193-26-000020",
        "fy": 2026, "fp": "Q3", "form": "10-Q", "filed": "2026-07-31"}
_FY = {"start": "2025-09-28", "end": "2026-09-26", "val": 478834000000, "accn": "0000320193-26-000026",
       "fy": 2026, "fp": "FY", "form": "10-K", "filed": "2026-11-03", "frame": "CY2026"}
_REPORTS = {
    "cik": _CIK, "filings": {"files": [], "recent": {
        "accessionNumber": [_FY["accn"], _QUARTER["accn"]], "filingDate": [_FY["filed"], _QUARTER["filed"]],
        "reportDate": [_FY["end"], _QUARTER["end"]], "form": ["10-K", "10-Q"],
        "acceptanceDateTime": ["2026-11-03T13:05:15.000Z", "2026-07-31T10:01:02.000Z"],
    }},
}


def _facts(*rows):
    return {"cik": 320193, "entityName": "Apple Inc.",
            "facts": {"us-gaap": {_CONCEPT: {"units": {"USD": rows}}}}}


class FinancialsTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.companies = self.folder / "issuers.json"
        self.companies.write_bytes(feed._encode({"AAPL": {"cik": _CIK, "name": "Apple Inc."}}))
        self.fetch = self.enterContext(patch.object(feed, "_download"))
        self.enterContext(patch.object(feed, "_now", return_value="2026-12-26T12:49:14+00:00"))

    def test_observed_quarter_cumulative_and_annual_stay_separate(self):
        doc = _facts(_YTD, _QUARTER, _FY)
        doc["facts"]["us-gaap"]["EarningsPerShareDiluted"] = {"units": {
            "USD/shares": [{**_QUARTER, "val": 2.02}]}}
        self.fetch.side_effect = [feed._encode(doc), feed._encode(_REPORTS)]
        result = feed.refresh(self.folder)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["accessions"], 2)
        self.assertEqual(result["accepted"], 4)
        self.assertEqual(result["quarterly_records"], 2)
        self.assertEqual(result["quarterly_periods"], 1)
        self.assertEqual(result["quarterly_end"], _QUARTER["end"])
        self.assertEqual(result["period_end"], _FY["end"])
        item = result["issuers"]["AAPL"]
        body = (self.folder / item["path"]).read_bytes()
        self.assertEqual(hashlib.sha256(body).hexdigest(), item["sha256"])
        rows = json.loads(body)["records"]
        self.assertCountEqual([r["period_kind"] for r in rows], ["quarter", "quarter", "nine_month", "annual"])
        quarter, = [r for r in rows if r["metric"] == "revenue" and r["period_kind"] == "quarter"]
        self.assertEqual(quarter["value"], _QUARTER["val"])
        self.assertEqual(quarter["filing_fp"], "Q3")
        self.assertEqual(quarter["duration_days"], 91)
        self.assertEqual(quarter["first_filed"], _QUARTER["filed"])
        self.assertEqual(quarter["accepted_at"], "2026-07-31T10:01:02.000Z")
        self.assertIsNone(quarter["available_at"])
        self.assertIn(_QUARTER["accn"], quarter["source_url"])
        self.assertEqual(feed.refresh(self.folder), result)
        self.assertEqual(self.fetch.call_count, 2)

    def test_updated_capture_and_failed_attempt_preserve_previous_versions(self):
        self.fetch.side_effect = [feed._encode(_facts(_QUARTER)), feed._encode(_REPORTS),
                                  feed._encode(_facts(_FY, _QUARTER)), feed._encode(_REPORTS), OSError()]
        first = feed.refresh(self.folder)["issuers"]["AAPL"]
        data = (self.folder / first["path"]).read_bytes()
        latest = feed.refresh(self.folder, bootstrap=True)["issuers"]["AAPL"]
        self.assertNotEqual(first["path"], latest["path"])
        failure = feed.refresh(self.folder, bootstrap=True)
        self.assertEqual(failure["status"], "withheld")
        self.assertEqual(failure["succeeded"], 0)
        self.assertEqual(failure["issuers"]["AAPL"]["status"], "stale")
        self.assertEqual(failure["issuers"]["AAPL"]["path"], latest["path"])
        self.assertEqual((self.folder / first["path"]).read_bytes(), data)
        self.assertEqual(len(list((self.folder / "manifests").glob("*.json"))), 3)

    def test_refuses_bad_inputs_before_network_and_missing_dates_never_become_acceptance(self):
        self.companies.write_bytes(feed._encode({"AAPL": {"name": "Apple Inc.", "cik": "../bad"}}))
        with self.assertRaises(ValueError):
            feed.refresh(self.folder)
        self.fetch.assert_not_called()
        records, excluded = feed._extract(_facts(_QUARTER, _FY), _CIK, {}, "2026-07-31")
        self.assertEqual(excluded, 1)
        self.assertEqual(len(records), 1)
        self.assertIsNone(records[0]["accepted_at"])
        self.assertIsNone(records[0]["available_at"])

    def test_invalid_fact_never_turns_into_zero(self):
        for change in ({"val": None}, {"val": True}, {"val": float("nan")}, {"accn": ""}, {"start": "bad"}):
            with self.subTest(change=change):
                self.assertEqual(feed._extract(_facts({**_QUARTER, **change}), _CIK, {}, "2026-12-26"), ([], 1))

    def test_denial_stops_all_further_requests(self):
        self.companies.write_bytes(feed._encode({"AAPL": {"cik": _CIK, "name": "Apple Inc."},
                                                "NICE": {"cik": "0001003935", "name": "NICE LTD."}}))
        self.fetch.side_effect = feed._Denied("SEC HTTP 429")
        result = feed.refresh(self.folder, bootstrap=True)
        self.assertEqual(self.fetch.call_count, 1)
        self.assertEqual(result["failed"], 2)
        self.assertEqual(result["records"], 0)
        self.assertTrue(result["diagnostics"])
