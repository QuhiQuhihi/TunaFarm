"""Local exchange observations for retrospective thematic research. No portfolio calculations.

Inventory rows are listing intervals, not a historical universe. Current profiles and
adjusted prices may include later information. A quote's trade date is not its availability.
"""

import math
import re
from contextlib import contextmanager
from pathlib import Path

from . import history
from .ace_disclosure import _FUNDS
from .display_names import display_name
from .external_peers import _profiles
from .history_source import COVERED, exchange_date, snapshot
from .history_window import _observation

_IDENTITIES = {"matched", "KRX", "exchange_match", "confirmed_rename", "latest_metadata"}
_HOUSE = re.compile(r"한국투자신탁운용|Korea Investment (?:Trust|Management)|\b(?:KINDEX|ACE)\b", re.IGNORECASE)


@contextmanager
def _release(home, audit_id):
    home = Path(home).resolve()
    state = history._state(home)
    if not state.get("current") or state["current"] != state.get("last_attempt"):
        raise ValueError("시세 자료의 최근 검증을 확인하세요.")
    report = history._accepted_report(home, audit_id or state["current"])
    release = report["release"]
    with snapshot(release["source_file"], release["sha256"]) as (db, _, verified):
        if any(verified[k] != release[k] for k in ("snapshot_id", "through", "start", "end", "updated_utc")):
            raise ValueError("시세 자료와 등록 내역이 다릅니다.")
        meta = {k: release[k] for k in ("snapshot_id", "sha256", "first_seen_at", "updated_utc",
                                        "through", "start", "end", "sources", "flags")}
        yield db, dict(meta, audit_id=report["audit_id"], audit_status=report["status"],
                       retrospective_only=True, pinned=report["audit_id"] != state["current"])
    if state != history._state(home):
        raise ValueError("조회 중 시세 자료가 바뀌었습니다.")


def _marks(items):
    return ",".join("?" for _ in items)


