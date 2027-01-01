"""Retrospective equity risk at disclosed creation-basket weights. No position imputation."""

import sqlite3
from contextlib import closing
from functools import lru_cache
from itertools import pairwise
from math import fsum, isclose, isfinite, sqrt
from pathlib import Path
from threading import Lock

from .history import _accepted_report, _actions, _dates, _review, _state
from .history_source import COVERED, _fingerprint, exchange_date, snapshot
from .history_window import _observation

WINDOWS = (10, 20, 60, 120)
_LOCK = Lock()
_ANNUAL_PCT = 100 * sqrt(252)
# The issuer's preferred-share code and four ISINs differ from exchange tickers.
# Require exact issuer names, local classes, venues and security names for these exceptions.
_ALIASES = {
    "005931": ("삼성전자우", "005935.XKRX", "Preferred", "Samsung Electronics - PRF PERPETUAL KRW 5000"),
    "CA15101Q2071": ("Celestica Inc", "CLS.XNYS", "Stock", "Celestica, Inc. - Ordinary Shares (Subordinate Voting)"),
    "US95040Q1040": ("WELLTOWER INC", "WELL.XNYS", "Stock", "Welltower Inc."),
    "US29444U7000": ("EQUINIX", "EQIX.XNAS", "Stock", "Equinix Inc"),
    "US9229087369": ("Vanguard Morningstar Growth ETF", "VUG.ARCX", "ETF",
                     "Vanguard Index Funds - Vanguard Morningstar Growth ETF"),
}


def _listing(db, day, code, name, row):
    if code == "010010" and name == "원화현금":
        row.update(asset_type="Cash", currency="KRW", issue="원화 현금 · 주가 위험 제외")
        return
    if code in ("A11710", "A50710"):
        row.update(asset_type="Future", currency="KRW", issue="선물 · 계약별 시세와 증거금 확인 필요")
        return
    if code.endswith(" JP"):
        row.update(currency="JPY", asset_type="Stock", issue="일본 시세 미등록")
        return
    alias = _ALIASES.get(code)
    if alias:
        symbol, country = alias[1].split(".")[0], "KR" if code == "005931" else "US"
    elif code.isascii() and len(code) == 6 and code.isdigit():
        symbol, country = code, "KR"
    elif code.endswith(" US"):
        symbol, country = code[:-3], "US"
    else:
        return
    row["currency"] = "KRW" if country == "KR" else "USD"
    matches = list(db.execute("""
        SELECT * FROM listings WHERE symbol=? AND country=? AND ? BETWEEN range_start AND range_end
    """, (symbol, country, day)))
    if len(matches) != 1:
        return
    item = dict(matches[0])
    if (item["currency"] != row["currency"] or item["identifier"] != f'{symbol}.{item["mic"]}'
            or item["identity"] not in ("matched", "KRX", "exchange_match", "confirmed_rename", "latest_metadata")
            or item["asset_type"] not in ("Stock", "DR", "Preferred", "ETF")
            or (alias and alias != (name, item["identifier"], item["asset_type"], item.get("name")))):
        return
    row.update({k: item[k] for k in ("listing_id", "identifier", "asset_type")})
    return item


def _split_history(db, item, day, row):
    """A null split date is evidence of no reported split only since split_from."""
    table = item["asset_type"].lower()
    try:
        status = db.execute(f"""
            SELECT result, start_date FROM {table}_event_coverage
            WHERE listing_id=? AND event_family='split' AND ? BETWEEN start_date AND end_date
        """, (item["listing_id"], day)).fetchone()
        row["last_split"] = db.execute(f"""
            SELECT max(ex_date) FROM {table}_splits WHERE listing_id=? AND ex_date<=?
        """, (item["listing_id"], day)).fetchone()[0]
        if status and status[0] in COVERED["split"]:
            row["split_from"] = max(status[1], item["range_start"])
    except sqlite3.OperationalError:
        # Some older releases lack the extra DR and preferred-share event tables.
        pass


