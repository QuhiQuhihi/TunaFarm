"""Point-in-time US listings and changes in returns net of a fixed market PC.

The factor loadings and standardization are fitted by the caller on the preceding
126 sessions. The stock regression uses only that same baseline. Results are
retrospective diagnostics, never holdings, index contributions or forecast returns.
"""

import math
import os
import re
import sqlite3
from collections import Counter
from contextlib import closing
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import timing_data
from .display_names import display_name
from .periods import SVD_WINDOWS as _WIDTHS

_BASE = 126
_HISTORY = _BASE + max(_WIDTHS) + 1
_MIN_BASE = math.ceil(.8 * _BASE)


def _universe(db, day):
    # No current-status, outstanding shares or ex-post liquidity rank filters.
    rows = db.execute("""
        SELECT i.listing_id, i.period_id, i.symbol, i.mic, i.isin, i.cusip, i.first_session,
               CASE WHEN l.symbol=i.symbol THEN l.name ELSE i.symbol END AS name
          FROM identifier_periods i JOIN periods l ON l.listing_id=i.listing_id
         WHERE i.first_session<=? AND i.last_session>=?
           AND l.country='US' AND i.currency='USD' AND i.asset_type='Stock'
           AND i.asset_type=l.asset_type AND i.currency=l.currency AND i.mic=l.mic
         ORDER BY i.listing_id
    """, (day, day)).fetchall()
    duplicate = [Counter(r[k] for r in rows) for k in (0, 2, 4)]
    stocks = []
    for listing, period, ticker, mic, isin, cusip, first, name in rows:
        if (not isinstance(listing, int) or not isinstance(period, int) or not first
                or not ticker or not name or not re.fullmatch("[0-9A-Z]{4}", mic or "")
                or not re.fullmatch("[A-Z]{2}[A-Z0-9]{9}[0-9]", isin or "")
                or not re.fullmatch("[A-Z0-9]{9}", cusip or "")
                or (isin[:2] in ("US", "CA") and isin[2:11] != cusip)
                or any(count[value] != 1 for count, value in zip(duplicate, (listing, ticker, isin)))):
            continue
        stocks.append(dict(listing_id=listing, period_id=period, symbol=ticker, mic=mic,
                           isin=isin, cusip=cusip, first=first, original=name,
                           name=display_name(name, f"{ticker}.{mic}")))
    return len(rows), stocks


_PRICES = """
    SELECT trade_date, adjusted_close, close * volume
      FROM prices
     WHERE listing_id=? AND trade_date BETWEEN ? AND ? AND period_id=?
       AND lookup_ok=1 AND action_bounded=1 AND volume>0 AND adjusted_close>0
       AND low>0 AND close BETWEEN low AND high AND open BETWEEN low AND high
       AND adjustment_factor>0
       AND ABS(close/adjusted_close-adjustment_factor)<=1e-6*MAX(1,close/adjusted_close,adjustment_factor)
     ORDER BY trade_date
"""


def _source(days, home, snapshot):
    root = Path(home if home is not None else os.environ.get("TUNA_FARM_DELIVERY") or timing_data.DEFAULT_HOME)
    files = list(root.glob("US_stocks_ETFs_CUSIP_ISIN_MIC_CA_*.sqlite"))
    if len(files) != 1 or files[0].is_symlink() or not files[0].is_file():
        raise ValueError
    path = files[0].resolve(strict=True)
    stamp = timing_data._stamp(path)
    panel = timing_data._read(path, stamp)
    if snapshot is not None and panel["snapshot"] != snapshot:
        raise ValueError
    end = panel["dates"].index(days[-1]) + 1
    if tuple(panel["dates"][end-len(days):end]) != tuple(days):
        raise ValueError
    return path, stamp


