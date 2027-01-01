"""Read the local US delivery for retrospective market research only.

Every series retains the full US date axis. Callers must form daily returns
before dropping gaps. An adjusted price does not establish publication time.
"""

import hashlib
import math
import os
import sqlite3
from collections import Counter
from contextlib import closing
from copy import deepcopy
from datetime import date
from functools import lru_cache
from pathlib import Path

from .history_source import _fingerprint, exchange_date

DEFAULT_HOME = Path(r"C:\workspace\tuna\delivery")
MARKET = ("SPY", "RSP", "QQQ", "IWM")
SECTORS = ("XLC", "XLY", "XLP", "XLE", "XLF", "XLV", "XLI", "XLB", "XLRE", "XLK", "XLU")
EQUITY = MARKET + SECTORS
_SYMBOLS = EQUITY + ("EFA", "EEM", "IEF", "TLT", "LQD", "GLD", "DBC")
_NAMES = dict(zip(_SYMBOLS, (
    "미국 대형주", "미국 대형주 동일비중", "나스닥 100", "미국 소형주",
    "커뮤니케이션서비스", "경기소비재", "필수소비재", "에너지", "금융", "헬스케어",
    "산업재", "소재", "부동산", "정보기술", "유틸리티", "미국 외 선진국", "신흥국",
    "미국 중기 국채", "미국 장기 국채", "투자등급 회사채", "금", "원자재",
), strict=True))


def _dates(db):
    # No exchange calendar is supplied. Seek distinct dates across the
    # entire delivery so a missing quote for every selected ETF stays a gap.
    rows = db.execute("""
        WITH RECURSIVE dates(day) AS (
          SELECT min(trade_date) FROM prices
          UNION ALL
          SELECT (SELECT min(trade_date) FROM prices WHERE trade_date > day)
          FROM dates WHERE day IS NOT NULL
        ) SELECT day FROM dates WHERE day IS NOT NULL ORDER BY day
    """)
    try:
        days = [exchange_date(row[0]) for row in rows]
    except ValueError as exc:
        raise ValueError("미국 거래일 형식을 확인하세요.") from exc
    if not days or days[-1] > date.today().isoformat() or any(date.fromisoformat(d).weekday() > 4 for d in days):
        raise ValueError("미국 거래일을 확인하세요.")
    return days


def _positive(value):
    return type(value) in (float, int) and math.isfinite(value) and value > 0


def _valid_price(row):
    if not all(_positive(row[k]) for k in ("open", "high", "low", "close", "adjusted_close", "adjustment_factor")):
        return False
    # Provider factors (close / adjusted_close) are rounded to six decimals.
    return (row["low"] <= row["open"] <= row["high"] and row["low"] <= row["close"] <= row["high"]
            and math.isclose(row["close"] / row["adjusted_close"], row["adjustment_factor"],
                             abs_tol=1e-6, rel_tol=1e-6))


def _identifier_valid(row, listing):
    # Use the delivery's strict_history criteria as well as the dated mapping.
    # Never use a current ticker alone to repair an uncertain corporate action.
    return (row["lookup_ok"] == 1 and row["action_bounded"] == 1
            and row["period_listing"] == listing["listing_id"]
            and all(row[k] == listing[k] for k in ("symbol", "mic", "currency", "asset_type", "isin", "cusip"))
            and isinstance(row["first_session"], str) and isinstance(row["last_session"], str)
            and row["first_session"] <= row["trade_date"] <= row["last_session"])