def _listings(db, *, ids=(), symbols=()):
    profiles = _profiles()
    columns = []
    for table, alias, fields in (
        ("listings", "l", ("name", "reference_name", "isin", "identifier_as_of", "raw_fetched_utc", "adjusted_fetched_utc")),
        ("etf_master", "e", ("provider", "asset_class", "profile_as_of", "index_as_of", "underlying_index",
                              "comparison_index", "management_flag", "listing_date", "inception_date")),
    ):
        available = {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
        columns.extend(f"{alias}.{k}" if k in available else f"NULL AS {k}" for k in fields)
    where, args = "", ()
    if ids:
        where, args = f" AND l.listing_id IN ({_marks(ids)})", ids
    elif symbols:
        marks = _marks(symbols)
        where = f" AND (upper(l.symbol) IN ({marks}) OR upper(l.identifier) IN ({marks}))"
        args = symbols + symbols
    sql = f"""
        SELECT l.listing_id,l.identifier,l.symbol,l.mic,l.country,l.currency,l.asset_type,l.identity,
               l.range_start,l.range_end,l.first_date,l.last_date,l.is_active_listing,{",".join(columns)}
        FROM listings l LEFT JOIN etf_master e ON e.listing_id=l.listing_id
        WHERE ((l.country='US' AND l.asset_type IN ('Stock','DR','ETF')) OR
               (l.country='KR' AND l.asset_type IN ('Stock','ETF'))) {where}
        ORDER BY l.listing_id
    """
    for raw in db.execute(sql, args):
        item = dict(raw)
        name = item["raw_name"] = item["name"]
        code = item["symbol"]
        if item["asset_type"] == "ETF":
            labels = " ".join(v for v in (name, item["reference_name"], item["provider"]) if v)
            if (not (item["provider"] or "").strip() or _HOUSE.search(labels)
                    or (item["country"] == "KR" and code in _FUNDS)):
                continue
            code_key = code
        else:
            code_key = code + " US" if item["country"] == "US" else code
        item["name"] = (profiles.get(item["identifier"], {}).get("name")
                        or display_name(name, code_key, item["reference_name"]))
        yield item


def inventory(*, symbols=(), query="", country=None, asset_type=None, home=history.DEFAULT_HOME, audit_id=None):
    """Exact symbol(s) or qualified IDs, optional substring search in names, provider and index.

    Includes historical intervals and unresolved listings for identification. Check the
    provider, original name, class, identity and dates before choosing a listing ID.
    """
    if country not in (None, "US", "KR") or asset_type not in (None, "ETF", "Stock", "DR"):
        raise ValueError("시장 또는 자산 유형을 확인하세요.")
    symbols = (symbols,) if isinstance(symbols, str) else symbols
    symbols = tuple(dict.fromkeys(s.strip().upper() for s in symbols))
    term = query.strip().casefold()
    with _release(home, audit_id) as (db, meta):
        rows = []
        for item in _listings(db, symbols=symbols):
            if country and item["country"] != country or asset_type and item["asset_type"] != asset_type:
                continue
            if term and not any(term in (item[k] or "").casefold() for k in (
                    "name", "raw_name", "reference_name", "identifier", "provider", "underlying_index", "comparison_index")):
                continue
            rows.append({**item, "audit_id": meta["audit_id"], "snapshot_id": meta["snapshot_id"]})
    return rows


def _events(db, item, days):
    lid, family = item["listing_id"], item["asset_type"].lower()
    required = {family + "_event_coverage", family + "_splits", family + "_distribution_days"}
    if not required <= {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}:
        return {}, {}, set()
    periods = {r["event_family"]: dict(r) for r in db.execute(
        f"SELECT * FROM {family}_event_coverage WHERE listing_id=?", (lid,))}
    args = (lid, days[0], days[-1])
    splits = {}
    for row in db.execute(f"""SELECT ex_date,split_ratio FROM {family}_splits
                             WHERE listing_id=? AND ex_date BETWEEN ? AND ?""", args):
        date, ratio = row
        splits[date] = ratio if (date not in splits and isinstance(ratio, (int, float))
                                 and math.isfinite(ratio) and ratio > 0) else None
    conflicts = {r[0] for r in db.execute(f"""SELECT ex_date FROM {family}_distribution_days
        WHERE listing_id=? AND ex_date BETWEEN ? AND ? AND (conflicting_amounts OR currency<>?)""",
                                         (*args, item["currency"]))}
    return periods, splits, conflicts


def _covered(periods, event, date):
    info = periods.get(event)
    return bool(info and info["result"] in COVERED[event] and info["start_date"] and info["end_date"]
                and info["start_date"] <= date <= info["end_date"])


def _series(db, item, days, quotes):
    periods, splits, conflicts = _events(db, item, days)
    currency = "USD" if item["country"] == "US" else "KRW"
    identity_ok = (item["identity"] in _IDENTITIES and item["currency"] == currency and
                   item["identifier"] == item["symbol"] + "." + item["mic"])
    rows = []
    for day in days:
        row = _observation(quotes.get(day, {"trade_date": day}))
        issues = row["issues"]
        listed = bool(item["range_start"] and item["range_end"] and item["range_start"] <= day <= item["range_end"])
        if not listed:
            issues.append("outside listing period")
        if not identity_ok:
            issues.append("listing identity or currency unresolved")
        split_ok = _covered(periods, "split", day) and (day not in splits or splits[day] is not None)
        cash_ok = _covered(periods, "dividend", day) and day not in conflicts
        if not split_ok:
            issues.append("split history incomplete")
        if not cash_ok:
            issues.append("cash history incomplete or conflicting")
        close_ok = bool(identity_ok and listed and row["status"] == "usable" and not row["flags"] & (8 | 16))
        value = row["close"] * row["volume"] if close_ok else None
        if value is not None and not math.isfinite(value):
            value = None
            issues.append("traded value proxy overflow")
        row.update(usable=bool(close_ok and row["adjusted_close_usable"] and split_ok and cash_ok),
                   close_usable=close_ok, listed=listed, value=value, split_ratio=splits.get(day),
                   split_covered=split_ok, dividend_covered=cash_ok, available_at=None,
                   source_ref=f'prices/{item["listing_id"]}/{day}' if row["source_id"] else None)
        rows.append(row)
    return dict(item, observations=rows, event_coverage=periods, split_dates=sorted(splits),
                usable_count=sum(r["usable"] for r in rows), issues=list(dict.fromkeys(
                    issue for r in rows for issue in r["issues"])))


def read(listing_ids, start="2026-05-01", end=None, *, home=history.DEFAULT_HOME, audit_id=None):
    """One verified opening, exact listing IDs and a row per local exchange session.

    "usable" qualifies an adjusted close for retrospective use only. Preserve missing
    and flagged prices and never reapply splits. Volume is in shares or units. Value is
    close × volume in local currency, not actual turnover. Individual publication times
    are unknown. First local availability refers to the release as a whole.
    """
    ids = tuple(listing_ids)
    if (not ids or any(type(k) is not int or not 0 < k < 2**63 for k in ids) or len(ids) != len(set(ids))):
        raise ValueError("서로 다른 상장 ID가 필요합니다.")
    with _release(home, audit_id) as (db, result):
        end = result["end"] if end is None else exchange_date(end)
        if not result["start"] <= exchange_date(start) <= end <= result["end"]:
            raise ValueError("검증된 시세 기간을 확인하세요.")
        listings = {r["listing_id"]: r for r in _listings(db, ids=ids)}
        if set(ids) != listings.keys():
            raise ValueError(f"지원 대상 또는 타사 여부를 확인할 수 없는 상장 ID {sorted(set(ids) - listings.keys())}")
        calendars = {country: [r[0] for r in db.execute("""
            SELECT trade_date FROM trading_calendar WHERE country=? AND trade_date BETWEEN ? AND ? ORDER BY trade_date
        """, (country, start, min(end, through)))] for country, through in result["through"].items()}
        if any(not calendars[r["country"]] for r in listings.values()):
            raise ValueError("요청한 시장에 해당 기간 거래일이 없습니다.")
        quotes = {k: {} for k in ids}
        for row in db.execute(f"""SELECT * FROM prices WHERE listing_id IN ({_marks(ids)})
                                 AND trade_date BETWEEN ? AND ?""", (*ids, start, end)):
            quotes[row["listing_id"]][row["trade_date"]] = dict(row)
        result.update(start=start, end=end, calendars=calendars,
                      items={k: _series(db, listings[k], calendars[listings[k]["country"]], quotes[k]) for k in ids})
    return result
