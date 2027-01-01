"""Dated ACE research baskets and adjusted KRW prices from the pinned history release."""

import sqlite3
from contextlib import closing
from copy import deepcopy
from datetime import date, timedelta
from functools import lru_cache
from math import fsum, isfinite
from pathlib import Path
from threading import Lock

from .display_names import display_name
from .history import _accepted_report, _state
from .history_source import COVERED, _fingerprint, exchange_date
from .history_window import _observation
from .issuer_risk import _listing, _verify

_LOCK = Lock()
_ADV = 20


def _events(db, item, first, end):
    """A gap in event coverage blocks only the dates affected."""
    table = item["asset_type"].lower()
    lid = item["listing_id"]
    coverage = {r["event_family"]: r for r in db.execute(
        f"SELECT * FROM {table}_event_coverage WHERE listing_id=?", (lid,))}
    intervals = []
    for family, results in COVERED.items():
        row = coverage.get(family)
        if not row or row["result"] not in results or not row["start_date"] or not row["end_date"]:
            return None
        intervals.append((row["start_date"], row["end_date"]))
    conflicts = {r["ex_date"] for r in db.execute(f"""
        SELECT ex_date, currency, conflicting_amounts FROM {table}_distribution_days
        WHERE listing_id=? AND ex_date BETWEEN ? AND ?
    """, (lid, first, end)) if r["conflicting_amounts"] or r["currency"] != item["currency"]}
    return max(a for a, _ in intervals), min(b for _, b in intervals), conflicts


def _series(db, item, sessions, fx):
    """Local-session ADV uses actual share volume and raw closes, never adjusted closes."""
    prices, amounts, adv, gaps = {}, {}, {}, {}
    start, end = max(sessions[0], item["range_start"]), min(sessions[-1], item["range_end"])
    events = _events(db, item, start, end)
    quotes = {r["trade_date"]: _observation(dict(r)) for r in db.execute("""
        SELECT * FROM prices WHERE listing_id=? AND trade_date BETWEEN ? AND ?
    """, (item["listing_id"], start, end))}
    for i, day in enumerate(sessions):
        rate = fx.get(day) if item["currency"] == "USD" else 1
        r = quotes.get(day)
        if not r:
            gaps[day] = "상장 구간 시세 없음"
            continue
        if r["status"] not in ("usable", "reference") or r["flags"] & (8 | 16):
            gaps[day] = "종목 식별 또는 시세 검증 필요"
            continue
        if not rate:
            gaps[day] = "해당일 원·달러 환율 없음"
            continue
        amounts[day] = r["close"] * r["volume"] * rate
        if i >= _ADV - 1:
            window = sessions[i + 1 - _ADV:i + 1]
            if all(d in amounts for d in window):
                adv[day] = fsum(amounts[d] for d in window) / _ADV
        # A verified close with zero volume records value but provides no evidence of a trade.
        if not events or not events[0] <= day <= events[1] or day in events[2]:
            gaps[day] = "분할·배당 이력 확인 필요"
        elif (r["flags"] & (4 | 128) or (r["adjusted_close"] or 0) <= 0
              or (r["adjustment_factor"] or 0) <= 0):
            gaps[day] = "수정종가 검증 필요"
        else:
            prices[day] = r["adjusted_close"] * rate
            if r["status"] == "reference":
                gaps[day] = "거래량 0 · 평가 전용"
    return {"prices": prices, "amounts": amounts, "adv": adv, "gaps": gaps}


def _resolve(db, members):
    """Resolve codes at each disclosure. Never join different listings into one price series."""
    rows, items, issues, markets = {}, {}, {}, {}
    for day, basket in members:
        issues[day] = {}
        seen = set()
        for code, name in basket:
            row = rows.setdefault(code, {
                "name": display_name(name, code), "identifier": None, "issuer": None, "currency": None,
                "prices": {}, "amounts": {}, "adv": {}, "gaps": {}, "issue": "상장 종목 식별 확인 필요",
            })
            meta = {}
            item = _listing(db, day, code, name, meta)
            if meta.get("currency") == "USD":
                markets.setdefault("US", day)
            if not item:
                reason = meta.get("issue", "상장 종목 식별 확인 필요")
                if code.startswith(("A116", "A506")) and "선물" in name:
                    reason = "개별주식 선물 제외"
            elif item["asset_type"] == "ETF":
                reason = "ETF 제외"
            elif code in items and items[code]["listing_id"] != item["listing_id"]:
                reason = "상장 식별자 변경 · 시세 연결 보류"
            else:
                if item["listing_id"] in seen:
                    raise ValueError("공시 내 동일 상장 종목 중복")
                seen.add(item["listing_id"])
                if code not in items:
                    row["name"] = display_name(name, code)
                if item["mic"] == "XKOS":
                    markets.setdefault("XKOS", day)
                items[code] = item
                cik = (item.get("cik") or "").lstrip("0")
                row.update(meta, issue="", issuer=f"CIK-{cik}" if cik else item["identifier"])
                continue
            issues[day][code] = reason
            if code not in items:
                row.update(issue=reason, currency=meta.get("currency"))
    return rows, items, issues, markets