def _series(db, symbol, positions, issues):
    label = f"{_NAMES[symbol]}({symbol})"
    values = [None] * len(positions)
    basic = set()
    listings = list(db.execute("""
        SELECT listing_id, symbol, mic, currency, asset_type, isin, cusip
        FROM periods WHERE symbol=? AND mic=? AND country='US' AND currency='USD' AND asset_type=?
    """, (symbol, "XNAS" if symbol in ("QQQ", "IEF", "TLT") else "ARCX",
          "Commodity ETP" if symbol == "DBC" else "ETF")))
    if len(listings) != 1:
        issues.append(f"{label} · 미국 상장 내역이 없거나 중복돼 제외했습니다.")
        return values, basic, None
    listing = dict(listings[0])
    isin, cusip = listing["isin"], listing["cusip"]
    if not (isinstance(isin, str) and isinstance(cusip, str) and len(isin) == 12 and len(cusip) == 9
            and isin[2:11] == cusip and isin.isalnum() and isin.isascii()):
        issues.append(f"{label} · ISIN과 CUSIP을 대조할 수 없어 제외했습니다.")
        return values, basic, None
    rows = db.execute("""
        SELECT p.trade_date, p.open, p.high, p.low, p.close, p.adjusted_close, p.adjustment_factor,
               p.lookup_ok, p.action_bounded, i.listing_id AS period_listing, i.symbol, i.mic, i.currency,
               i.asset_type, i.isin, i.cusip, i.first_session, i.last_session
        FROM prices p LEFT JOIN identifier_periods i ON p.period_id=i.period_id
        WHERE p.listing_id=? ORDER BY p.trade_date
    """, (listing["listing_id"],))
    rejected = Counter()
    seen = set()
    for row in rows:
        pos = positions[row["trade_date"]]
        if pos in seen:
            issues.append(f"{label} · 같은 거래일의 시세가 중복돼 제외했습니다.")
            return [None] * len(positions), set(), None
        seen.add(pos)
        if not _valid_price(row):
            rejected["가격 범위·조정 계수"] += 1
            continue
        basic.add(pos)
        if not _identifier_valid(row, listing):
            rejected["시점별 식별·기업행사"] += 1
            continue
        values[pos] = row["adjusted_close"]
    if len(seen) != len(positions):
        rejected["시세 없음"] = len(positions) - len(seen)
    if rejected:
        detail = ", ".join(f"{reason} {n}일" for reason, n in rejected.items())
        issues.append(f"{label} · {detail} 제외")
    return values, basic, listing


def _panel(db):
    days = _dates(db)
    positions = {day: pos for pos, day in enumerate(days)}
    prices, identifiers, issues = {}, {}, []
    basic = set(positions.values())
    for symbol in _SYMBOLS:
        values, valid, identifiers[symbol] = _series(db, symbol, positions, issues)
        prices[symbol] = values
        if symbol in EQUITY:
            basic.intersection_update(valid)
    strict = {i for i in basic if all(prices[s][i] is not None for s in EQUITY)}
    coverage = dict(sessions=len(days), basic=len(basic), strict=len(strict),
                    returns=sum((i-1) in strict for i in strict),
                    by_symbol={s: sum(x is not None for x in v) for s, v in prices.items()})
    return dict(dates=days, prices=prices, coverage=coverage, identity=identifiers, issues=issues,
                currency="USD", available_at=None, retrospective_only=True)


def _stamp(path):
    # The SQLite change counter advances even on filesystems whose timestamp
    # resolution is coarser than two consecutive updates.
    try:
        fingerprint = _fingerprint(path)
    except ValueError as exc:
        raise ValueError("갱신 중인 미국 시세는 조회할 수 없습니다.") from exc
    with path.open("rb") as src:
        return fingerprint, src.read(100)


@lru_cache(maxsize=2)
def _read(path, stamp):
    with path.open("rb") as src:
        digest = hashlib.file_digest(src, "sha256").hexdigest()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        result = _panel(db)
    if _stamp(path) != stamp:
        raise ValueError("조회 중 미국 시세 파일이 변경됐습니다.")
    return dict(result, source=path.name, snapshot=digest)


def load_panel(home=None):
    """Return an isolated panel from a single sealed US delivery. Never fall back to a different source."""
    root = Path(home if home is not None else os.environ.get("TUNA_FARM_DELIVERY") or DEFAULT_HOME)
    try:
        files = list(root.glob("US_stocks_ETFs_CUSIP_ISIN_MIC_CA_*.sqlite"))
        if len(files) != 1 or not files[0].is_file() or files[0].is_symlink():
            raise ValueError("delivery 폴더에 미국 시세용 SQLite 파일이 한 개 있어야 합니다.")
        path = files[0].resolve(strict=True)
        stamp = _stamp(path)
        panel = deepcopy(_read(path, stamp))
        if stamp != _stamp(path):
            raise ValueError("조회 중 미국 시세 파일이 변경됐습니다.")
        return panel
    except (OSError, sqlite3.Error, KeyError, TypeError) as exc:
        raise ValueError("미국 시세 파일과 식별자·가격 열을 확인하세요.") from exc