def resolve(dates, symbols, *, home=None, snapshot=None):
    """Resolve one complete basket at a single close, never substituting missing names."""
    if (not isinstance(dates, (list, tuple)) or not dates or not isinstance(symbols, (list, tuple))
            or not 1 <= len(symbols) <= 30 or not all(isinstance(s, str) and s.isascii()
            and re.fullmatch("[A-Za-z0-9]{1,8}([./-][A-Za-z0-9]{1,3})?", s.strip()) for s in symbols)):
        raise ValueError("미국 종목 티커와 기준일을 확인하세요.")
    requested = [s.strip().upper() for s in symbols]
    if len(set(requested)) != len(requested):
        raise ValueError("중복 티커가 있습니다.")
    try:
        path, stamp = _source(dates, home, snapshot)
        day = dates[-1]
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            by_symbol = {s["symbol"]: s for s in _universe(db, day)[1]}
            result = [by_symbol[s] for s in requested]
            for row in result:
                args = row["listing_id"], day, day, row["period_id"]
                ticks = db.execute(_PRICES, args).fetchall()
                if len(ticks) != 1 or not all(math.isfinite(n) and n > 0 for n in ticks[0][1:]):
                    raise ValueError
        if timing_data._stamp(path) != stamp:
            raise ValueError
        return result
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error, ArithmeticError):
        raise ValueError("기준일의 종목 식별 정보와 시세를 확인하세요.") from None


@lru_cache(maxsize=2)
def _quotes(path, stamp, days):
    """Bound the scan to the same 379 closes for every requested horizon."""
    positions = {day: i for i, day in enumerate(days)}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        universe, stocks = _universe(db, days[-1])
        prices = np.full((len(stocks), len(days)), np.nan)
        adv = np.full(len(stocks), np.nan)
        for i, stock in enumerate(stocks):
            args = stock["listing_id"], max(days[0], stock["first"]), days[-1], stock["period_id"]
            rows = db.execute(_PRICES, args).fetchall()
            if not rows:
                continue
            dates, levels, traded = zip(*rows)
            idx = [positions[d] for d in dates]
            if len(idx) != len(set(idx)):
                continue
            prices[i, idx] = levels
            recent = [v for j, v in zip(idx[-21:], traded[-21:]) if j >= len(days) - 21]
            if len(recent) >= 17 and all(math.isfinite(v) and v > 0 for v in recent):
                adv[i] = math.fsum(recent) / len(recent)
    prices[~np.isfinite(prices)] = np.nan
    if timing_data._stamp(path) != stamp:
        raise ValueError("종목 시세 자료판이 변경됐습니다.")
    return universe, stocks, prices, adv


def _bh(p):
    """Benjamini-Hochberg over the full tested universe before filtering on sign."""
    order = np.argsort(p)
    q = np.empty(len(p))
    weighted = p[order] * len(p) / np.arange(1, len(p) + 1)
    q[order] = np.minimum(1., np.minimum.accumulate(weighted[::-1])[::-1])
    return q


