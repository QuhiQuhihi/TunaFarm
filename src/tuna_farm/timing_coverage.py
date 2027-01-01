"""Direct security matches in dated FunETF requests, never holdings or look-through.

The classification is the supplied catalog snapshot. Product names and both
identifier links must agree on the requested day. Later captures are replay
evidence only. No neighboring Korean day, symbol join or zero fill is used.
"""

import json
import os
import re
import sqlite3
from collections import Counter, defaultdict
from math import isfinite
from pathlib import Path

from .history_source import exchange_date
from .timing_data import DEFAULT_HOME
from .timing_peer import _source

_EQUITY = ("국내주식", "해외주식")


def _products(db, fsc, day):
    listed = fsc.execute("""SELECT symbol, isin, kr_name FROM etf_daily
                            WHERE trade_date=? AND mic='XKRX' AND currency='KRW'""", (day,)).fetchall()
    names = {(r["symbol"], r["isin"]): r["kr_name"] for r in listed}
    symbols = Counter(r["symbol"] for r in listed)
    if not names:
        raise ValueError("국내 ETF 기준일 미확인")
    rows = db.execute("""
        SELECT p.etf_code, p.etf_isin, p.category, b.basket_id, b.status, b.row_count,
               b.review_reason, b.captured_at, b.effective_date, r.result, a.etf_mic, a.etf_has_price
        FROM products p LEFT JOIN baskets b ON b.etf_code=p.etf_code AND b.request_date=?
        LEFT JOIN basket_identifiers a ON a.basket_id=b.basket_id
        LEFT JOIN rechecks r ON r.basket_id=b.basket_id""", (day,))
    expected, classified, requests = set(), set(), {}
    for row in rows:
        key = row["etf_code"], row["etf_isin"]
        if row["category"]:
            classified.add(key)
        if row["category"] not in _EQUITY or (key not in names and row["basket_id"] is None):
            continue
        expected.add(key)
        if (symbols[key[0]] != 1 or not names.get(key) or row["etf_mic"] != "XKRX"
                or row["etf_has_price"] != 1 or row["status"] != "requested"
                or row["review_reason"] or row["result"] not in (None, "matched")
                or not row["captured_at"] or row["effective_date"] not in (None, day)):
            continue
        requests[row["basket_id"]] = (row["row_count"], names[key], key[0], row["captured_at"])
    return len(expected), len(names.keys() - classified), requests


def _checked(db, day, requests):
    # Verify counts even for requests with no candidate match. An empty,
    # malformed or truncated basket cannot support a negative observation.
    rows = db.execute("""
        SELECT b.basket_id, count(*) AS n, count(nullif(trim(c.component_code), '')) AS codes,
               count(d.component_id) AS refs
        FROM baskets b JOIN products p USING(etf_code)
        JOIN basket_items i USING(basket_id) LEFT JOIN components c USING(component_id)
        LEFT JOIN component_identifiers d ON d.request_date=b.request_date AND d.component_id=i.component_id
        WHERE b.request_date=? AND p.category IN (?,?) GROUP BY b.basket_id""", (day, *_EQUITY))
    return {r["basket_id"]: requests[r["basket_id"]] for r in rows
            if r["basket_id"] in requests and r["n"] == r["codes"] == r["refs"] == requests[r["basket_id"]][0]}


def _direct(row, isin):
    """Require the source code and the same-day US listing to identify one line."""
    if (row["component_code"] != isin or row["isin"] != isin or row["match_status"] != "matched_us"
            or row["us_lookup_ok"] != 1 or row["us_action_bounded"] != 1
            or row["ticker_check"] not in ("exact", "us_suffix", "missing")
            or not row["reference_symbol"] or not row["mic"] or not row["cusip"]
            or (isin.startswith("US") and row["cusip"] != isin[2:11])):
        return False
    for k in ("quantity", "valuation", "weight_pct"):
        v = row[k]
        if type(v) not in (float, int) or not isfinite(v) or v <= 0:
            return False
    return row["weight_pct"] <= 100


