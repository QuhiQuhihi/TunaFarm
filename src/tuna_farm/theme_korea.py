"""KRX common shares and KODEX 200 for retrospective KRW price-return SVD.

Use traded closes, correcting only verified changes in shares per old share.
Cash distributions are excluded consistently, including for the reference ETF.
"""
import hashlib
import math
import os
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing, contextmanager
from datetime import date
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import timing_data
from .history_source import exchange_date

_REFERENCE = ("069500", "KR7069500007", "XKRX", "ETF")


def _stamp(path):
    try:
        return timing_data._stamp(path)
    except (OSError, ValueError) as exc:
        raise ValueError("국내 시세 자료판과 갱신 상태를 확인하세요.") from exc


def _check(path, stamp):
    if _stamp(path) != stamp:
        raise ValueError("국내 시세 자료판이 변경됐습니다. 다시 조회하세요.")


@lru_cache(maxsize=2)
def _digest(path, stamp):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def source(home=None):
    root = Path(home if home is not None else os.environ.get("TUNA_FARM_DELIVERY") or timing_data.DEFAULT_HOME)
    files = list(root.glob("KR_stocks_ETFs_ISIN_MIC_CA_*.sqlite"))
    if len(files) != 1 or files[0].is_symlink() or not files[0].is_file():
        raise ValueError("delivery 폴더에 국내 주식 시세용 SQLite 파일이 한 개 있어야 합니다.")
    path = files[0].resolve(strict=True)
    stamp = _stamp(path)
    digest = _digest(path, stamp)
    _check(path, stamp)
    return path, stamp, digest


@contextmanager
def _open(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA mmap_size=1073741824")
        yield db


@lru_cache(maxsize=2)
def _calendar(path, stamp):
    with _open(path) as db:
        # A missing ETF close must not turn a trading day into a holiday.
        days = tuple(exchange_date(r[0]) for r in db.execute(
            "SELECT DISTINCT trade_date FROM daily_master ORDER BY trade_date"))
        if (not days or days[-1] > date.today().isoformat()
                or any(date.fromisoformat(day).weekday() >= 5 for day in days)):
            raise ValueError("국내 거래일을 확인하세요.")
        return days


def calendar(path, stamp):
    _check(path, stamp)
    days = _calendar(path, stamp)
    _check(path, stamp)
    return days


def _actions(db, days):
    # Require an unambiguous ex-date in the same listing. Never splice a
    # predecessor, surviving SPAC, merger or unverified notice into the series.
    events = db.execute("""
        SELECT old_listing_id, new_listing_id, event_date, action_type, split_ratio,
               old_symbol, old_isin, old_mic, old_type, new_symbol, new_isin, new_mic, new_type
          FROM ca_events
         WHERE event_date > ? AND event_date <= ? AND action_type <> 'cash'
    """, (days[0], days[-1]))
    excluded, splits = set(), defaultdict(dict)
    for old, new, day, kind, ratio, *ids in events:
        if (old != new or kind != "ratio" or ids[:4] != ids[4:]
                or not timing_data._positive(ratio) or day in splits[old]):
            excluded.update((old, new))
        else:
            splits[old][day] = (ratio, tuple(ids[:4]))
    return excluded, splits


def _prices(db, listing, identity, days, splits):
    # Keep invalid rows in the count. A second conflicting price for the same
    # session must not disappear just because only one quote passes the checks.
    rows = db.execute("""
        SELECT d.trade_date,
               CASE WHEN d.symbol=? AND d.isin=? AND d.mic=? AND d.asset_type=? AND d.currency='KRW'
                         AND d.has_price=1 AND d.has_trade=1 AND p.volume>0 AND p.close>0
                         AND typeof(p.volume)='integer' AND typeof(p.close) IN ('integer','real')
                    THEN p.close END,
               p.split_ratio, p.adjusted_close
          FROM daily_master d JOIN prices p USING(listing_id, trade_date)
         WHERE d.listing_id=? AND d.trade_date BETWEEN ? AND ?
         ORDER BY d.trade_date
    """, (*identity, listing, days[0], days[-1])).fetchall()
    if len(rows) != len(days) or any(row[0] != day or row[1] is None for row, day in zip(rows, days)):
        return None
    levels = np.array([r[1] for r in rows], dtype=float)
    applied = 0
    for i, (day, close, ratio, adjusted) in enumerate(rows):
        if not i or ratio is None:
            continue
        # A 4-for-1 share change divides earlier levels by four, never the
        # ex-date itself. Confirm the direction using the vendor's two levels.
        _, prior, _, previous = rows[i-1]
        if (splits.get(day) != (ratio, identity)
                or not timing_data._positive(previous) or not timing_data._positive(adjusted)
                or not math.isclose(close * ratio / prior, adjusted / previous, abs_tol=1e-6)):
            return None
        levels[:i] /= ratio
        applied += 1
    if applied != len(splits) or not np.isfinite(levels).all() or (levels <= 0).any():
        return None
    return levels


def quotes(path, stamp, days):
    """Validate every KRX session first, then sample the requested common dates."""
    axis = calendar(path, stamp)
    if not days or tuple(days) != tuple(sorted(set(days))) or not set(days).issubset(axis):
        raise ValueError("국내 종목의 공통 거래일과 기준일을 확인하세요.")
    full = axis[axis.index(days[0]):axis.index(days[-1])+1]
    positions = {day: i for i, day in enumerate(full)}
    keep = [positions[d] for d in days]
    with _open(path) as db:
        excluded, splits = _actions(db, full)
        rows = db.execute("""
            SELECT d.listing_id, d.symbol, d.isin, d.mic, d.asset_type, d.kr_name, l.listing_id
              FROM daily_master d LEFT JOIN periods l ON d.listing_id=l.listing_id
               AND d.symbol=l.symbol AND d.mic=l.mic AND d.isin=l.isin AND d.asset_type=l.asset_type
               AND l.first_session<=? AND l.last_session>=d.trade_date
             WHERE d.trade_date=? AND (d.asset_type='Stock' OR d.symbol='069500')
             ORDER BY d.listing_id
        """, (days[0], days[-1])).fetchall()
        counts = [Counter(r[i] for r in rows) for i in (0, 1, 2)]
        universe = sum(r[4] == "Stock" for r in rows)
        stocks, prices, benchmark = [], [], None
        for row in rows:
            listing, symbol, isin, mic, kind, name, period = row
            if (type(listing) is not int or listing != period or listing in excluded or not name
                    or mic not in ("XKRX", "XKOS") or not re.fullmatch("[A-Z0-9]{6}", symbol or "")
                    or not re.fullmatch("[A-Z]{2}[A-Z0-9]{9}[0-9]", isin or "")
                    or (isin.startswith("KR") and isin[3:9] != symbol)
                    or any(c[v] != 1 for c, v in zip(counts, row[:3]))):
                continue
            identity = row[1:5]
            levels = _prices(db, listing, identity, full, splits.get(listing, {}))
            if levels is None:
                continue
            if identity == _REFERENCE:
                benchmark = levels[keep]
            elif kind == "Stock":
                stocks.append(dict(listing_id=listing, symbol=symbol, isin=isin, mic=mic,
                                   name=name, original=name))
                prices.append(levels[keep])
    _check(path, stamp)
    if benchmark is None:
        raise ValueError("KODEX 200(069500)의 거래일별 식별 정보와 시세를 확인하세요.")
    return universe, stocks, np.asarray(prices).reshape(len(stocks), len(keep)), benchmark
