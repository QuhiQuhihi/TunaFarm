"""Retrospective changes in listed ETF units, valued at Korean FSC NAV in KRW."""

import os
import re
import sqlite3
from bisect import bisect_right
from calendar import monthrange
from contextlib import closing, contextmanager
from datetime import date
from decimal import Decimal
from math import isfinite
from pathlib import Path

from .history_source import _fingerprint, exchange_date
from .timing_data import DEFAULT_HOME


def _stamp(path):
    try:
        return _fingerprint(path)
    except ValueError as exc:
        raise ValueError("갱신 중인 국내 시세는 조회할 수 없습니다.") from exc


@contextmanager
def _source(root, pattern, sources):
    files = list(root.glob(pattern))
    if len(files) != 1 or not files[0].is_file() or files[0].is_symlink():
        raise ValueError("delivery 폴더에서 해당 국내 자료를 한 개만 선택할 수 있어야 합니다.")
    path = files[0].resolve(strict=True)
    stamp = _stamp(path)
    sources.add(path.name)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.row_factory = sqlite3.Row
        yield db
    if stamp != _stamp(path):
        raise ValueError("국내 시세를 읽는 중 자료가 변경됐습니다.")


def _basket(root, symbol, isin, end, sources):
    # Keep requested rows (including cash, derivatives, etc.) distinct from actual holdings.
    with _source(root, f"KR_ETFs_FunETF_constituents_{end[:4]}-*.sqlite", sources) as db:
        product = db.execute("SELECT etf_isin,category FROM products WHERE etf_code=?", (symbol,)).fetchone()
        if not product or product["etf_isin"] != isin:
            raise ValueError("FunETF와 금융위 종목 식별자가 일치하지 않습니다.")
        if product["category"] not in ("국내주식", "해외주식"):
            raise ValueError("국내·해외 주식형 ETF 분류를 확인하세요.")
        row = db.execute("""SELECT basket_id, status, row_count, review_reason FROM baskets
                            WHERE etf_code=? AND request_date=?""", (symbol, end)).fetchone()
        if not row:
            return dict(status="missing", requested=None, components=None)
        count = db.execute("SELECT count(*) FROM basket_items WHERE basket_id=?", (row["basket_id"],)).fetchone()[0]
        status = row["status"]
        if (row["review_reason"] or (status == "requested" and (not count or count != row["row_count"]))
                or (status != "requested" and (count or status not in ("empty", "missing")))):
            status = "review"
        return dict(status=status, requested=end, components=count if status == "requested" else None)


def _month(days, anchor):
    end_pos = bisect_right(days, anchor)
    if not end_pos or anchor > days[-1]:
        raise ValueError("금융위 시세 기간 밖입니다.")
    end = date.fromisoformat(days[end_pos - 1])
    year, month = divmod(end.year * 12 + end.month - 2, 12)
    previous = date(year, month+1, min(end.day, monthrange(year, month+1)[1]))
    start_pos = bisect_right(days, previous.isoformat()) - 1
    if start_pos < 0:
        raise ValueError("한 달 전 기초 좌수를 확인할 수 없습니다.")
    return days[start_pos:end_pos]


