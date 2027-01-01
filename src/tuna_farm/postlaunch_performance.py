"""Separate ACE's published since-listing figures from investable Korean closing-price paths."""

import sqlite3
from calendar import monthrange
from contextlib import closing
from datetime import date
from itertools import pairwise
from math import isfinite, sqrt
from pathlib import Path
from statistics import stdev

from .ace_disclosure import _FUNDS, _date
from .analysis import number
from .history import _accepted_report, _review, _state, _watchlist
from .history_source import _fingerprint, exchange_date
from .incubation_demand import _CAPTURES, _raw
from .issuer_risk import _verify

_HORIZONS = (3, 6, 12)
_MISSING = (KeyError, TypeError, AttributeError, ArithmeticError, OSError, ValueError)


def _issuer(fund, captures, cutoff):
    # The issuer's chart starts with a nonzero change. Preserve the publisher's own
    # origin, distinct from a purchase at the listing-day market close.
    day = fund["snapshot_date"]
    missing = {"nav": None, "benchmark": None, "difference": None}
    if cutoff != day:
        return {**missing, "reason": "선택한 기준일에 해당하는 운용사 상장 이후 수익률 자료가 없습니다."}
    try:
        overview, nav = (_raw(captures, fund, k) for k in ("overview", "nav"))
        latest = fund["latest"]
        value = number(nav["listNextErnRt"], -100)
        if (overview["stockCd"] != fund["isin"] or overview["fundCd"] != fund["issuer_fund_id"]
                or _date(overview["stdDt"]) != day or latest["date"] != day
                or overview["stpr"] != latest["nav"] or overview["listNextErnRt"] != value
                or abs(value - number(latest["issuer_nav_pct"], -100)) > .005001):
            raise ValueError("운용사 자료 불일치")
    except _MISSING:
        return {**missing, "reason": "운용사 상장 이후 수익률의 원문과 기준일을 확인하세요."}
    try:
        benchmark = number(nav["listNextErnRtBM"], -100)
        if abs(benchmark - number(latest["issuer_index_pct"], -100)) > .005001:
            raise ValueError("운용사 지수 자료 불일치")
    except _MISSING:
        return {**missing, "nav": value, "reason": "운용사 상장 이후 지수 수익률 미확인 · 비교 보류"}
    return {"nav": value, "benchmark": benchmark, "difference": value - benchmark, "reason": ""}


def _anniversary(start, months):
    d = date.fromisoformat(start)
    year, month = divmod(d.year * 12 + d.month - 1 + months, 12)
    return date(year, month + 1, min(d.day, monthrange(year, month + 1)[1])).isoformat()


def _metrics(prices):
    changes = [b/a - 1 for a, b in pairwise(prices)]
    peak, loss = prices[0], 0.
    for value in prices:
        peak = max(peak, value)
        loss = max(loss, 1 - value/peak)
    return {"return": (prices[-1]/prices[0] - 1) * 100, "loss": loss * 100,
            "volatility": stdev(changes)*sqrt(252)*100 if len(changes) >= 30 else None}


def _period(db, item, days, cutoff, months, conflicts):
    start = days[0]
    target = _anniversary(start, months) if months else cutoff
    result = {"months": months, "start": start, "end": None, "sessions": 0, "status": "missing",
              "return": None, "loss": None, "volatility": None, "reason": ""}
    if cutoff < target:
        return {**result, "status": "short", "reason": "해당 기간 미경과"}
    chosen = [day for day in days if day <= target]
    result.update(end=chosen[-1], sessions=len(chosen)-1)
    if len(chosen) < 2:
        return {**result, "status": "short", "reason": "종가 관측 구간 부족"}
    review = _review(db, item, chosen, len(chosen)-1)
    rows = review["observations"]
    if [r["trade_date"] for r in rows] != chosen:
        return {**result, "reason": "상장 기간과 시세 거래일 불일치"}
    invalid = [r["trade_date"] for r in rows if not r["adjusted_close_usable"] or r["flags"] & (8 | 16)
               or not isfinite(r["adjusted_close"]) or r["adjusted_close"] <= 0 or r["trade_date"] in conflicts]
    if invalid:
        return {**result, "reason": f'수정종가·거래량·식별 확인 필요 {len(invalid)}일 · ' + ", ".join(invalid[:3])}
    if not review["split_covered"] or any("cash" in issue for issue in review["issues"]):
        return {**result, "reason": "분할·분배금 이력 확인 필요"}
    # All-mode adjusted prices already include cash distributions. No cash is added again.
    return {**result, **_metrics([r["adjusted_close"] for r in rows]), "status": "ok"}


