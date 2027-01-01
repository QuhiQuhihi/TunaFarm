"""Retrospective ETF comparisons on a verified release. The Korean calendar sets both endpoints."""

import sqlite3
from copy import deepcopy
from functools import lru_cache
from math import isfinite
from pathlib import Path
from threading import Lock

from .history import _accepted_report, _dates, _review, _state, _watchlist
from .history_source import _fingerprint, exchange_date, snapshot

_WINDOWS = (10, 20, 60, 120)
_LOCK = Lock()


def _period(db, item, issue, kr, us, window, fee_columns):
    row = {"dates": [], "prices": [], "issue": "", "count": 0, "fee_pct": None, "fee_as_of": None,
           "fee_type": None, "listing_id": None}
    if issue or item["asset_type"] != "ETF" or item["identity"] not in (
            "matched", "KRX", "exchange_match", "confirmed_rename", "latest_metadata"):
        return {**row, "issue": "상장 구간 또는 ETF 식별 미확인"}
    if (item["country"], item["currency"]) not in (("KR", "KRW"), ("US", "USD")):
        return {**row, "issue": "거래 통화 미확인"}

    row["listing_id"] = item["listing_id"]
    if fee_columns:
        fee = db.execute("""
            SELECT fee_pct, fee_as_of, fee_type FROM etf_master
            WHERE listing_id=? AND fee_as_of <= ? AND fee_as_of = date(fee_as_of, '+0 days')
        """, (item["listing_id"], kr[-1])).fetchone()
        if fee and isinstance(fee[0], (float, int)) and isfinite(fee[0]) and fee[0] >= 0 and fee[2]:
            row.update(fee_pct=fee[0], fee_as_of=fee[1], fee_type=fee[2])

    days = kr if item["country"] == "KR" else [d for d in us if d >= kr[0]]
    if not days or (days[0], days[-1]) != (kr[0], kr[-1]):
        return {**row, "issue": "시작일 또는 종료일이 미국 거래일과 불일치"}
    result = _review(db, item, days, max(1, len(days) - 1))
    observations = result["observations"]
    row["count"] = sum(1 for r in observations if r["adjusted_close_usable"] and not r["flags"] & (8 | 16))
    if len(kr) != window + 1 or len(observations) != len(days):
        return {**row, "issue": "상장 후 관측 기간 부족"}
    if row["count"] != len(days):
        return {**row, "issue": "수정종가 누락·거래량 0 또는 식별 불일치"}
    # A reported split can rule out volume comparisons. Xignite All already adjusts prices
    # for splits and distributions, so never rescale prices or add cash a second time.
    if not result["split_covered"] or any("cash" in msg for msg in result["issues"]):
        return {**row, "issue": "분할·분배금 이력 검증 보류"}
    return {**row, "dates": days, "prices": [r["adjusted_close"] for r in observations]}


@lru_cache(maxsize=2)
def _panels(path, digest, fingerprint, snapshot_id, day, identifiers):
    """One verified open covers all periods and listings. A file change invalidates reuse."""
    with snapshot(path, digest) as (db, _, verified):
        if verified["snapshot_id"] != snapshot_id:
            raise ValueError("시세 자료 버전 불일치")
        kr = _dates(db, "KR", day, max(_WINDOWS))
        us = [r[0] for r in db.execute("""
            SELECT trade_date FROM trading_calendar WHERE country='US' AND trade_date BETWEEN ? AND ? ORDER BY trade_date
        """, (kr[0], day))]
        fees = {"fee_pct", "fee_type"} <= {c["name"] for c in db.execute("PRAGMA table_info(etf_master)")}
        items = list(_watchlist(db, verified["through"], day, (), identifiers, None, "ETF"))
        return {n: {item["identifier"]: _period(db, item, issue, kr[-(n + 1):], us, n, fees)
                    for item, _, issue in items} for n in _WINDOWS}


def read(home, check, day, identifiers, window):
    """Use the audit pinned by the ACE disclosure. Never fill a holiday or bridge listing intervals."""
    if type(window) is not int or window not in _WINDOWS:
        raise ValueError("지원하지 않는 비교 기간")
    exchange_date(day)
    home = Path(home).resolve()
    try:
        state = _state(home)
        if not state["current"] or state["current"] != state["last_attempt"]:
            raise ValueError("시세 자료 갱신 실패")
        release = _accepted_report(home, check["audit_id"])["release"]
        if release["snapshot_id"] != check["market_snapshot_id"]:
            raise ValueError("ACE 공시와 시세 자료 버전 불일치")
        path = Path(release["source_file"])
        with _LOCK:
            before = _fingerprint(path)
            panels = _panels(path, release["sha256"], before, release["snapshot_id"], day,
                             tuple(sorted(set(identifiers))))
            if _fingerprint(path) != before or _state(home) != state:
                raise ValueError("조회 중 시세 자료 변경")
            return deepcopy(panels[window])
    except (OSError, sqlite3.Error, KeyError, TypeError, AttributeError) as exc:
        raise ValueError("시세 검증 자료 확인 필요") from exc