def _estimate(nav, kr, symbol, isin, days, issues):
    bounds = symbol, days[0], days[-1]
    quotes = list(nav.execute("""
        SELECT q.trade_date, q.isin, q.mic, q.currency, q.listed_shares, q.nav, q.net_assets,
               n.nav_status, k.krx_nav, k.krx_net_assets
        FROM etf_daily q
        LEFT JOIN nav_checks n USING(isin,trade_date)
        LEFT JOIN krx_nav_differences k USING(isin,trade_date)
        WHERE q.symbol=? AND q.trade_date BETWEEN ? AND ? ORDER BY q.trade_date""", bounds))
    reference = list(kr.execute("""
        SELECT trade_date, listing_id, isin, mic, currency, asset_type, listed_shares, split_ratio
        FROM kr_prices WHERE symbol=? AND trade_date BETWEEN ? AND ? ORDER BY trade_date""", bounds))
    if any([r["trade_date"] for r in rows] != days for rows in (quotes, reference)):
        raise ValueError("금융위 또는 국내 시세에 빠지거나 중복된 거래일이 있습니다.")
    if len({r["listing_id"] for r in reference}) != 1 or kr.execute("""
            SELECT 1 FROM ca_events WHERE (old_isin=? OR new_isin=?) AND action_type<>'cash'
            AND event_date BETWEEN ? AND ? LIMIT 1""", (isin, isin, *bounds[1:])).fetchone():
        raise ValueError("해당 기간의 기업행사 또는 상장 구간 변경을 확인하세요.")
    if nav.execute("SELECT 1 FROM source_anomalies WHERE symbol=? AND trade_date BETWEEN ? AND ? LIMIT 1",
                   bounds).fetchone():
        raise ValueError("금융위 원자료 이상 항목을 확인하세요.")
    total, prev = Decimal(0), None
    for q, r in zip(quotes, reference, strict=True):
        units, value = q["listed_shares"], q["nav"]
        if (r["asset_type"] != "ETF" or r["split_ratio"] not in (None, 1)
                or any(x["isin"] != isin or x["mic"] != "XKRX" or x["currency"] != "KRW" for x in (q, r))
                or type(units) is not int or units <= 0 or units != r["listed_shares"]):
            raise ValueError("국내 시세와 종목·좌수·분할 내역을 대조하세요.")
        if (not value or not isfinite(value) or value <= 0 or not q["net_assets"] or q["net_assets"] < 0
                or q["nav_status"] == "DIFFERENT"):
            raise ValueError("금융위 기준가와 순자산 또는 FunETF 기준가 차이를 확인하세요.")
        if q["krx_nav"] is not None:
            if q["krx_net_assets"] != 0:
                raise ValueError("거래소와 금융위의 기준가가 다릅니다.")
            issues.add(f"{q['trade_date']} 거래소 순자산이 0으로 기록돼 금융위 기준가를 사용했습니다.")
        if prev is not None:
            total += (units - prev) * Decimal(str(value))
        prev = units
    return float(total)


def read_peer(symbol, dates, home=None):
    """For each US anchor, use the latest Korean observation on or before it.

    The estimate excludes the starting balance. Daily share changes may appear on
    a different date than the actual subscription. No initial AUM or price effect
    is counted, and no future NAV is substituted for a gap.
    """
    if not isinstance(symbol, str) or not re.fullmatch("[0-9A-Z]{6}", symbol):
        raise ValueError("경쟁 ETF 단축코드 여섯 자리를 입력하세요.")
    if not isinstance(dates, (list, tuple)) or not 1 <= len(dates) <= 3:
        raise ValueError("시장 진단 기준일을 확인하세요.")
    try:
        anchors = [exchange_date(x) for x in dates]
    except ValueError as exc:
        raise ValueError("시장 진단 기준일을 확인하세요.") from exc
    root = Path(home if home is not None else os.environ.get("TUNA_FARM_DELIVERY") or DEFAULT_HOME)
    sources, issues, points = set(), set(), []
    name, isin = "", None
    try:
        with (_source(root, "KR_ETFs_FSC_NAV_*.sqlite", sources) as nav,
              _source(root, "KR_stocks_ETFs_ISIN_MIC_CA_*.sqlite", sources) as kr):
            sessions = [exchange_date(r[0]) for r in nav.execute("SELECT trade_date FROM daily_checks ORDER BY 1")]
            if not sessions or len(set(sessions)) != len(sessions):
                raise ValueError("금융위 거래일 목록을 확인하세요.")
            for anchor in anchors:
                item = dict(anchor=anchor, date=anchor, start=None, flow=None, reason="",
                            requested=None, status="missing", components=None)
                points.append(item)
                try:
                    days = _month(sessions, anchor)
                    item.update(date=days[-1], start=days[0])
                    row = nav.execute("SELECT kr_name, isin FROM etf_daily WHERE symbol=? AND trade_date=?",
                                      (symbol, days[-1])).fetchone()
                    if not row:
                        raise ValueError("금융위 자료에 해당 일자와 단축코드가 없습니다.")
                    if isin and isin != row["isin"]:
                        raise ValueError("단축코드에 대응하는 ISIN이 바뀌었습니다.")
                    name, isin = row["kr_name"], row["isin"]
                    item.update(_basket(root, symbol, isin, days[-1], sources))
                    item["flow"] = _estimate(nav, kr, symbol, isin, days, issues)
                except ValueError as exc:
                    item["reason"] = str(exc)
    except (sqlite3.Error, OSError, TypeError) as exc:
        raise ValueError("국내 ETF의 금융위·한국 시세·FunETF 자료를 확인하세요.") from exc
    if any(item["flow"] is not None for item in points):
        issues.add("금융위 시세는 다음 영업일 이후 공개됩니다. 과거 순유입 추정치는 사후 확인 자료입니다.")
    return dict(name=name, symbol=symbol, points=points, issues=sorted(issues), sources=sorted(sources))
