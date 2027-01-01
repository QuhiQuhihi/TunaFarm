"""Attach daily raw KRW candles from the ACE monitor's pinned market release."""

import sqlite3
from pathlib import Path

from .history import DEFAULT_HOME, _accepted_report, _state, _watchlist
from .history_source import exchange_date, snapshot
from .history_window import _observation
from .issuer_risk import _split_history

_FIELDS = ("open", "high", "low", "volume")


def _candles(db, fund, release):
    end = exchange_date(fund["date"])
    if (fund["market_snapshot_id"] != release["snapshot_id"] or end > release["through"]["KR"]
            or fund["currency"] != "KRW" or fund["stale"] or fund["history_stale"]):
        return
    symbol, lid = fund["id"], fund["listing_id"]
    (item, _, issue), = _watchlist(db, release["through"], end, (), [symbol + ".XKRX"], None, "ETF")
    if (issue or type(lid) is not int or item["listing_id"] != lid or item["asset_type"] != "ETF"
            or item["country"] != "KR" or item["currency"] != "KRW"
            or item["identity"] not in ("matched", "KRX", "exchange_match", "confirmed_rename", "latest_metadata")):
        return
    matches = db.execute("""
        SELECT listing_id FROM etf_master WHERE country='KR' AND currency='KRW' AND symbol=? AND isin=?
    """, (symbol, fund["isin"])).fetchall()
    if not fund["isin"] or len(matches) != 1 or matches[0][0] != lid:
        return

    # Only show units comparable to the selected close. Never splice pre-split prices.
    splits = {}
    _split_history(db, item, end, splits)
    if not splits.get("split_from"):
        return
    start = max(splits["split_from"], splits["last_split"] or "", exchange_date(fund["listing_date"]))
    by_date = {r["date"]: r for r in fund["nav"]}
    if len(by_date) != len(fund["nav"]):
        return
    for raw in db.execute("""
        SELECT p.* FROM prices p JOIN trading_calendar c USING(trade_date) JOIN sources s USING(source_id)
        WHERE c.country='KR' AND p.listing_id=? AND p.trade_date BETWEEN ? AND ?
    """, (lid, start, end)):
        bar = _observation(dict(raw))
        row = by_date.get(bar["trade_date"])
        if not row or bar["flags"] is None or bar["flags"] & (8 | 16):
            continue
        # A verified zero is a count. The reference price cannot form a traded candle.
        if bar["status"] == "reference" and row["close"] is None:
            yield row, {"volume": 0}
        # Adjustment-only flags do not invalidate raw prices or ETF unit counts.
        elif (bar["status"] == "usable" and type(row["close"]) in (int, float)
              and bar["close"] == row["close"] and int(bar["volume"]) == bar["volume"]):
            yield row, {key: bar[key] for key in _FIELDS}


def enrich(funds, history=DEFAULT_HOME):
    """Add optional candles to one public monitor projection, retaining its verified closes."""
    for fund in funds:
        for row in fund["nav"]:
            row.update(dict.fromkeys(_FIELDS))
    if not funds:
        return
    try:
        home = Path(history)
        state = _state(home)
        if not state["current"] or state["current"] != state["last_attempt"]:
            return
        audit = funds[0]["audit_id"]
        release = _accepted_report(home, audit)["release"]
        # Delay publication until snapshot() verifies the file again on exit.
        pending = []
        with snapshot(release["source_file"], release["sha256"]) as (db, _, verified):
            if any(verified[k] != release[k] for k in ("snapshot_id", "sha256", "through")):
                return
            for fund in funds:
                if fund["audit_id"] == audit:
                    pending.extend(_candles(db, fund, verified))
        if _state(home) != state:
            return
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError, AttributeError):
        return
    for row, values in pending:
        row.update(values)