def _matches(db, day, ids, checked):
    # Restrict by date before expanding the item table. Keep conflicting raw
    # and reference identifiers for review on *both* sides of the conflict.
    rows = db.execute("""
        SELECT b.basket_id, c.component_code, c.component_name, i.quantity, i.valuation,
               i.weight_pct, d.isin, d.match_status, d.ticker_check, d.reference_symbol,
               d.mic, d.cusip, d.us_lookup_ok, d.us_action_bounded
        FROM baskets b JOIN products p USING(etf_code)
        JOIN basket_items i USING(basket_id) JOIN components c USING(component_id)
        LEFT JOIN component_identifiers d ON d.request_date=b.request_date AND d.component_id=i.component_id
        WHERE b.request_date=? AND p.category IN (?,?)
          AND (c.component_code IN (SELECT value FROM json_each(?4))
               OR d.isin IN (SELECT value FROM json_each(?4)))""", (day, *_EQUITY, json.dumps(list(ids))))
    lines = defaultdict(list)
    for row in rows:
        if row["basket_id"] in checked:
            for isin in {row["component_code"], row["isin"]}.intersection(ids):
                lines[isin, row["basket_id"]].append(row)
    matches, names, pending = defaultdict(list), defaultdict(set), Counter()
    for (isin, basket_id), group in lines.items():
        if len(group) != 1 or not _direct(group[0], isin):
            pending[isin] += 1
            continue
        _, name, symbol, _ = checked[basket_id]
        row = group[0]
        matches[isin].append(dict(name=name, symbol=symbol, weight_pct=row["weight_pct"]))
        for label in (row["component_name"] or "").split("/"):
            if re.search("[가-힣]", label):
                names[isin].add(label.strip())
                break
    return matches, names, pending


def analyze(isins, as_of, home=None):
    """Compare US-listed candidates with domestic equity ETF creation baskets.

    Counts cover distinct funds with a positive direct line. Percent weights
    are as reported. A partial count is a lower bound. 'not_found' is scoped
    to the classified requests, excluding unknown categories and indirect rows.
    """
    day = exchange_date(as_of)
    ids = dict.fromkeys(isins)
    if any(not isinstance(i, str) or not re.fullmatch("[A-Z]{2}[A-Z0-9]{9}[0-9]", i) for i in ids):
        raise ValueError("종목 ISIN을 확인하세요.")
    stocks = {i: dict(count=None, status="unavailable", examples=[], pending=0, name_kr="") for i in ids}
    result = dict(date=day, total=0, checked=0, unresolved=0, unclassified=0, sources=[],
                  reason="", captured_through="", catalog_date="", stocks=stocks)
    if not ids:
        return result
    root = Path(home if home is not None else os.environ.get("TUNA_FARM_DELIVERY") or DEFAULT_HOME)
    sources = set()
    try:
        with (_source(root, f"KR_ETFs_FunETF_constituents_{day[:4]}-*.sqlite", sources) as db,
              _source(root, "KR_ETFs_FSC_NAV_*.sqlite", sources) as fsc):
            meta = dict(db.execute("SELECT key, value FROM metadata"))
            if (meta.get("source") != "FunETF" or meta.get("identifier_schema") != "2"
                    or not meta["plan_start"] <= day <= meta["plan_end"]):
                raise ValueError("구성 자료 미확인")
            catalog_date = exchange_date(meta["universe_snapshot"][:10])
            total, unknown, requests = _products(db, fsc, day)
            checked = _checked(db, day, requests)
            hits, names, pending = _matches(db, day, ids, checked)
    except (ValueError, OSError, sqlite3.Error, KeyError, TypeError):
        result["reason"] = "같은 날짜의 국내 ETF 구성 자료와 식별자를 확인할 수 없습니다."
        return result
    result.update(total=total, checked=len(checked), unresolved=total-len(checked), unclassified=unknown,
                  catalog_date=catalog_date, sources=sorted(sources),
                  captured_through=max((v[3] for v in checked.values()), default=""))
    if not checked:
        result["reason"] = "대조할 수 있는 주식형 ETF 설정 바스켓이 없습니다."
        return result
    for isin, item in stocks.items():
        examples = sorted(hits[isin], key=lambda x: (-x["weight_pct"], x["symbol"]))
        partial = pending[isin] or result["unresolved"]
        item.update(status="partial" if partial else "matched" if examples else "not_found",
                    count=None if partial and not examples else len(examples),
                    examples=examples[:3], pending=pending[isin],
                    name_kr=next(iter(names[isin])) if len(names[isin]) == 1 else "")
    return result
