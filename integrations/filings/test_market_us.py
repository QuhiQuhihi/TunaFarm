"""Small local Parquet fixtures, no market data, network or credentials required."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

try:
    import duckdb
except ImportError:
    duckdb = None

if __package__:
    from . import market_us, market_us_docs
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
    import market_us
    import market_us_docs


CIK = "0000012345"
ACC = "0000123456-24-000001"
AMENDED = "0000123456-24-000002"


@unittest.skipUnless(duckdb, "Requires the filing importer's DuckDB environment")
class USMarketReader(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.finance = Path(temp.name) / "finance.parquet"
        self.panel = Path(temp.name) / "panel.parquet"
        self.db = duckdb.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("""
            CREATE TABLE finance(cik VARCHAR, accn VARCHAR, entityName VARCHAR,
                form VARCHAR, filed DATE, namespace VARCHAR, tag VARCHAR, unit VARCHAR,
                val DOUBLE, start DATE, "end" DATE);
            CREATE TABLE panel(rceptNo VARCHAR, corp VARCHAR, chapter VARCHAR, blockOrder BIGINT,
                sectionLeaf VARCHAR, contentRaw VARCHAR, period VARCHAR, leafType VARCHAR)
        """)
        self.db.executemany("""
            INSERT INTO finance VALUES (?, ?, 'Example', '10-Q', '2024-08-01', 'us-gaap', ?, ?, ?, ?, ?)
        """, [
            (CIK, ACC, "Assets", "USD", 1428, None, "2024-06-30"),
            (CIK, ACC, "Revenues", "USD", 110, "2024-04-01", "2024-06-30"),
            (CIK, ACC, "Revenues", "USD", 200, "2024-01-01", "2024-06-30"),
            (CIK, ACC, "Revenues", "USD", 99, "2023-04-01", "2023-06-30"),
            (CIK, ACC, "EarningsPerShareDiluted", "USD/shares", -1.18, "2024-04-01", "2024-06-30"),
        ])
        self.db.executemany("""
            INSERT INTO panel VALUES (?, 'ABC', '10-Q', ?, 'Results', ?, '2024Q2', ?)
        """, [
            (ACC, 3, "second", "text"),
            (ACC, 0, "first", "text"),
            (ACC, 1, "excluded", "table"),
            (AMENDED, 1, "later", "text"),
        ])

    def read(self, panel=True, end="2024-08-01"):
        self.db.table("finance").write_parquet(str(self.finance))
        if panel:
            self.db.table("panel").write_parquet(str(self.panel))
        return market_us.read("ABC", CIK, self.finance, self.panel if panel else None,
                              "2024-08-01", end)

    def test_period_units_and_explicit_amendment(self):
        self.db.execute("INSERT INTO finance SELECT * REPLACE (? AS accn, '10-Q/A' AS form, "
                        "'2024-08-02' AS filed) FROM finance", [AMENDED])
        self.db.execute("UPDATE panel SET chapter='10-Q/A' WHERE rceptNo=?", [AMENDED])
        original, = self.read()
        self.assertEqual(original["sections"], [dict(title="Results", text="first\nsecond")])
        self.assertIn("/12345/000012345624000001/", original["source_url"])
        self.assertEqual([(f["period_kind"], f["current_period"]) for f in original["facts"]
                          if f["metric"] == "revenue"],
                         [("quarter", False), ("six_month", True), ("quarter", True)])
        by_metric = {f["metric"]: f for f in original["facts"]}
        self.assertEqual(by_metric["assets"]["period_kind"], "instant")
        self.assertEqual(by_metric["eps_diluted"]["value"], "-1.18")
        self.assertEqual(by_metric["eps_diluted"]["unit"], "USD/shares")
        first, second = self.read(end="2024-08-02")
        self.assertEqual(first, original)
        self.assertEqual(second["accession"], AMENDED)
        self.assertEqual(second["sections"][0]["text"], "later")

    def test_finance_required_for_issuer_and_filing_date(self):
        with self.assertRaisesRegex(ValueError, "missing_finance"):
            market_us.read("ABC", CIK, None, self.panel, "2024-01-01", "2024-12-31")
        self.db.execute("UPDATE finance SET cik='0000012346' WHERE tag='Assets'")
        with self.assertRaisesRegex(ValueError, "issuer_id_mismatch"):
            self.read()

    def test_conflicting_submission_metadata(self):
        self.db.execute("UPDATE finance SET form='10-K' WHERE tag='Assets'")
        with self.assertRaisesRegex(ValueError, "conflicting_accession"):
            self.read()

    def test_unverified_text_does_not_drop_independent_facts(self):
        for change in ("corp='XYZ'", "chapter='10-K'", "blockOrder=0"):
            with self.subTest(change=change):
                self.db.execute("BEGIN")
                self.db.execute(f"UPDATE panel SET {change} WHERE blockOrder=3")
                report, = self.read()
                self.db.execute("ROLLBACK")
                self.assertFalse(report["sections"])
                self.assertEqual(report["text_status"], "panel_identity_or_order")
                self.assertEqual(len(report["facts"]), 5)

    def test_unavailable_panel_columns(self):
        self.db.execute("ALTER TABLE panel DROP COLUMN chapter")
        report, = self.read()
        self.assertEqual(report["text_status"], "panel_BinderException")
        self.assertEqual(report["sections"], [])
        self.assertEqual(len(report["facts"]), 5)

    def test_only_valid_money_and_eps_contexts(self):
        self.db.execute("UPDATE finance SET val=-100 WHERE tag='Assets'")
        self.db.execute("UPDATE finance SET unit='USD' WHERE tag='EarningsPerShareDiluted'")
        report, = self.read()
        self.assertEqual({f["metric"] for f in report["facts"]}, {"revenue"})
        self.assertFalse(any(f["current_period"] for f in report["facts"]))

    def test_event_is_not_current_reporting_period(self):
        self.db.execute("UPDATE finance SET form='8-K'")
        report, = self.read(panel=False)
        self.assertEqual(report["text_status"], "missing_panel")
        self.assertFalse(any(f["current_period"] for f in report["facts"]))

    def test_unsupported_context_excluded_and_text_retained(self):
        self.db.execute("UPDATE finance SET unit='shares'")
        report, = self.read()
        self.assertFalse(report["facts"])
        self.assertTrue(report["sections"])

    def test_later_balance_date_does_not_backfill(self):
        self.db.execute("""UPDATE finance SET "end"='2024-07-01' WHERE tag='Assets'""")
        report, = self.read()
        self.assertFalse(any(f["current_period"] for f in report["facts"]))

    def test_off_calendar_period_requires_text_and_second_context(self):
        self.db.execute("""UPDATE finance SET "end"='2024-07-01' WHERE "end"='2024-06-30'""")
        for narrative in ["Three months ended July 1, 2023", "July 1, 2024", "Fiscal year ended July 1, 2024"]:
            self.db.execute("UPDATE panel SET contentRaw=? WHERE blockOrder=3", [narrative])
            report, = self.read()
            self.assertFalse(any(f["current_period"] for f in report["facts"]))
        self.db.execute("UPDATE panel SET contentRaw='THE THREE MONTHS ENDED JULY 1, 2024' WHERE blockOrder=3")
        report, = self.read()
        current = [f for f in report["facts"] if f["current_period"]]
        self.assertEqual({f["metric"] for f in current}, {"assets", "revenue", "eps_diluted"})
        self.assertEqual({f["period_basis"] for f in current},
                         {"matching_balance_income_and_explicit_narrative_end"})
        self.db.execute("UPDATE panel SET period='2024Q1'")
        report, = self.read()
        self.assertFalse(any(f["current_period"] for f in report["facts"]))

    def test_annual_text_wraps_calendar_year(self):
        self.db.execute("""UPDATE finance SET form='10-K', "end"='2024-01-31',
                          start=CASE WHEN tag='Assets' THEN NULL ELSE DATE '2023-02-01' END""")
        self.db.execute("""UPDATE panel SET chapter='10-K', period='2023Q4',
                           contentRaw='For the fiscal year ended January 31, 2024'""")
        report, = self.read()
        self.assertTrue(all(f["current_period"] for f in report["facts"]))
        self.db.execute("""UPDATE panel SET contentRaw=
                           'Cash flows for each of the three years in the period ended January 31, 2024'""")
        audit, = self.read()
        self.assertTrue(all(f["current_period"] for f in audit["facts"]))
        self.db.execute("""UPDATE panel SET contentRaw='Index returns for the five years ended January 31, 2024'""")
        graph, = self.read()
        self.assertFalse(any(f["current_period"] for f in graph["facts"]))

    def _prepare_docs(self):
        url = f"https://www.sec.gov/Archives/edgar/data/{CIK}/{ACC.replace('-', '')}/abc-20240630.htm"
        self.db.execute("""
            CREATE TABLE docs(cik VARCHAR, ticker VARCHAR, company_name VARCHAR,
                              accession_no VARCHAR, form_type VARCHAR, filing_date VARCHAR,
                              period_end VARCHAR, filing_url VARCHAR, section_order BIGINT,
                              section_title VARCHAR, section_content VARCHAR)
        """)
        self.db.executemany("""
            INSERT INTO docs VALUES (?, 'ABC', 'Example', ?, '10-Q', '2024-08-01',
                                    '2024-06-30', ?, ?, 'Results', ?)
        """, [(CIK, ACC, url, 1, "Second section"), (CIK, ACC, url, 0, "First section\n| 123 | ABC |")])

    def _docs(self, use_finance=False):
        self.db.table("docs").write_parquet(str(self.panel))
        if use_finance:
            self.db.table("finance").write_parquet(str(self.finance))
        return market_us_docs.read("ABC", CIK, self.finance if use_finance else None, self.panel,
                                   "2024-08-01", "2024-08-03")

    def test_docs_select_registered_then_historical_candidate(self):
        files = {"edgar/docs/NEW.parquet": {"sha": "a"}, "edgar/docs/ABC.parquet": {"sha": "b"}}
        self.assertEqual(market_us_docs.select(CIK, "ABC", {CIK: [("NEW", "Issuer")]}, files),
                         ("NEW", "Issuer", {"sha": "a"}))
        self.assertEqual(market_us_docs.select(CIK, "ABC", {}, files), ("ABC", "", {"sha": "b"}))
        self.assertIsNone(market_us_docs.select(CIK, "NONE", {}, files))
        self.assertIsNone(market_us_docs.select("0000000000", "ABC", {}, files))

    def test_docs_text_only_and_matched_facts(self):
        self._prepare_docs()
        text, = self._docs()
        self.assertEqual(text["facts"], [])
        self.assertEqual([s["text"] for s in text["sections"]], ["First section", "Second section"])
        self.assertTrue(text["source_url"].endswith("abc-20240630.htm"))
        full, = self._docs(True)
        self.assertEqual(text["sections"], full["sections"])
        self.assertEqual(len(full["facts"]), 5)

    def test_docs_reject_whole_accession_on_one_conflicting_section(self):
        self._prepare_docs()
        for change in ["filing_date='2024-07-15'", "period_end='2025-06-30'", "section_order=0",
                       "form_type='10-K'", "cik='0000099999'", "ticker='XYZ'",
                       "filing_url=replace(filing_url,'www.sec.gov','example.com')",
                       "filing_url=replace(filing_url,'0000012345','0000099999')",
                       "filing_url=replace(filing_url,'24000001','24000002')"]:
            with self.subTest(change=change):
                self.db.execute("BEGIN")
                self.db.execute(f"UPDATE docs SET {change} WHERE section_order=1")
                with self.assertRaisesRegex(ValueError, "no_verified_docs_or_facts"):
                    self._docs()
                self.db.execute("ROLLBACK")

    def test_docs_only_matching_issuer_not_reused_ticker(self):
        self._prepare_docs()
        self.db.execute("""INSERT INTO docs SELECT * REPLACE('0000099999' AS cik, ? AS accession_no,
                        replace(replace(filing_url, '24000001', '24000002'), ?, '0000099999')
                        AS filing_url) FROM docs""", [AMENDED, CIK])
        only, = self._docs()
        self.assertEqual(only["accession"], ACC)

    def test_docs_unmatched_date_and_period_withhold_join(self):
        self._prepare_docs()
        self.db.execute("UPDATE docs SET filing_date='2024-08-02'")
        wrong_date, = self._docs(True)
        self.assertFalse(wrong_date["sections"])
        self.assertEqual(wrong_date["text_status"], "docs_metadata_conflict")
        self.db.execute("UPDATE docs SET filing_date='2024-08-01', period_end='2024-06-29'")
        wrong_period, = self._docs(True)
        self.assertFalse(wrong_period["sections"])
        self.assertFalse(any(f["current_period"] for f in wrong_period["facts"]))


if __name__ == "__main__":
    unittest.main()
