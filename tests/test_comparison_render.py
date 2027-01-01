"""FINOS comparison screens retain the scope of each result when details are folded."""

import unittest
from unittest.mock import patch

from tuna_farm import (
    issuer_render,
    issuer_research,
    peer_render,
    peer_study,
    research_compare,
)
from tuna_farm.ace_disclosure import _FUNDS


def _fund(ticker="469150"):
    _, isin, strategy, _, benchmark = _FUNDS[ticker]
    return {
        "fund_id": ticker, "isin": isin, "strategy": strategy, "scope": "public", "fund_name": "ACE " + ticker,
        "benchmark_name": benchmark, "snapshot_date": "2026-12-23", "history_stale": False, "stale": False,
        "basket": [], "basket_weight_total": 0, "sources": [],
        "market_check": {"listing_id": 1, "market_snapshot_id": "snapshot", "audit_id": "audit"},
    }


class ComparisonRenderTests(unittest.TestCase):
    def test_domestic_trials_and_dollar_reference_are_separate(self):
        for ticker in ("469150", "483320"):
            with self.subTest(ticker=ticker):
                dates = [f"2026-12-{d:02d}" for d in range(3, 24)]
                quotes = {key: {"listing_id": index, "dates": dates, "prices": [100] * 20 + [100 + index],
                                "issue": "", "count": 21}
                          for index, key in enumerate(peer_study.identifiers(ticker), 1)}
                with patch.object(peer_study.peer_prices, "read", return_value=quotes):
                    result = peer_study.study(None, _fund(ticker), 20, 2)
                html = peer_render.render_study(result)
                summary, further = html.split("<details", 1)
                domestic, reference = summary.split("</table>", 1)
                self.assertIn("원화(KRW)", domestic)
                self.assertNotIn("USD", domestic)
                self.assertNotIn("+3.00%", domestic)
                self.assertIn("달러(USD)", reference)
                self.assertIn("+3.00%", reference)
                self.assertIn("2%p", reference)
                self.assertIn(result["ref"], summary)
                self.assertIn(result["rule"], further)
                self.assertIn(result["idea"], further)
                self.assertIn("2026-12-13", further)
                self.assertNotIn("None%", html)
                self.assertIn("3개 미만", further)

    def test_missing_quotes_keep_the_hold_reason_and_never_supply_returns(self):
        with patch.object(peer_study.peer_prices, "read", side_effect=OSError):
            result = peer_study.study(None, _fund(), 60, 1)
        html = peer_render.render_study(result).split("<details", 1)[0]
        self.assertIn("판정 보류", html)
        self.assertIn("수정종가 0/61개", html)
        self.assertNotIn("<polyline", html)
        self.assertNotIn("0.00%", html)
        self.assertNotIn("— ~", html)

    def test_invalid_baskets_explain_the_affected_check_before_showing_weights(self):
        row = research_compare.project(_fund())
        for change, reason in (({}, "3개 미만"), ({"기준일": "2025-12-02"}, "기준일이 달라"),
                               ({"갱신 실패": True}, "갱신에 실패")):
            with self.subTest(reason=reason):
                html = research_compare.render([row, {**row, **change}], "light")
                self.assertLess(html.index(reason), html.index("<article"))
                self.assertNotIn("%p", html)

    def test_issuer_view_keeps_signed_risk_partial_coverage_and_searchable_codes(self):
        fund = _fund()
        items = [{"security_id": f"Q{i}", "name": f"사례 {i}"} for i in range(7)]
        fund["basket"] = items
        fund["market_check"]["market_snapshot_id"] = "<restricted>"
        group = {"weight": .9, "count": 6, "start": "2026-09-28", "end": "2026-12-23",
                 "n": 60, "volatility": 10, "residual": 0}
        rows = {}
        for i, value in enumerate([5, 4, 2, 1, 1, -3, None]):
            rows[f"Q{i}"] = {"identifier": f"Q{i}.XKRX", "asset_type": "Stock", "currency": "KRW",
                             "close": 100, "weight": .15 if value is not None else .1,
                             "krw_contribution": value, "krw_share": 10 * value if value is not None else None,
                             "volatility": 12, "issue": "" if value is not None else "상장 구간 시세 부족"}
        risk = {"groups": {}, "combined": group, "total_weight": 1, "rows": rows}
        with patch.object(issuer_research.issuer_risk, "read", return_value=risk), \
             patch.object(issuer_research, "_file", return_value={}):
            study = issuer_research.study(None, None, fund, 60, "Q5")
            missing = issuer_research.study(None, None, fund, 60, "Q")
        html = issuer_render.render(study, "light")
        summary, details = html.split("<details", 1)
        for field in ("-3.00%p", "분석 비중 90.00%", "제외 비중 10.00%", "전체 위험 판단 보류", study["ref"]):
            self.assertIn(field, summary)
        self.assertNotIn("Q6", summary)
        self.assertIn("Q6", details)
        self.assertIn("-30.00%", details)
        self.assertIn("상장 구간 시세 부족", details)
        self.assertNotIn("<restricted>", html)
        unresolved = issuer_render.render(missing, "dark").split("<details", 1)[0]
        self.assertIn("Q6", unresolved)
        self.assertIn("특정할 수 없습니다", unresolved)
        self.assertNotIn("P8-", unresolved)