def _quotes(db, item, days, window):
    if item["asset_type"] in ("Stock", "ETF"):
        result = _review(db, item, days, window)
        return result["observations"], result["split_covered"] and not any("cash" in s for s in result["issues"])
    # DRs and preferred shares have their own event tables outside the main ETF/stock screen.
    lid = item["listing_id"]
    observations = [_observation(dict(r)) for r in db.execute("""
        SELECT * FROM prices WHERE listing_id=? AND trade_date BETWEEN ? AND ? ORDER BY trade_date
    """, (lid, max(days[0], item["range_start"]), days[-1]))]
    try:
        _, covered, _, issues = _actions(db, item["asset_type"].lower(), lid, days, item["currency"])
    except sqlite3.OperationalError:
        return observations, False
    return observations, covered and not issues


def _series(db, item, row, days, window):
    if not days:
        row["issue"] = "기준일 현지 종가 미확인"
        return
    obs, events_ok = _quotes(db, item, days, window)
    if (obs and obs[-1]["trade_date"] == days[-1] and obs[-1]["status"] == "usable"
            and not obs[-1]["flags"] & (8 | 16)):
        row["close"] = obs[-1]["close"]  # Local valuation uses the unadjusted close.
    row["count"] = sum(r["adjusted_close_usable"] and not r["flags"] & (8 | 16) for r in obs)
    if window == 10:
        row["issue"] = "10거래일 관찰용 · 위험 산출 보류"
    elif len(days) != window + 1 or (item["first_date"] and item["first_date"] > days[0]):
        row["issue"] = "상장 구간 시세 부족"
    elif row["count"] != window + 1 or [r["trade_date"] for r in obs] != days:
        row["issue"] = "거래량 0 또는 수정종가·식별 검증 필요"
    elif not events_ok:
        row["issue"] = "분할·배당 이력 확인 필요"
    else:
        row["issue"] = ""
        # All-adjusted prices already include distributions and splits.
        return {r["trade_date"]: r["adjusted_close"] for r in obs}


@lru_cache(maxsize=2)
def _verify(path, digest, fingerprint, snapshot_id):
    # Hash a release once across baskets. Every reader checks identity before and after access.
    with snapshot(path, digest) as (_, _, manifest):
        if manifest["snapshot_id"] != snapshot_id:
            raise ValueError("시세 자료 버전 불일치")


@lru_cache(maxsize=48)
def _panel(path, digest, fingerprint, snapshot_id, day, members, window):
    _verify(path, digest, fingerprint, snapshot_id)
    rows, paths, sessions = {}, {}, {}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        for code, name in members:
            row = {"identifier": None, "listing_id": None, "asset_type": None, "currency": None,
                   "close": None, "last_split": None, "split_from": None, "count": 0, "issue": "상장 종목 식별 확인 필요"}
            rows[code] = row
            item = _listing(db, day, code, name, row)
            if not item:
                continue
            _split_history(db, item, day, row)
            country = item["country"]
            if country not in sessions:
                try:
                    sessions[country] = _dates(db, country, day, window)
                except ValueError:
                    sessions[country] = []
            series = _series(db, item, row, sessions[country], window)
            if series:
                paths[code] = series
    ids = [r["listing_id"] for r in rows.values() if r["listing_id"] is not None]
    if len(ids) != len(set(ids)):
        raise ValueError("동일 상장 종목 중복")
    return rows, paths


