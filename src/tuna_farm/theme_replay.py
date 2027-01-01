"""Observe equally weighted adjusted price changes over an explicit session list."""

import re
from datetime import date
from itertools import pairwise
from math import fsum, isfinite


def _session(day):
    try:
        return isinstance(day, str) and date.fromisoformat(day).isoformat() == day
    except ValueError:
        return False


def _symbols(names):
    if not isinstance(names, (list, tuple)) or not names or not all(isinstance(s, str) for s in names):
        return False
    keys = [s.upper() for s in names]
    if len(set(keys)) != len(keys):
        return False
    kr = r"A?[0-9]{4}[A-Z0-9][0-9](?:\.(?:XKRX|KRX|KS|KQ))?"
    if any(re.fullmatch(kr, key) for key in keys):
        return len(keys) == 1
    return all(re.fullmatch(r"[A-Z][A-Z0-9]*(?:[.-][A-Z0-9]+)*", key) for key in keys)


def _positive(value):
    try:
        return type(value) in (int, float) and isfinite(value) and value > 0
    except OverflowError:
        return False


def _calculate(dates, prices, symbols):
    first = prices[dates[0]]
    wealth = []
    peak = 1.
    drawdown = 0.
    for day in dates:
        relatives = [prices[day][s] / first[s] for s in symbols]
        if not all(map(_positive, relatives)):
            raise ArithmeticError
        level = fsum(relatives) / len(symbols)
        wealth.append(level)
        peak = max(peak, level)
        drawdown = min(drawdown, level / peak - 1)

    total = fsum(relatives)
    members = []
    for symbol, relative in zip(symbols, relatives, strict=True):
        change = (relative - 1) * 100
        weight = relative / total * 100
        if not isfinite(change) or not _positive(weight):
            raise ArithmeticError
        members.append({"symbol": symbol, "return_pct": change, "contribution_pp": change / len(symbols),
                        "end_weight_pct": weight})
    change = (wealth[-1] - 1) * 100
    return {"return_pct": change, "max_drawdown_pct": drawdown * 100, "wealth": wealth, "members": members,
            "residual_pp": change - fsum(m["contribution_pp"] for m in members),
            "top3_pct": fsum(sorted(relatives, reverse=True)[:3]) / total * 100}


def observe(dates, prices, symbols):
    """Average the members' adjusted closes relative to their own first close.

    The caller verifies the exact session calendar, common currency, adjusted price
    basis, eligible instruments and documented comparison set. Dates are ordered ISO
    strings and prices are keyed by date then symbol. Only those dates are read.
    A missing member on any session withholds the entire observation.

    Each member has the same initial share of the average. No interim resets occur.
    Drawdown is signed and the ending top three cover all names if fewer than three.
    """
    result = {"status": "withheld", "start": None, "end": None, "periods": 0, "dates": [], "diagnostics": []}
    if (not isinstance(dates, (list, tuple)) or len(dates) < 2 or not all(map(_session, dates))
            or any(a >= b for a, b in pairwise(dates))):
        result["diagnostics"].append("중복 없이 시간순으로 정렬한 거래일이 두 개 이상 필요합니다.")
        return result
    result.update(start=dates[0], end=dates[-1], periods=len(dates) - 1, dates=list(dates))
    if not _symbols(symbols):
        result["diagnostics"].append("중복 없는 미국 종목 목록 또는 국내 상장 종목 하나를 지정하세요.")
        return result
    for day in dates:
        row = prices.get(day) if isinstance(prices, dict) else None
        if not isinstance(row, dict):
            result["diagnostics"].append(f"{day} 수정종가 자료 누락")
            continue
        invalid = [s for s in symbols if not _positive(row.get(s))]
        if invalid:
            result["diagnostics"].append(f"{day} {', '.join(invalid)} 수정종가 누락 또는 유효하지 않은 값")
    if result["diagnostics"]:
        return result
    try:
        values = _calculate(dates, prices, symbols)
    except ArithmeticError:
        result["diagnostics"].append("수정종가 비율의 계산 범위를 확인하세요.")
        return result
    return {**result, "status": "ok", **values}