def _decompose(y, x, width):
    """Mean break against prior intercept + slope, with a HAC sandwich SE.

    Rows are stocks. Missing returns retain their time positions, so a missing
    pair never becomes a one-session return or an adjacent HAC observation.
    """
    mask = np.isfinite(y) & np.isfinite(x)
    before, after = mask.copy(), mask.copy()
    before[:, -width:] = False
    after[:, :-width] = False
    k, n = before.sum(1), after.sum(1)
    base_count, count = np.maximum(1, k), np.maximum(1, n)
    x = np.nan_to_num(x)
    y = np.where(mask, y, 0.)
    x0 = (x * before).sum(1) / base_count
    x1 = (x * after).sum(1) / count
    y0 = (y * before).sum(1) / base_count
    y1 = (y * after).sum(1) / count
    centered = (x - x0[:, None]) * before
    ss = (centered**2).sum(1)
    beta = (centered * y).sum(1) / np.maximum(ss, 1e-12)
    drift = y0 - beta * x0
    market = beta * x1
    delta = y1 - drift - market
    # Influence of each training observation on the projected window mean.
    weights = before / base_count[:, None] + centered * ((x1-x0) / np.maximum(ss, 1e-12))[:, None]
    residual = y - beta[:, None] * x - drift[:, None] - after * delta[:, None]
    g = residual * (after / np.sqrt(count * np.maximum(1, n-1))[:, None]
                    - weights * np.sqrt(base_count / np.maximum(1, k-2))[:, None])
    variance = (g*g).sum(1)
    # For brief windows use an uncorrelated scale for ranking only.
    if width >= 40:
        for lag in range(1, 6):
            variance += 2 * (1 - lag / 6) * (g[:, lag:] * g[:, :-lag]).sum(1)
    minimum = 3 if width == 5 else math.ceil(.8 * width)
    usable = ((k >= _MIN_BASE) & (n >= minimum) & mask[:, -1]
              & (ss > 1e-12) & (variance > 1e-20) & np.isfinite(variance))
    return dict(base_n=k, n=n, usable=usable, beta=beta, drift_bp=drift*1e4, market_bp=market*1e4,
                raw_bp=y1*1e4, adjusted_bp=(y1-market)*1e4, residual_bp=delta*1e4,
                strength=delta / np.sqrt(np.maximum(variance, 1e-20)))


@lru_cache(maxsize=2)
def _scan(path, stamp, days, factor, width):
    universe, stocks, prices, adv = _quotes(path, stamp, days)
    x = np.asarray(factor, dtype=float)
    clusters = []
    # Limit temporary matrices on large universes.
    for start in range(0, len(stocks), 512):
        p = prices[start:start+512, -(len(factor)+1):]
        with np.errstate(over="ignore", invalid="ignore"):
            y = p[:, 1:] / p[:, :-1] - 1
        clusters.append(_decompose(y, x, width))
    if not clusters:
        return universe, stocks, prices, adv, {}, []
    stats = {k: np.concatenate([block[k] for block in clusters]) for k in clusters[0]}
    stats["usable"] &= np.isfinite(adv)
    tested = stats["usable"] & (stats["n"] >= 40)
    t = stats["strength"][tested]
    p = np.array([math.erfc(abs(v)/math.sqrt(2)) for v in t])
    for name, values in (("t", t), ("p", p), ("q", _bh(p))):
        stats[name] = np.full(len(stocks), np.nan)
        stats[name][tested] = values
    ranked = np.flatnonzero(stats["usable"] & (stats["residual_bp"] > 0))
    ranked = ranked[np.argsort(-stats["strength"][ranked], kind="stable")]
    return universe, stocks, prices, adv, stats, ranked


def _profile(i, data, days, factor, width):
    _, stocks, prices, adv, stats, _ = data
    stock, values = stocks[i], prices[i]
    row = {k: stock[k] for k in ("listing_id", "symbol", "mic", "isin", "name")}
    keys = ("beta", "drift_bp", "market_bp", "raw_bp", "adjusted_bp", "residual_bp", "strength", "t", "p", "q")
    row.update(dict.fromkeys(keys))
    row.update(n=int(stats["n"][i]), base_n=int(stats["base_n"][i]), reason="", significant=None,
               adv=float(adv[i]) if np.isfinite(adv[i]) else None, change=None, recent_change=None,
               start=days[-width-1], recent_start=None, history_n=0)
    # Cumulative performance requires the entire contiguous span, not just endpoints.
    recent = values[-width-1:]
    gaps = np.flatnonzero(~np.isfinite(recent))
    first = int(gaps[-1]+1) if len(gaps) else 0
    if first < width:
        row.update(recent_start=days[-width-1+first], history_n=width-first,
                   recent_change=float(recent[-1] / recent[first] - 1))
        if first == 0:
            row["change"] = row["recent_change"]
    if stats["usable"][i]:
        for key in keys:
            if np.isfinite(stats[key][i]):
                row[key] = float(stats[key][i])
        if row["q"] is not None:
            row["significant"] = row["q"] <= .05 and row["residual_bp"] > 0
    elif row["base_n"] < _MIN_BASE:
        row["reason"] = "상장 이력 또는 기준 구간 부족"
        # Estimate an exploratory slope on all available pairs, then remove the
        # market contribution only for the displayed horizon. No significance claim.
        x = np.asarray(factor, dtype=float)
        r = values[-len(x):] / values[-len(x)-1:-1] - 1
        valid = np.isfinite(x) & np.isfinite(r)
        if valid.sum() >= 10 and valid[-1] and row["n"] >= 3:
            u = x[valid] - x[valid].mean()
            if u @ u > 1e-12:
                slope = (u @ r[valid]) / (u @ u)
                row["adjusted_bp"] = float((r - slope*x)[-width:][valid[-width:]].mean() * 1e4)
    elif not np.isfinite(adv[i]):
        row["reason"] = "거래대금 미확인"
    else:
        row["reason"] = "공통 시세 또는 변동 부족"
    return row


