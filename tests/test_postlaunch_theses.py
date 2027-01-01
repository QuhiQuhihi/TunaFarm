"""Offline launch evidence for the ten ACE pilot funds."""

import unittest
from unittest.mock import patch

from tuna_farm import postlaunch_theses as theses
from tuna_farm.ace_disclosure import _FUNDS
from tuna_farm.lab_log import digest

_LISTINGS = {
    "469150": "2023-10-17",
    "446770": "2022-11-15",
    "0279G0": "2026-12-01",
    "0252V0": "2026-10-20",
    "483340": "2024-06-11",
    "483320": "2024-06-11",
    "483330": "2024-06-11",
    "0127P0": "2025-11-11",
    "494330": "2024-10-15",
    "0221Z0": "2026-07-21",
}


def fund(ticker):
    issuer, isin, strategy, _, benchmark = _FUNDS[ticker]
    return {
        "scope": "public",
        "fund_id": ticker,
        "issuer_fund_id": issuer,
        "isin": isin,
        "strategy": strategy,
        "listing_date": _LISTINGS[ticker],
        "benchmark_name": benchmark,
        "snapshot_date": "2026-12-23",
    }


class LaunchThesesTest(unittest.TestCase):
    def test_all_public_launch_reports_predate_listing(self):
        seen = set()
        for ticker, listed in _LISTINGS.items():
            with self.subTest(ticker=ticker):
                report = theses.read(fund(ticker))
                self.assertEqual(report["scope"], "before")
                for key in ("date", "benchmark_date"):
                    self.assertLess(report[key], listed)
                for key in ("url", "benchmark_url"):
                    self.assertTrue(report[key].startswith("https://"))
                for key in (
                    "name",
                    "title",
                    "publisher",
                    "benchmark",
                    "benchmark_title",
                    "thesis",
                    "test",
                    "counter",
                    "note",
                ):
                    self.assertTrue(report[key].strip())
                self.assertNotIn(report["test"], seen)
                seen.add(report["test"])
                self.assertEqual(report.pop("digest"), digest(report))

    def test_original_name_and_index_survive_later_changes(self):
        self.assertEqual(theses.read(fund("469150"))["name"], "ACE AI반도체포커스")
        current = fund("0127P0")
        report = theses.read(current)
        self.assertIn("Morningstar", current["benchmark_name"])
        self.assertIn("CRSP", report["benchmark"])
        report["benchmark"] = current["benchmark_name"]
        self.assertIn("CRSP", theses.read(current)["benchmark"])

    def test_mismatched_or_private_data_is_refused(self):
        for key, value in (
            ("fund_id", "0087F0"),
            ("scope", "team"),
            ("strategy", "passive"),
            ("isin", _FUNDS["483340"][1]),
            ("issuer_fund_id", _FUNDS["483330"][0]),
            ("listing_date", "2024-06-10"),
            ("snapshot_date", "2026-02-29"),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                theses.read({**fund("483320"), key: value})

    def test_latest_document_determines_eligibility(self):
        current = fund("483320")
        report = theses._REPORTS["483320"]
        for day, expected in (
            ("2024-06-11", "launch"),
            ("2024-06-12", "later"),
            ("2026-12-24", "unavailable"),
        ):
            with self.subTest(day=day), patch.dict(report, benchmark_date=day):
                result = theses.read(current)
                self.assertEqual(result["scope"], expected)
                if expected == "unavailable":
                    self.assertFalse(result["thesis"])
                    self.assertFalse(result["benchmark"])
                    self.assertFalse(result["url"])
