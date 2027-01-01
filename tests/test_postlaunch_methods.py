"""The pilot distinguishes rules, scheduled changes and manager announcements."""

import unittest

from tuna_farm.ace_disclosure import _FUNDS
from tuna_farm.postlaunch_methods import review


def fund(ticker="446770", **overrides):
    keys = ("issuer_fund_id", "isin", "strategy", "benchmark_id", "benchmark_name")
    return {
        **dict(zip(keys, _FUNDS[ticker], strict=True)),
        "scope": "public",
        "fund_id": ticker,
        "listing_date": "2022-11-15",
        "snapshot_date": "2026-12-23",
        **overrides,
    }


class MethodReviewTest(unittest.TestCase):
    def test_all_ten_products_distinguish_mandates_and_limits(self):
        tickers = (
            "469150",
            "446770",
            "0279G0",
            "0252V0",
            "483340",
            "483320",
            "483330",
            "0127P0",
            "494330",
            "0221Z0",
        )
        changes, notices = [], []
        for i, ticker in enumerate(tickers):
            with self.subTest(ticker=ticker):
                source = fund(ticker)
                result = review(source)
                self.assertEqual(result["role"], "기초지수" if i < 4 else "비교지수")
                self.assertTrue(result["source"].endswith(source["issuer_fund_id"]))
                self.assertEqual(result["as_of"], "2026-12-23")
                self.assertIn("누락", result["coverage"])
                self.assertTrue(result["rule"])
                self.assertTrue(result["question"].endswith("?"))
                if i >= 4:
                    self.assertIn("운용사의 목표", result["coverage"])
                for event in result["events"]:
                    self.assertLessEqual(event["announced"], event["effective"])
                    self.assertLessEqual(event["effective"], result["as_of"])
                    self.assertTrue(event["source"].startswith("https://"))
                    notices.append(event["source"])
                    if event["method_change"]:
                        changes.append(
                            (
                                ticker,
                                event["announced"],
                                event["rule_date"],
                                event["effective"],
                            )
                        )
        self.assertEqual(len(set(notices)), 8)
        self.assertEqual(
            changes, [("446770", "2024-07-01", "2024-07-09", "2024-08-08")]
        )

    def test_as_of_dates_do_not_backfill_followup_notices(self):
        before = review(fund(snapshot_date="2024-06-30"))
        self.assertEqual(before["events"], [])
        self.assertNotIn("한국 상장사", before["rule"] + before["question"])
        pending = review(fund(snapshot_date="2024-07-09"))["events"]
        self.assertEqual(len(pending), 1)
        self.assertIsNone(pending[0]["effective"])
        self.assertIsNone(pending[0]["supplement"])
        self.assertNotIn("8월", pending[0]["implication"])
        known = review(fund(snapshot_date="2024-07-30"))["events"][0]
        self.assertEqual(known["effective"], "2024-08-08")
        self.assertTrue(known["supplement"].endswith("/2321"))
        self.assertEqual(
            review(fund(snapshot_date="2027-01-01"))["as_of"], "2026-12-23"
        )
        after_listing = review(fund(listing_date="2026-01-01"))
        self.assertEqual(
            [e["announced"] for e in after_listing["events"]], ["2026-10-22"]
        )

    def test_ambiguous_provider_and_discretionary_action_are_separate(self):
        ambiguous = review(fund("0127P0"))["events"][0]
        self.assertIn("Value", ambiguous["after"])
        self.assertIn("연속성", ambiguous["implication"])
        self.assertIn("설정 바스켓", review(fund("483340"))["events"][0]["after"])
        self.assertEqual(review(fund("0221Z0"))["events"], [])

    def test_do_not_transfer_evidence_to_another_series_or_mutate_archive(self):
        for key in (
            "benchmark_id",
            "benchmark_name",
            "isin",
            "scope",
            "issuer_fund_id",
            "strategy",
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                review(fund(**{key: "incorrect"}))
        review(fund())["events"][0]["category"] = "modified"
        self.assertEqual(review(fund())["events"][0]["category"], "종목 선정 기준 변경")