def _lookup(stocks, query):
    term = query.casefold()
    hits = [i for i, r in enumerate(stocks) if term in (r["symbol"].casefold(), r["isin"].casefold())]
    if not hits and len(term) >= 2:
        hits = [i for i, r in enumerate(stocks) if term in r["name"].casefold() or term in r["original"].casefold()]
    return hits


def analyze(dates, scores, window, symbol="", *, home=None, snapshot=None, limit=15):
    """Return only aggregate counts, positive leaders and one optional exact lookup.

    Beta is the decimal return per training standard deviation of market PC1.
    Daily mean returns are in basis points. ADV is average USD traded per session.
    """
    out = dict(as_of=dates[-1] if dates else None, window=window, start=None,
               rows=[], lookup=None, universe=0, eligible=0, tested=0, positive=0,
               significant=0, n=0, base_n=0, issues=[])
    if (type(window) is not int or window not in _WIDTHS or not isinstance(symbol, str) or len(symbol) > 96
            or type(limit) is not int or not 1 <= limit <= 100):
        raise ValueError("종목 조회 기준을 확인하세요.")
    if (not isinstance(scores, dict) or not scores or len(dates) <= window
            or (snapshot is not None and (not isinstance(snapshot, str)
                or not re.fullmatch("[0-9a-f]{64}", snapshot)))):
        out["issues"].append("시장 요인 또는 시세 자료판 미확인")
        return out
    days = tuple(dates[-_HISTORY:])
    factor = tuple(scores.get(d) for d in days[1:][-(_BASE+window):])
    if any(v is not None and not math.isfinite(v) for v in factor):
        raise ValueError("시장 요인 점수를 확인하세요.")
    out.update(start=days[-window-1], n=sum(v is not None for v in factor[-window:]),
               base_n=sum(v is not None for v in factor[:-window]))
    try:
        path, stamp = _source(days, home, snapshot)
        data = _scan(path, stamp, days, factor, window)
        if timing_data._stamp(path) != stamp:
            raise ValueError
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error, ArithmeticError):
        out["issues"].append("미국 종목 시세와 시장 자료판을 확인하세요.")
        return out
    universe, stocks, _, _, stats, ranked = data
    out["universe"] = universe
    if stats:
        out.update(eligible=int(stats["usable"].sum()), tested=int(np.isfinite(stats["p"]).sum()),
                   positive=len(ranked), significant=int((stats["q"][ranked] <= .05).sum()))
        out["rows"] = [_profile(i, data, days, factor, window) for i in ranked[:limit]]
    if symbol.strip():
        hits = _lookup(stocks, symbol.strip())
        if len(hits) == 1:
            out["lookup"] = _profile(hits[0], data, days, factor, window)
        else:
            out["issues"].append("같은 이름의 종목이 여럿입니다. 티커를 입력하세요." if hits
                                 else "기준일에 확인된 미국 상장 보통주가 없습니다.")
    return out
