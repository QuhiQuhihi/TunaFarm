"""Offline filing-level review checks. Run with python integrations/filings/test_insights.py."""

from copy import deepcopy
import unittest

import insights


_SENTENCE = "Revenue increased during the quarter due to higher demand in the U.S. market."


def _filing(year, amount, **fields):
    fact = dict(metric="revenue", concept="Revenues", taxonomy="us-gaap", value=amount,
                unit="USD", period_start=f"{year}-01-01", period_end=f"{year}-03-31",
                period_kind="quarter", current_period=True)
    fact.update(fields)
    return dict(accession=f"receipt-{year}", issuer_id="0000010001", form="10-Q",
                filed=f"{year}-05-01", facts=[fact],
                sections=[dict(title="Business", text="Refer to the summary of revenue in Note 5."),
                          dict(title="Management's discussion", text=_SENTENCE)])


class TestInsights(unittest.TestCase):
    def test_exact_excerpt_and_prior_facts_only(self):
        prior = _filing(2023, "10.50")
        prior["sections"] = []
        now = _filing(2024, "12.60")
        docs = [now, prior]
        self.assertIsNone(insights.analyze(docs))
        self.assertNotIn("insight", prior)
        self.assertIs(docs[0], now)
        result = now["insight"]
        self.assertEqual(set(result), {"summary", "anomaly", "source", "review", "method"})
        self.assertEqual(result["summary"], _SENTENCE)
        self.assertIn("원문 2", result["source"])
        self.assertIn("2023-05-01 receipt-2023", result["source"])
        self.assertIn("receipt-2024", result["source"])
        self.assertIn("Revenues", result["source"])
        self.assertIn("검토 대기", result["review"])
        self.assertIn("TF-IDF", result["method"])
        self.assertIn("+20.0%", result["anomaly"])
        self.assertIn("2023-01-01~2023-03-31 10.50", result["anomaly"])
        self.assertIn("2024-01-01~2024-03-31 12.60 USD", result["anomaly"])

    def test_korean_boundaries_and_sign_change(self):
        quote = "반도체 출하량 증가와 판매 단가 상승에 힘입어 올해 영업이익은 크게 증가했습니다."
        docs = []
        for year, amount in [(2023, -90), (2024, 80)]:
            doc = _filing(year, amount, metric="operating_income", concept="dart_OperatingIncomeLoss",
                          taxonomy=None, unit="KRW", fs_div="CFS")
            doc.update(form="분기보고서", sections=[
                dict(title="경영진단", text="공시서식 작성기준에 따라 분기보고서에 기재하지 않습니다."),
                dict(title="영업실적", text="사업의 내용입니다." + quote + "별도 사항은 없습니다.")])
            docs.append(doc)
        insights.analyze(docs)
        result = docs[1]["insight"]
        self.assertEqual(result["summary"], quote)
        self.assertIn("영업이익 부호 전환", result["anomaly"])
        self.assertIn("80 KRW", result["anomaly"])
        self.assertNotIn("%", result["anomaly"])

    def test_unavailable_and_conflicting_contexts(self):
        for patch in [dict(current_period=False), dict(unit="EUR"), dict(concept="SalesRevenueNet"),
                      dict(taxonomy="ifrs-full"), dict(fs_div="OFS"), dict(period_start="2023-01-07"),
                      dict(period_end="2023-03-26"), dict(period_kind="six_month"), dict(value="NaN")]:
            with self.subTest(patch=patch):
                prior, now = _filing(2023, 100), _filing(2024, 130)
                prior["facts"][0].update(patch)
                insights.analyze([prior, now])
                self.assertIn("비교 보류", now["insight"]["anomaly"])
        prior, now = _filing(2023, 100), _filing(2024, 130)
        prior["facts"].append(dict(prior["facts"][0], value=105))
        insights.analyze([prior, now])
        self.assertIn("비교 보류", now["insight"]["anomaly"])

    def test_no_future_same_day_unknown_or_foreign_issuer_evidence(self):
        for patch in [dict(filed="2024-05-02"), dict(filed="2024-05-01"), dict(filed=""),
                      dict(filed="2023-03-30"), dict(issuer_id="0000010002"), dict(form="8-K")]:
            with self.subTest(patch=patch):
                prior, now = _filing(2023, 100), _filing(2024, 130)
                prior.update(patch)
                insights.analyze([prior, now])
                self.assertIn("비교 보류", now["insight"]["anomaly"])

    def test_amendment_only_when_already_available(self):
        prior, now = _filing(2023, 150), _filing(2024, 120)
        update = dict(_filing(2023, 100), filed="2024-05-05", form="10-Q/A", accession="revised")
        insights.analyze([now, prior])
        before = deepcopy(now["insight"])
        insights.analyze([update, prior, now])
        self.assertEqual(before, now["insight"])
        self.assertIn("-20.0%", before["anomaly"])
        update["filed"] = "2024-04-30"
        insights.analyze([now, prior, update])
        self.assertIn("revised", now["insight"]["source"])
        self.assertIn("+20.0%", now["insight"]["anomaly"])

    def test_conflicting_same_day_amendment_withholds_stale_baseline(self):
        prior, now = _filing(2023, 150), _filing(2024, 120)
        correction = dict(_filing(2023, 100), accession="revision-1", form="10-Q/A", filed="2024-04-01")
        other = dict(_filing(2023, 115), accession="revision-2", form="10-Q/A", filed="2024-04-01")
        insights.analyze([prior, correction, now, other])
        self.assertIn("비교 보류", now["insight"]["anomaly"])

    def test_same_length_retail_calendar_and_zero_denominator(self):
        prior = _filing(2024, 0, period_start="2023-12-31", period_end="2024-03-30")
        now = _filing(2025, 1500, period_start="2024-12-29", period_end="2025-03-29")
        insights.analyze([prior, now])
        self.assertIn("매출 증가", now["insight"]["anomaly"])
        self.assertNotIn("%", now["insight"]["anomaly"])
        now["facts"][0]["period_start"] = "2024-12-22"
        insights.analyze([prior, now])
        self.assertIn("비교 보류", now["insight"]["anomaly"])

    def test_unusable_text_and_missing_facts_do_not_invent_summary(self):
        doc = _filing(2024, 100)
        doc.update(sections=[dict(title="Business", text="Refer to Note 5. | 123 | 24 |")], facts=[])
        insights.analyze([doc])
        self.assertIn("발췌 보류", doc["insight"]["summary"])
        self.assertIn("비교 보류", doc["insight"]["anomaly"])


if __name__ == "__main__":
    unittest.main()
