"""Offline filing introductions and SEC classifications with a local identity check."""

import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tuna_farm import stock_profiles as profiles, timing_data

try:
    from tuna_farm import timing_stocks
except ImportError:
    timing_stocks = None


class StockProfilesTests(unittest.TestCase):
    def test_intros_are_dated_and_have_an_independent_ticker_cik_match(self):
        codes = profiles._codes()
        self.assertEqual(len(codes), 9125)
        self.assertGreaterEqual(len(profiles._FILINGS), 26)
        for (symbol, isin), (url, intro) in profiles._FILINGS.items():
            with self.subTest(symbol=symbol):
                self.assertRegex(url, r"^https://www\.sec\.gov/Archives/edgar/data/\d+/\d{18}/[\w-]+\.htm$")
                self.assertIn((int(url.split("/")[-3]), symbol), codes)
                self.assertEqual(profiles.describe(symbol, isin, "2026-06-30"), "")
                self.assertEqual(profiles.describe(symbol, isin, "2026-07-01"), intro)
                self.assertRegex(intro, "[가-힣]")
                self.assertLessEqual(len(intro), 65)
                self.assertNotIn("\n", intro)

    def test_do_not_supply_a_filing_for_a_similar_or_incomplete_identity(self):
        args = ("NVDA", "US67066G1040")
        self.assertIn("GPU", profiles.describe(*args, "2026-07-01"))
        self.assertEqual(profiles.describe("NVDA", "US67066G1041", "2026-07-01"), "")
        self.assertEqual(profiles.describe("OTHER", args[1], "2026-07-01"), "")
        for day in ("2026-02-30", "20260804", "", None):
            self.assertEqual(profiles.describe(*args, day), "")


@unittest.skipIf(timing_stocks is None, "NumPy is required for SVD stock identity resolution")
class StockIndustryTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "local.sqlite"
        self.edit("""
            CREATE TABLE periods(listing_id,symbol,mic,country,asset_type,isin,cik);
            CREATE TABLE identifier_periods(listing_id,symbol,mic,currency,asset_type,isin,first_session,last_session);
            INSERT INTO periods VALUES(1,'AMD','XNAS','US','Stock','US0079031078','0000002488');
            INSERT INTO identifier_periods VALUES(
                1,'AMD','XNAS','USD','Stock','US0079031078','2026-01-01','2026-12-24');
        """)
        self.source = self.enterContext(patch.object(
            timing_stocks, "_source", side_effect=lambda *_: (self.path, timing_data._stamp(self.path))))
        self.addCleanup(profiles._industries.cache_clear)

    def edit(self, sql):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(sql)

    def test_snapshot_and_local_identity_both_need_to_be_available(self):
        initial = self.path.read_bytes()
        args = ("AMD", "US0079031078")
        self.assertEqual(profiles.describe(*args, "2026-09-29"), "")
        self.source.assert_not_called()
        self.assertIn("반도체", profiles.describe(*args, "2026-09-30"))
        self.assertIn("반도체", profiles.describe(*args, "2026-12-24"))
        self.assertEqual(profiles.describe(*args, "2026-12-25"), "")
        self.assertEqual(profiles.describe("AMD", "US0079031079", "2026-12-24"), "")
        self.assertEqual(self.path.read_bytes(), initial)
        self.edit("UPDATE periods SET cik='0001045810';")
        self.assertEqual(profiles.describe(*args, "2026-12-24"), "")
        self.edit("DROP TABLE periods;")
        self.assertEqual(profiles.describe(*args, "2026-12-24"), "")

    def test_reused_symbol_and_ambiguous_periods_are_omitted(self):
        args = ("AMD", "US0079031078", "2026-12-24")
        self.edit("UPDATE identifier_periods SET first_session='2026-10-01';")
        self.assertEqual(profiles.describe(*args), "")
        self.edit("UPDATE identifier_periods SET first_session='2026-09-30';")
        self.assertIn("반도체", profiles.describe(*args))
        self.edit("INSERT INTO identifier_periods SELECT * FROM identifier_periods;")
        self.assertEqual(profiles.describe(*args), "")
