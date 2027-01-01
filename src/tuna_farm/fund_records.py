"""Validate versioned, official ACE desk records independently of the public creation basket."""

import json
from datetime import timedelta, timezone
from fractions import Fraction
from itertools import pairwise
from math import isclose

from .analysis import _tracking, identity, instant, number
from .attribution import attribute
from .portfolio import analyze_portfolio

_KST = timezone(timedelta(hours=9))
_IDENTIFIERS = {"fund_id", "isin", "strategy", "currency", "benchmark_id", "snapshot_date"}
_PROVENANCE = {"source_ref", "version", "observed_at", "available_at", "effective_at"}
_SECTIONS = {
    "holdings": {"net_assets", "shares_outstanding", "rows"},
    "cash": {"amount"},
    "benchmark": {"rows"},
    "manager": {"rows"},
    "tracking": {"basis", "frequency", "periods_per_year", "calendar", "rows"},
    "attribution": {"start_at", "end_at", "basis", "no_distributions", "rows"},
}


def _fields(record, fields):
    if not isinstance(record, dict) or record.keys() != fields:
        raise ValueError("missing or unexpected fields in fund records")


def _text(row, field):
    value = row.get(field)
    if not isinstance(value, str) or not value or value.strip() != value or not value.isprintable():
        raise ValueError(f"invalid {field}")
    return value


