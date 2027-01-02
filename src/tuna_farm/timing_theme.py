"""Local gross replay of a saved SVD selection, never a registered paper return."""

import sqlite3
from contextlib import closing
from math import fsum, isfinite

from . import theme_markets, timing_data
from .history_source import exchange_date


def _identity(member):
    if type(member["listing_id"]) is not int:
        raise ValueError("종목의 상장 식별자를 확인하세요.")
    return tuple(member[k] for k in ("listing_id", "symbol", "isin", "mic"))


def _resolve(days, selected, members, home, snapshot):
    from . import timing_stocks

    symbols = [m["symbol"] for m in members]
    initial = timing_stocks.resolve(days[:selected + 1], symbols, home=home, snapshot=snapshot)
    current = (initial if selected == len(days) - 1
               else timing_stocks.resolve(days, symbols, home=home, snapshot=snapshot))
    for member, then, now in zip(members, initial, current, strict=True):
        if (not _identity(member) == _identity(then) == _identity(now)
                or any(member.get(k, then[k]) != then[k] for k in ("cusip", "period_id"))):
            raise ValueError("선정 종목의 식별자와 시세 자료가 다릅니다.")
    return current


def _prices(days, stocks, home, snapshot):
    from . import timing_stocks

    path, stamp = timing_stocks._source(days, home, snapshot)
    columns = []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        for stock in stocks:
            args = stock["listing_id"], max(days[0], stock["first"]), days[-1], stock["period_id"]
            column = {}
            for day, value, volume_usd in db.execute(timing_stocks._PRICES, args):
                if day in column:
                    raise ValueError("동일 종목의 거래일별 시세가 중복됩니다.")
                if all(isfinite(n) and n > 0 for n in (value, volume_usd)):
                    column[day] = value
            columns.append(column)
    if timing_data._stamp(path) != stamp:
        raise ValueError("조회 중 미국 시세 파일이 변경됐습니다.")
    return columns


def _allocation(basket):
    """Keep the saved order. A zero target requires no prices, even at the endpoint."""
    members = basket["members"]
    if "method" not in basket:
        return members, None, "동일비중 매수 후 보유"
    if basket["method"] == "stock_pc1":
        return members, [1 / len(members)] * len(members), "동일비중 (분기 리밸런싱)"
    if basket["method"] not in ("stock_pc1_weighted", "stock_pc1_quarterly"):
        raise ValueError
    labels = {"equal": "동일비중 (분기 리밸런싱)", "optimized": "최적 비중 (분기 리밸런싱)"}
    weights = basket["weights"]
    if (any(type(w) not in (float, int) or not 0 <= w <= 1 for w in weights)
            or abs(fsum(weights) - 1) > 1e-8):
        raise ValueError
    active = [(m, w) for m, w in zip(members, weights, strict=True) if w > 0]
    return [m for m, _ in active], [w for _, w in active], labels[basket["weighting"]]


def _levels(dates, columns, weights):
    if weights is None:
        # Preserve the original one-off equal allocation for older saved themes.
        return [100 * fsum(c[d] / c[dates[0]] for c in columns) / len(columns) for d in dates]
    import numpy as np
    from . import theme_rebalance

    # Start at the earliest uninterrupted common close. A selection window
    # inside this longer history is not an extra mid-quarter rebalance.
    prices = np.array([[c[d] for d in dates] for c in columns])
    daily = prices[:, 1:] / prices[:, :-1] - 1
    return (100 * theme_rebalance.series(dates, daily, weights).levels).tolist()


def replay(panel, basket, end, *, home=None):
    """Replay the saved weighting rule on the last consecutive common USD closes.

    Use only the selected source version and closes ending on the requested
    session. A gap restarts all positions together. No fill, partial basket,
    cost, currency conversion or historical selection. The stock-PC1 window
    defines the selection sample, not the history available for regime fitting.
    """
    result = dict(dates=[], levels=[], issues=[], stage="", rebalance="",
                  currency="USD", hedge_policy="환노출", basis="수정종가 · 비용 차감 전",
                  data_kind="retrospective", as_of="", start=None, end=None,
                  feasibility="비용·유동성 미검증", feasibility_history={})
    if isinstance(basket, dict) and theme_markets.market(basket.get("snapshot", "")) != "us":
        result.update(currency="KRW", hedge_policy="", basis="배당 제외 · 비용 차감 전", as_of=basket.get("as_of", ""))
        result["issues"].append("원화 SVD 바스켓은 미국 시장 기준 출시 타이밍 분석에서 제외합니다. 전략 연구에서 모의 성과를 확인하세요.")
        return result
    try:
        members, weights, label = _allocation(basket)
    except (ValueError, KeyError, TypeError, ArithmeticError):
        result["issues"].append("저장한 바스켓의 비중과 조정 방식 미확인")
        return result
    result.update(rebalance="quarterly" if weights is not None else "buy_hold",
                  stage=label if weights is not None else label + " · 사후 모의")
    try:
        selection = exchange_date(basket["as_of"])
        result["as_of"] = selection
        if exchange_date(end) < selection:
            result["issues"].append(f"바스켓 선정일({selection}) 이전입니다.")
            return result
        snapshot = basket["snapshot"]
        if not snapshot or snapshot != panel["snapshot"]:
            result["issues"].append("바스켓 선정 시세와 자료판이 다릅니다.")
            return result
        days = tuple(panel["dates"][:panel["dates"].index(end) + 1])
        stocks = _resolve(days, days.index(selection), members, home, snapshot)
        columns = _prices(days, stocks, home, snapshot)
        start = len(days)
        while start and all(days[start-1] in c for c in columns):
            start -= 1
        dates = days[start:]
        if len(dates) < 2:
            result["issues"].append("연속된 공통 종가가 부족합니다.")
            return result
        levels = _levels(dates, columns, weights)
        if not all(isfinite(x) and x > 0 for x in levels):
            raise ValueError
    except (ValueError, KeyError, TypeError, OSError, ArithmeticError, sqlite3.Error):
        result["issues"].append("선정 종목 식별자 또는 기준일 시세 미확인")
        return result
    result.update(dates=list(dates), levels=levels, start=dates[0], end=dates[-1])
    if len(dates) < 64:
        result["issues"].append(f"국면 추정 이력 부족 · 공통 종가 {len(dates):,}개")
    return result