def _group(rows, paths, *, combined=False, fx=None):
    """Euler decomposition of sample volatility using fixed, unscaled weights."""
    if not paths:
        return None
    dates = set.intersection(*(set(series) for series in paths.values()))
    convert = combined and any(rows[key]["currency"] == "USD" for key in paths)
    if len(dates) < 3:
        return None
    if convert:
        if not fx:
            return None
        end = max(dates)
        dates.intersection_update(fx)
        if end not in dates or any(type(fx[d]) not in (float, int) or not isfinite(fx[d]) or fx[d] <= 0 for d in dates):
            return None
    days = sorted(dates)
    n = len(days) - 1
    if n < 2:
        return None
    exposures = {}
    for key, prices in paths.items():
        row = rows[key]
        levels = [prices[d] * (fx[d] if convert and row["currency"] == "USD" else 1) for d in days]
        returns = [y / x - 1 for x, y in pairwise(levels)]
        mean = fsum(returns) / n
        centered = [r - mean for r in returns]
        if not combined:
            row["volatility"] = _ANNUAL_PCT * sqrt(fsum(x * x for x in centered) / (n - 1))
        exposures[key] = [row["weight"] * r for r in centered]
    portfolio = [fsum(daily) for daily in zip(*exposures.values(), strict=True)]
    sigma = sqrt(fsum(x * x for x in portfolio) / (n - 1))
    if sigma <= 1e-14:
        if not combined:
            for key in paths:
                rows[key]["issue"] = "통화별 변동성 0 · 기여도 산출 불가"
        return None
    prefix = "krw_" if combined else ""
    total = _ANNUAL_PCT * sigma
    components = []
    for key, weighted in exposures.items():
        covariance = fsum(x * y for x, y in zip(weighted, portfolio, strict=True)) / (n - 1)
        component = _ANNUAL_PCT * covariance / sigma
        components.append(component)
        rows[key][prefix + "contribution"] = component
        rows[key][prefix + "share"] = 100 * component / total
    residual = total - fsum(components)
    if not isfinite(total) or not isclose(residual, 0, abs_tol=1e-8):
        raise ValueError("위험 기여도 검산 실패")
    return {"start": days[0], "end": days[-1], "n": n, "count": len(paths),
            "weight": fsum(rows[key]["weight"] for key in paths), "volatility": total, "residual": residual}


def read(home, fund, window=60, *, fx=None):
    """Weights are fractions. Volatilities and shares are percentages, contributions are percentage points.

    Local groups use their own calendars. The optional KRW group intersects eligible closes and
    dated KRW per USD observations before calculating returns, without carrying a value forward.
    """
    if type(window) is not int or window not in WINDOWS:
        raise ValueError("지원하지 않는 위험 분석 기간")
    try:
        if fund["scope"] != "public" or fund["stale"] or fund["history_stale"]:
            raise ValueError("공개 바스켓과 시세 자료를 확인하세요.")
        day = exchange_date(fund["snapshot_date"])
        basket, check = fund["basket"], fund["market_check"]
        members = tuple((r["security_id"], r["name"]) for r in basket)
        weights = {r["security_id"]: r["weight"] for r in basket}
        if (not weights or len(weights) != len(basket) or
                any(type(w) not in (int, float) or not isfinite(w) or not 0 <= w <= 1 for w in weights.values())):
            raise ValueError("공시 항목 중복 또는 비중 오류")
        total = fsum(weights.values())
        if not isclose(total, fund["basket_weight_total"], abs_tol=1e-8):
            raise ValueError("공시 비중 합계 불일치")
        home = Path(home).resolve()
        state = _state(home)
        if not state["current"] or state["current"] != state["last_attempt"]:
            raise ValueError("시세 자료 갱신 실패")
        release = _accepted_report(home, check["audit_id"])["release"]
        if release["snapshot_id"] != check["market_snapshot_id"]:
            raise ValueError("공시와 시세 자료 버전 불일치")
        path = Path(release["source_file"]).resolve()
        with _LOCK:
            before = _fingerprint(path)
            source, paths = _panel(path, release["sha256"], before, release["snapshot_id"], day, members, window)
            if before != _fingerprint(path) or state != _state(home):
                raise ValueError("조회 중 시세 자료 변경")
    except (OSError, sqlite3.Error, KeyError, TypeError, AttributeError) as exc:
        raise ValueError("시세 검증 자료 확인 필요") from exc

    rows = {k: {**v, "weight": weights[k], "volatility": None, "contribution": None, "share": None,
                "krw_contribution": None, "krw_share": None} for k, v in source.items()}
    groups = {}
    for currency in ("KRW", "USD"):
        group = _group(rows, {k: p for k, p in paths.items() if rows[k]["currency"] == currency})
        if group:
            groups[currency] = group
    combined = _group(rows, paths, combined=True, fx=fx)
    covered = fsum(weights[key] for key in paths)
    return {"day": day, "window": window, "rows": rows, "groups": groups, "combined": combined,
            "total_weight": total, "covered_weight": covered, "missing_weight": total - covered}