def assess(history, fund, *, captures=_CAPTURES, cutoff=None):
    """Reproduce as-of-date KRW market outcomes from one verified retrospective release."""
    ticker = fund["fund_id"]
    if (fund["scope"] != "public" or fund["currency"] != "KRW" or ticker not in _FUNDS
            or fund["stale"] or fund["history_stale"] or "records_sha256" in fund
            or _FUNDS[ticker] != tuple(fund[k] for k in (
                "issuer_fund_id", "isin", "strategy", "benchmark_id", "benchmark_name"))):
        raise ValueError("ACE 공개 상품과 시세 자료 확인 필요")
    home = Path(history).resolve()
    start, day = exchange_date(fund["listing_date"]), exchange_date(fund["snapshot_date"])
    cutoff = day if cutoff is None else exchange_date(cutoff)
    if not start <= cutoff <= day:
        raise ValueError("상장일과 공시 기준일 사이를 선택하세요.")
    check, state = fund["market_check"], _state(home)
    if not state.get("current") or state.get("last_attempt") != state["current"]:
        raise ValueError("시세 등록 상태 확인 필요")
    release = _accepted_report(home, check["audit_id"])["release"]
    if release["snapshot_id"] != check["market_snapshot_id"] or cutoff > release["through"]["KR"]:
        raise ValueError("시세 원본 버전과 기준일 확인 필요")
    path = Path(release["source_file"]).resolve()
    before = _fingerprint(path)
    _verify(path, release["sha256"], before, release["snapshot_id"])
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        lid = check["listing_id"]
        item, _, issue = next(_watchlist(db, release["through"], cutoff, (lid,), (), None, "ETF"))
        match = db.execute("""
            SELECT 1 FROM etf_master WHERE listing_id=? AND identifier=? AND country='KR' AND currency='KRW'
                AND isin=? AND listing_date=? AND management_flag=?
        """, (lid, ticker + ".XKRX", fund["isin"], start, fund["strategy"])).fetchone()
        if (issue or not match or item["asset_type"] != "ETF" or item["identifier"] != ticker + ".XKRX"
                or item["country"] != "KR" or item["currency"] != "KRW" or item["range_start"] > start
                or item["identity"] not in ("matched", "KRX", "exchange_match", "confirmed_rename", "latest_metadata")):
            raise ValueError("상장 종목·시점 확인 필요")
        days = [r[0] for r in db.execute("""
            SELECT trade_date FROM trading_calendar WHERE country='KR' AND trade_date BETWEEN ? AND ?
            ORDER BY trade_date
        """, (start, cutoff))]
        if not days or days[0] != start or (cutoff == day and days[-1] != day):
            raise ValueError("상장일 또는 공시 기준일 거래일 확인 필요")
        conflicts = set(check["mismatches"]) | set(check["unconfirmed_closes"])
        latest = _period(db, item, days, cutoff, None, conflicts)
        horizons = {str(m): _period(db, item, days, cutoff, m, conflicts) for m in _HORIZONS}
    if _state(home) != state or _fingerprint(path) != before:
        raise ValueError("조회 중 시세 자료 변경")
    issuer = _issuer(fund, captures, cutoff)
    return {"basis": "상장일 종가부터 원화 수정종가 · 분배금·분할 반영",
            "note": "운용사 상장 이후 NAV와 지수 수익률은 공시 기준입니다. 단순 차이이며 공식 추적오차가 아닙니다. "
                    "시장가격 연환산 변동성은 일별 표본 표준편차에 √252를 곱하고 30구간 미만이면 보류합니다.",
            "start": start, "end": days[-1], "source": f'https://www.aceetf.co.kr/fund/{fund["issuer_fund_id"]}',
            "benchmark_name": fund["benchmark_name"], "issuer": issuer, "latest": latest, "horizons": horizons,
            "audit": check["audit_id"], "market": release["snapshot_id"], "digest": release["sha256"]}
