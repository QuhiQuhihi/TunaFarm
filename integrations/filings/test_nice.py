"""Offline checks for the issuer release and its two reported quarter columns."""

import unittest

if __package__:
    from . import nice
else:
    import nice


DATE = "2026-11-04"
END = "2026-09-30"
HEAD = "NiCE (NASDAQ: NICE) reports third quarter results on November 4, 2026"
STATEMENT = """NICE LTD. AND SUBSIDIARIES
CONSOLIDATED STATEMENTS OF INCOME
U.S. dollars in thousands (except per share amounts)
Quarter ended Year to date
September 30, September 30,
2026 2025 2026 2025
Unaudited Unaudited Unaudited Unaudited
Total revenue 1,000 920 3,200 2,300
Gross profit 710 604 1,300 1,000
Operating income 124 171 350 471
Net income $ 102 $ 134 $ 212 $ 460
Earnings per share:
Basic $ 1.63 $ 2.33 $ 3.82 $ 7.38
Diluted $ 1.60 $ 2.29 $ 3.77 $ 7.26
Weighted average shares outstanding:
Basic 58,209 62,036 58,976 62,512
Diluted 59,306 63,161 59,762 63,574"""
REFS = {
    "current": dict(revenue=1000000, gross_profit=710000, operating_income=124000,
                    net_income=102000, eps_basic=1.63, eps_diluted=1.60),
    "prior_year": dict(revenue=920000, gross_profit=604000, operating_income=171000,
                       net_income=134000, eps_basic=2.33, eps_diluted=2.29),
}


class NiceTest(unittest.TestCase):
    def test_matching_quarter_does_not_use_year_to_date_or_share_counts(self):
        sections = nice.verified_sections([HEAD, STATEMENT], END, DATE, REFS)
        self.assertEqual([s["section_id"] for s in sections], ["1", "2"])
        self.assertEqual(sections[0]["text"], HEAD)

    def test_mismatched_metadata_or_single_cent(self):
        for old, new in [("1.63", "1.64"), ("2.29", "2.28"), ("920", "919"),
                         ("thousands", "millions"), ("2026 2025", "2025 2026"),
                         ("September 30", "September 29"), ("NICE LTD.", "OTHER LTD.")]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                nice.verified_sections([HEAD, STATEMENT.replace(old, new)], END, DATE, REFS)

    def test_missing_evidence_is_withheld(self):
        for pages in [[HEAD], [HEAD, STATEMENT, STATEMENT], ["November 4, 2026", STATEMENT],
                      [HEAD.replace("November 4", "November 5"), STATEMENT]]:
            with self.assertRaises(ValueError):
                nice.verified_sections(pages, END, DATE, REFS)
        with self.assertRaises(ValueError):
            nice.verified_sections([HEAD, STATEMENT], END, DATE, {"current": REFS["current"]})

    def test_earliest_release_excludes_cover_and_checks_current_only(self):
        statement = STATEMENT.replace("September 30", "December 31").replace("2026 2025", "2021 2020")
        pages = ["6-K", "notice", "index", HEAD.replace("November 4, 2026", "February 17, 2022"), statement]
        sections = nice.verified_sections(pages, "2021-12-31", "2022-02-17", {"current": REFS["current"]})
        self.assertEqual([s["section_id"] for s in sections], ["4", "5"])


if __name__ == "__main__":
    unittest.main()