def _calendar(db, markets, first, end, fx):
    # Cross-market funds require common dates from their first US disclosure.
    # A later change in the basket cannot alter earlier signals.
    start = (date.fromisoformat(first) - timedelta(days=45)).isoformat()
    sessions = {market: [r[0] for r in db.execute("""
        SELECT trade_date FROM trading_calendar WHERE country=? AND trade_date BETWEEN ? AND ?
        ORDER BY trade_date
    """, (market, start, end))] for market in ("KR", "US")}
    dates = set(sessions["KR"])
    skipped = {}
    if "US" in markets:
        since = start if markets["US"] == first else markets["US"]
        common = set(sessions["US"]).intersection(fx)
        dates = {day for day in dates if day < since or day in common}
    if "XKOS" in markets:
        # Skip venue failures, never the specific sessions when a selected stock is missing.
        for day, count, missing in db.execute("""
            SELECT trade_date, count(*), sum((flags & 4) != 0) AS missing
            FROM listings JOIN prices USING(listing_id)
            WHERE mic='XKOS' AND asset_type='Stock' AND trade_date BETWEEN ? AND ?
            GROUP BY trade_date HAVING missing * 2 > count(*)
        """, (markets["XKOS"], end)):
            if day in dates:
                dates.remove(day)
                skipped[day] = f"코스닥 수정종가 {count:,}개 중 {missing:,}개 누락 · 평가일 제외"
    if end not in dates:
        raise ValueError("기준일 공통 시세 또는 환율 없음")
    return sessions, sorted(dates), skipped


@lru_cache(maxsize=16)
def _panel(path, digest, fingerprint, snapshot_id, ticker, listing_id, members, end, rates):
    _verify(path, digest, fingerprint, snapshot_id)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        fx = dict(rates)
        rows, items, issues, markets = _resolve(db, members)
        sessions, dates, skipped = _calendar(db, markets, members[0][0], end, fx)
        etf = db.execute("""
            SELECT * FROM listings WHERE listing_id=? AND identifier=? AND country='KR'
            AND currency='KRW' AND asset_type='ETF' AND ? BETWEEN range_start AND range_end
        """, (listing_id, ticker + ".XKRX", end)).fetchone()
        if not etf:
            raise ValueError("비교 ETF 상장 식별 불일치")
        # The engine checks ACE closes separately within each comparison period.
        ace = _series(db, etf, sessions["KR"], fx)["prices"]
        for code, item in items.items():
            rows[code].update(_series(db, item, sessions[item["country"]], fx))
    return {"dates": dates, "ace": ace, "rows": rows, "issues": issues, "skipped": skipped}


def read(home, fund, baskets, fx):
    """Return KRW observations and dated exclusions, leaving selection to each signal date."""
    try:
        if fund["scope"] != "public" or fund["stale"] or fund["history_stale"]:
            raise ValueError("공개 바스켓과 시세 자료를 확인하세요.")
        end = exchange_date(fund["snapshot_date"])
        members = tuple((exchange_date(day), tuple((r["security_id"], r["name"]) for r in doc["basket"]))
                        for day, doc in sorted(baskets.items()))
        if (not members or members[-1][0] > end or any(
                not basket or len({k for k, _ in basket}) != len(basket) for _, basket in members)):
            raise ValueError("공시일 또는 구성 종목 중복 확인 필요")
        rates = tuple(sorted((exchange_date(d), v) for d, v in fx.items() if d <= end))
        if any(type(v) not in (float, int) or not isfinite(v) or v <= 0 for _, v in rates):
            raise ValueError("원·달러 환율 확인 필요")
        home = Path(home).resolve()
        check, state = fund["market_check"], _state(home)
        if not state["current"] or state["current"] != state["last_attempt"] or state["current"] != check["audit_id"]:
            raise ValueError("시세 자료 갱신 또는 연결 확인 필요")
        release = _accepted_report(home, check["audit_id"])["release"]
        if release["snapshot_id"] != check["market_snapshot_id"]:
            raise ValueError("공시와 시세 자료 버전 불일치")
        path = Path(release["source_file"]).resolve()
        with _LOCK:
            before = _fingerprint(path)
            panel = _panel(path, release["sha256"], before, release["snapshot_id"], fund["fund_id"],
                           check["listing_id"], members, end, rates)
            if before != _fingerprint(path) or state != _state(home):
                raise ValueError("조회 중 시세 자료 변경")
    except (OSError, sqlite3.Error, KeyError, TypeError, AttributeError) as exc:
        raise ValueError("시세 검증 자료 확인 필요") from exc
    return deepcopy(panel)
