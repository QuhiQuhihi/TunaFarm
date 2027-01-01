"""Dated public ACE launch statements, separate from research tests and rebuttals.

Dates are publication days in Korea. The local digest identifies the reviewed
summary and references, not the publisher's file or a team forecast.
"""

import json
from pathlib import Path

from .ace_disclosure import _FUNDS
from .history_source import exchange_date
from .lab_log import digest

_REPORTS = json.loads(Path(__file__).with_suffix(".json").read_text(encoding="utf-8"))


def read(fund):
    """Match a public ACE snapshot to its own launch without reusing today's mandate."""
    ticker = fund.get("fund_id")
    if (
        fund.get("scope") != "public"
        or not isinstance(ticker, str)
        or ticker not in _REPORTS
    ):
        raise ValueError("expected a public ACE pilot fund")
    identity = (fund.get("issuer_fund_id"), fund.get("isin"), fund.get("strategy"))
    report = _REPORTS[ticker].copy()
    listed = exchange_date(fund.get("listing_date"))
    if identity != _FUNDS[ticker][:3] or listed != report["listing_date"]:
        raise ValueError("ACE launch identity mismatch")

    published = exchange_date(report["date"])
    if report["benchmark"]:
        report.setdefault("benchmark_date", published)
        report.setdefault("benchmark_url", report["url"])
        report.setdefault("benchmark_title", report["title"])
        published = max(published, exchange_date(report["benchmark_date"]))
    if published > exchange_date(fund.get("snapshot_date")):
        report = {
            "scope": "unavailable",
            "date": None,
            "url": None,
            "title": "",
            "publisher": "",
            "listing_date": listed,
            "name": None,
            "benchmark": None,
            "thesis": "",
            "test": "",
            "counter": "",
            "note": "기준일까지 공개된 자료가 없습니다.",
        }
    elif published < listed:
        report["scope"] = "before"
    else:
        report["scope"] = "launch" if published == listed else "later"

    report.update(fund_id=ticker, isin=fund["isin"], strategy=fund["strategy"])
    report["digest"] = digest(report)
    return report
