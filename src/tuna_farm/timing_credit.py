"""Retrospective credit risk appetite from two USD corporate bond ETF returns.

HYG follows high-yield credit, VCSH follows 1–5 year investment-grade credit.
This comparison is not duration neutral. It cannot measure a bond yield spread,
an option-adjusted spread (OAS), or executable liquidity.

https://www.ishares.com/us/products/239565/ishares-iboxx-high-yield-corporate-bond-etf-hyg
https://advisors.vanguard.com/investments/products/vcsh/vanguard-short-term-corporate-bond-etf.html
https://fred.stlouisfed.org/series/BAMLH0A0HYM2
"""

import math
import sqlite3
from bisect import bisect_right
from contextlib import closing

from . import timing_data
from .history_source import exchange_date

_WINDOW = 21
_HIGH_YIELD = ("HYG", "ARCX", "US4642885135")
_INVESTMENT_GRADE = ("VCSH", "XNAS", "US92206C4096")
_FAQ = ("미국 하이일드 회사채(HYG)의 1개월 로그수익률에서 단기 투자등급 회사채(VCSH)의 "
        "로그수익률을 뺍니다. 양수면 하이일드가 앞섰다는 뜻입니다. "
        "금리 민감도와 이자수익 차이도 반영되므로 실제 유동성이나 국채 대비 옵션조정스프레드(OAS)를 "
        "직접 측정할 수 없습니다.")


def _leg(db, days, symbol, mic, isin):
    """Keep rejected dates on the US calendar. A duplicate invalidates that close."""
    rows = db.execute("""
        SELECT p.trade_date, p.listing_id, p.period_id, p.open, p.high, p.low, p.close, p.adjusted_close,
               p.adjustment_factor, p.volume, p.lookup_ok, p.action_bounded, i.listing_id AS period_listing,
               i.symbol, i.mic, i.currency, i.asset_type, i.isin, i.cusip, i.first_session, i.last_session
          FROM periods l JOIN prices p ON p.listing_id=l.listing_id
          LEFT JOIN identifier_periods i ON p.period_id=i.period_id
         WHERE l.symbol=? AND l.mic=? AND l.isin=? AND l.cusip=?
           AND l.country='US' AND l.currency='USD' AND l.asset_type='ETF'
           AND p.trade_date BETWEEN ? AND ?
    """, (symbol, mic, isin, isin[2:11], days[0], days[-1]))
    quotes = {}
    for row in rows:
        day = row["trade_date"]
        listing = dict(listing_id=row["listing_id"], symbol=symbol, mic=mic, currency="USD",
                       asset_type="ETF", isin=isin, cusip=isin[2:11])
        if (day in quotes or not timing_data._positive(row["volume"]) or not timing_data._valid_price(row)
                or not timing_data._identifier_valid(row, listing)):
            quotes[day] = None
        else:
            quotes[day] = (row["listing_id"], row["period_id"], math.log(row["adjusted_close"]))
    return quotes


def _spread(days, high, grade):
    # Only use windows with 22 consecutive matched closes under stable identities.
    values = [None] * len(days)
    run, previous = 0, None
    for i, day in enumerate(days):
        h, g = high.get(day), grade.get(day)
        if not h or not g:
            run, previous = 0, None
            continue
        pair = h[:2], g[:2]
        run = run + 1 if pair == previous else 1
        previous = pair
        if run > _WINDOW:
            start = days[i - _WINDOW]
            values[i] = (h[2] - high[start][2]) - (g[2] - grade[start][2])
    return values


def series(panel, as_of, *, home=None):
    """Daily trailing one-month log-return differences, in decimals, through as_of.

    An unavailable last signal never carries forward a previous observation.
    The caller supplies timing_data.load_panel() so the credit pair uses the
    same delivery snapshot and trading calendar as the equity observations.
    """
    result = dict(source="미국 ETF 수정종가 · HYG / VCSH",
                  label="하이일드 − 단기 투자등급 회사채 · 1개월 로그수익률 차이",
                  dates=[], values=[], reason="", faq=_FAQ)
    try:
        days = list(panel["dates"][:bisect_right(panel["dates"], exchange_date(as_of))])
        result.update(dates=days, values=[None] * len(days))
        if len(days) <= _WINDOW:
            result["reason"] = "미국 회사채 ETF의 1개월 시세 부족"
            return result
        if not panel["snapshot"] or panel["currency"] != "USD":
            raise ValueError
        from . import timing_stocks
        path, stamp = timing_stocks._source(days, home, panel["snapshot"])
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            high = _leg(db, days, *_HIGH_YIELD)
            grade = _leg(db, days, *_INVESTMENT_GRADE)
        if timing_data._stamp(path) != stamp:
            raise ValueError
        result["values"] = _spread(days, high, grade)
        if result["values"][-1] is None:
            result["reason"] = "하이일드(HYG)·단기 회사채(VCSH)의 1개월 연속 공통 종가 미확인"
    except (ValueError, KeyError, OSError, TypeError, sqlite3.Error, ArithmeticError, ImportError):
        result["reason"] = "미국 회사채 ETF 시세 자료판과 기준일 미확인"
    return result