def _index(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("expected a nonempty list of records")
    result = {}
    seen = set()
    for row in rows:
        sid = _text(row, "security_id")
        if sid.casefold() in seen or (sid.casefold() == "cash" and sid != "CASH"):
            raise ValueError("duplicate or ambiguous security ID")
        seen.add(sid.casefold())
        result[sid] = row
    return result


def _amount(value):
    return Fraction(str(number(value, 0)))


def _positive(value):
    amount = _amount(value)
    if not amount:
        raise ValueError("a strictly positive amount is required")
    return amount


def _source(role, section, day, cutoff):
    _fields(section, _PROVENANCE | _SECTIONS[role])
    for key in ("source_ref", "version"):
        identity(section[key])
    effective, observed, available = (instant(section[k]) for k in ("effective_at", "observed_at", "available_at"))
    if not observed <= available <= cutoff or effective > cutoff:
        raise ValueError(f"{role} timing or availability mismatch")
    if effective.astimezone(_KST).date().isoformat() != day or observed != effective:
        raise ValueError(f"{role} requires the effective valuation on the snapshot date")
    return {"role": role, **{k: section[k] for k in _PROVENANCE}}


def _portfolio(base, records, result, cutoff, nav):
    issues = result["issues"]
    holdings, benchmark = {}, {}
    if "cash" in records:
        result["cash"] = number(records["cash"]["amount"], 0)
    else:
        issues.append("Official cash balance missing, including any confirmed zero.")
    if "holdings" in records:
        h = records["holdings"]
        assets, units = _positive(h["net_assets"]), _positive(h["shares_outstanding"])
        if units.denominator != 1 or units * _positive(nav[base["snapshot_date"]]) != assets:
            raise ValueError("net assets do not reconcile with shares outstanding at reported NAV")
        result.update(net_assets=h["net_assets"], shares_outstanding=h["shares_outstanding"])
        total = Fraction()
        for sid, row in _index(h["rows"]).items():
            _fields(row, {"security_id", "name", "issuer_id", "sector", "market_value"})
            if sid == "CASH":
                raise ValueError("provide cash separately from securities")
            for field in ("issuer_id", "sector", "name"):
                _text(row, field)
            value = _amount(row["market_value"])
            total += value
            holdings[sid] = {**row, "fund_weight": float(value / assets)}
        result["holdings"] = list(holdings.values())
        if "cash" in records:
            cash = _amount(result["cash"])
            total += cash
            holdings["CASH"] = {"name": "Cash", "security_id": "CASH", "issuer_id": "CASH",
                                "sector": "Cash", "fund_weight": float(cash / assets)}
        if total > assets:
            raise ValueError("reported assets exceed net assets")
        result["missing_fund_weight"] = float((assets - total) / assets)
        if total < assets:
            issues.append("Unreconciled fund value. Do not assign the residual to cash.")
    else:
        issues.append("Official holdings and net assets missing.")
    if "benchmark" in records:
        benchmark = _index(records["benchmark"]["rows"])
        total = Fraction()
        for row in benchmark.values():
            _fields(row, {"security_id", "benchmark_weight"})
            total += _amount(row["benchmark_weight"])
        if total > 1:
            raise ValueError("effective benchmark weights exceed one")
        result["benchmark"] = [dict(row) for row in benchmark.values()]
        result["missing_benchmark_weight"] = float(1 - total)
        if total < 1 or "CASH" not in benchmark:
            issues.append("Incomplete benchmark coverage or missing explicit benchmark cash.")
    else:
        issues.append("Effective benchmark weights missing.")
    mismatched = holdings.keys() ^ benchmark.keys()
    result["unresolved_ids"] = sorted(mismatched)
    if mismatched and holdings and benchmark:
        issues.append("Unmatched securities require explicit verified zeros on both sides.")
    manager = _index(records["manager"]["rows"]) if "manager" in records else {}
    result["manager"] = [dict(row) for row in manager.values()]
    targets = any("target_weight" in row for row in manager.values())
    for sid, row in manager.items():
        _fields(row, {"security_id", "rationale", "target_weight"} if targets else {"security_id", "rationale"})
        _text(row, "rationale")
        if targets:
            number(row["target_weight"], 0, 1)
        if base["strategy"] == "passive":
            result["sampling"].append({"security_id": sid, "reason": row["rationale"]})
    if targets and (base["strategy"] != "active" or sum(_amount(r["target_weight"]) for r in manager.values()) != 1):
        raise ValueError("requires an active mandate and a complete target totaling one")
    if not (holdings and benchmark and "CASH" in holdings and not mismatched
            and result["missing_fund_weight"] == result["missing_benchmark_weight"] == 0):
        return
    if manager.keys() - holdings.keys() or (targets and manager.keys() != holdings.keys()):
        raise ValueError("manager rows do not match the explicit security union")
    rows = []
    for sid, row in holdings.items():
        fields = {k: v for k, v in row.items() if k != "market_value"}
        rows.append({**fields, **manager.get(sid, {}), "is_cash": sid == "CASH",
                     "benchmark_weight": benchmark[sid]["benchmark_weight"]})
    sources = [r for r in result["sources"] if r["role"] in {"holdings", "cash", "benchmark", "manager"}]
    data = {"currency": base["currency"], "benchmark_id": base["benchmark_id"],
            "source_ref": "+".join(s["source_ref"] + "@" + s["version"] for s in sources),
            "observed_at": records["holdings"]["observed_at"],
            "available_at": max((s["available_at"] for s in sources), key=instant), "rows": rows}
    positions = analyze_portfolio(data, cutoff, base["strategy"])
    result["positions"] = positions
    issues.extend(positions["warnings"])
    if base["strategy"] == "passive":
        drift = [r["security_id"] for r in positions["rows"] if r["active_weight"] and r["security_id"] not in manager]
        result["unexplained_drift_ids"] = drift
        if drift:
            issues.append("Some passive differences have no documented sampling explanation.")


def _returns(base, section, cutoff, nav):
    # The three pilot mandates use a KRW-converted price index. Require a
    # separately supplied price series. Record dates do not establish ex-dates.
    if section["basis"] != "price" or section["frequency"] != "daily":
        raise ValueError("expected daily KRW price returns on the mandated benchmark")
    # Bound frequency only. The actual annualization convention comes from the supplied mandate.
    number(section["periods_per_year"], 2, 366)
    valuation_time = instant(section["effective_at"]).astimezone(_KST).time()
    calendar, rows = section["calendar"], section["rows"]
    if not isinstance(calendar, list) or not isinstance(rows, list) or not rows or len(calendar) != len(rows) + 1:
        raise ValueError("one return pair required for each calendar interval")
    days = []
    for mark in calendar:
        _fields(mark, {"at", "benchmark_level"})
        stamp = instant(mark["at"]).astimezone(_KST)
        if stamp.time() != valuation_time:
            raise ValueError("this reader requires one consistent daily KST valuation time")
        day = stamp.date().isoformat()
        if day not in nav or (days and day <= days[-1]):
            raise ValueError("missing NAV or invalid valuation calendar")
        _positive(mark["benchmark_level"])
        days.append(day)
    if instant(calendar[-1]["at"]) != instant(section["effective_at"]) or days != sorted(t for t in nav if t >= days[0]):
        raise ValueError("calendar must include all NAV dates through the snapshot")
    fund, index = [], []
    for i, ((start, end), row) in enumerate(zip(pairwise(calendar), rows, strict=True)):
        _fields(row, {"start_at", "end_at", "split_ratio", "distribution", "nav_return", "benchmark_return"})
        if instant(row["start_at"]) != instant(start["at"]) or instant(row["end_at"]) != instant(end["at"]):
            raise ValueError("misaligned daily returns")
        _amount(row["distribution"])
        ratio = _positive(row["split_ratio"])
        expected_nav = _positive(nav[days[i + 1]]) * ratio / _positive(nav[days[i]]) - 1
        expected_index = _positive(end["benchmark_level"]) / _positive(start["benchmark_level"]) - 1
        for series, key, computed in ((fund, "nav_return", expected_nav), (index, "benchmark_return", expected_index)):
            value = number(row[key], -1)
            if not isclose(value, float(computed), abs_tol=1e-12, rel_tol=0):
                raise ValueError("reported price return does not reconcile to NAV, splits or index levels")
            series.append({"return": value, "start_at": start["at"], "end_at": end["at"],
                           "available_at": section["available_at"]})
    return _tracking({**section, "nav_returns": fund, "index_returns": index}, cutoff)


def review_records(base: dict, records: dict | None) -> dict:
    """Return independent results for available inputs, rejecting contradictory submissions."""
    result = {"holdings": [], "benchmark": [], "manager": [], "actions": [],
              "cash": None, "net_assets": None, "shares_outstanding": None,
              "positions": None, "tracking": None, "attribution": None, "issues": [], "sources": [],
              "missing_fund_weight": None, "missing_benchmark_weight": None, "unresolved_ids": [],
              "sampling": [], "unexplained_drift_ids": []}
    try:
        cutoff = instant(base["as_of"])
        if records is None or records == {}:
            records = {}
        else:
            if (records.get("schema") != "fund-records-v1" or records.keys() - _IDENTIFIERS - _SECTIONS.keys() - {"schema"}
                    or any(records[key] != base[key] for key in _IDENTIFIERS)):
                raise ValueError("incorrect fund, share class, mandate, currency, benchmark, date or schema")
        sources = [_source(key, records[key], base["snapshot_date"], cutoff) for key in _SECTIONS if key in records]
        if len({instant(s["effective_at"]) for s in sources}) > 1:
            raise ValueError("records have different effective valuation times")
        result["sources"] = sources
        nav = {r["date"]: r["nav"] for r in base["nav"]}
        if len(nav) != len(base["nav"]):
            raise ValueError("duplicate NAV date")
        _portfolio(base, records, result, cutoff, nav)
        if "tracking" in records:
            result["tracking"] = _returns(base, records["tracking"], cutoff, nav)
            result["actions"] = [
                {k: r[k] for k in ("end_at", "distribution", "split_ratio")}
                for r in records["tracking"]["rows"] if r["distribution"] or r["split_ratio"] != 1
            ]
            if any(r["distribution"] for r in result["actions"]):
                result["issues"].append("Price returns exclude reinvestment of documented distributions.")
            if result["tracking"]["count"] < 2:
                result["issues"].append("Annualized risk requires at least two aligned intervals.")
        else:
            result["issues"].append("Aligned NAV and benchmark returns missing.")
        if "attribution" in records:
            _index(records["attribution"]["rows"])
        if "attribution" in records and result["tracking"]:
            src, tracking = records["attribution"], result["tracking"]
            if type(src["no_distributions"]) is not bool:
                raise ValueError("attribution needs explicit distribution status")
            if (src["basis"] != tracking["basis"] or instant(src["start_at"]) != instant(tracking["start_at"])
                    or instant(src["end_at"]) != instant(tracking["end_at"])):
                raise ValueError("attribution period or basis mismatch")
            if src["no_distributions"] is True and all(r["distribution"] == 0 for r in records["tracking"]["rows"]):
                result["attribution"] = attribute({**src, "benchmark_id": base["benchmark_id"],
                                                   "currency": base["currency"], "nav_return": tracking["nav_return"],
                                                   "benchmark_return": tracking["index_return"]}, cutoff)
                result["issues"].extend(result["attribution"]["warnings"])
        if result["attribution"] is None:
            result["issues"].append("Attribution needs aligned starting weights and compatible security returns.")
        json.dumps(result, allow_nan=False)
        return result
    except (TypeError, AttributeError, KeyError, ArithmeticError) as exc:
        raise ValueError("invalid or incomplete fund record") from exc
