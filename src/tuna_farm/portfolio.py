"""Point-in-time, long-only portfolio comparison for passive and active ETFs."""

from collections import defaultdict
from datetime import datetime
from fractions import Fraction
from re import fullmatch


def _text(record, field):
    value = record.get(field)
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"{field} must be a non-empty, trimmed string")
    return value


def _time(data, field):
    value = _text(data, field)
    stamp = datetime.fromisoformat(value)
    if "T" not in value or stamp.utcoffset() is None:
        raise ValueError(f"{field} requires an ISO timestamp with a UTC offset")
    return stamp


def _weight(row, field):
    value = row.get(field)
    if type(value) not in (int, float) or not 0 <= value <= 1:
        raise ValueError(f"{row['security_id']}: explicit {field} in [0, 1] required")
    # Compare decimal inputs exactly so grouped ties and tiny tilts are reproducible.
    return Fraction(str(value))


def _groups(totals, field):
    return [
        {field: key, "fund_weight": float(fund), "benchmark_weight": float(benchmark),
         "active_weight": float(fund - benchmark)}
        for key, (fund, benchmark) in sorted(totals.items(), key=lambda item: (-item[1][0], item[0]))
    ]


def analyze_portfolio(data: dict, as_of: datetime, strategy: str) -> dict:
    """Compare security weights across an explicit union, including confirmed zeroes.

    Passive differences measure drift. Active differences measure tilts and can
    carry a manager's rationale. A target is a separate, optional active scenario.
    All weights and ratios are fractions of the full portfolio, including cash.
    """
    if not isinstance(data, dict) or strategy not in ("passive", "active"):
        raise ValueError("expected a portfolio object and a passive or active strategy")
    if not isinstance(as_of, datetime) or as_of.utcoffset() is None:
        raise ValueError("as_of requires a time-zone-aware datetime")
    if not _time(data, "observed_at") <= _time(data, "available_at") <= as_of:
        raise ValueError("expected observed_at <= available_at <= as_of")
    if not fullmatch(r"[A-Z]{3}", _text(data, "currency")):
        raise ValueError("expected a three-letter reporting currency")
    metadata = {key: _text(data, key) for key in
                ("currency", "benchmark_id", "source_ref", "observed_at", "available_at")}
    inputs = data.get("rows")
    if not isinstance(inputs, list) or not inputs or not all(isinstance(r, dict) for r in inputs):
        raise ValueError("expected a non-empty list of portfolio rows")
    has_target = any("target_weight" in r for r in inputs)
    if has_target and strategy != "active":
        raise ValueError("target_weight is only supported for active portfolios")

    totals = {"fund_weight": 0, "benchmark_weight": 0}
    if has_target:
        totals["target_weight"] = 0
    fields = {"security_id", "name", "issuer_id", "sector", "is_cash", "rationale", *totals}
    rows, warnings, seen = [], [], set()
    sector_totals = defaultdict(lambda: [0, 0])
    issuer_totals = defaultdict(lambda: [0, 0])
    distance = overlap = target_distance = 0
    cash = benchmark_cash = 0
    for row in inputs:
        sid = _text(row, "security_id")
        if sid in seen:
            raise ValueError(f"duplicate security_id: {sid}")
        seen.add(sid)
        if row.keys() - fields:
            raise ValueError(f"{sid}: unexpected portfolio row fields")
        for field in ("name", "issuer_id", "sector"):
            _text(row, field)
        if not isinstance(row.get("is_cash"), bool):
            raise ValueError(f"{sid}: explicit is_cash boolean required")
        if not isinstance(row.get("rationale", ""), str):
            raise ValueError(f"{sid}: rationale must be text")

        weights = {field: _weight(row, field) for field in totals}
        for field, value in weights.items():
            totals[field] += value
        fund, benchmark = weights["fund_weight"], weights["benchmark_weight"]
        sector_totals[row["sector"]][0] += fund
        sector_totals[row["sector"]][1] += benchmark
        if row["is_cash"]:
            cash += fund
            benchmark_cash += benchmark
        else:
            issuer_totals[row["issuer_id"]][0] += fund
            issuer_totals[row["issuer_id"]][1] += benchmark
        active = fund - benchmark
        gap = weights["target_weight"] - fund if has_target else None
        if strategy == "active" and (active or gap) and not row.get("rationale", "").strip():
            warnings.append(f"{sid}: active position or proposed change lacks a rationale")
        distance += abs(active)
        overlap += min(fund, benchmark)
        if has_target:
            target_distance += abs(gap)
        rows.append({**row, "active_weight": float(active),
                     "target_gap": float(gap) if has_target else None})

    if not any(row["is_cash"] for row in rows):
        raise ValueError("explicit cash row required, including zero cash")
    for field, total in totals.items():
        if abs(total - 1) > Fraction(1, 10**9):
            raise ValueError(f"{field} must sum to one including cash, received {float(total)}")

    issuers = _groups(issuer_totals, "issuer_id")
    top = issuers[0] if issuers and issuers[0]["fund_weight"] else None
    summary = {
        "active_share": float(distance / 2), "overlap": float(overlap),
        "top_issuer_id": top["issuer_id"] if top else None,
        "top_issuer_weight": top["fund_weight"] if top else None,
        "cash_weight": float(cash), "benchmark_cash_weight": float(benchmark_cash),
        "holding_count": sum(not r["is_cash"] and r["fund_weight"] > 0 for r in rows),
        "target_turnover": float(target_distance / 2) if has_target else None,
    }
    return {**metadata, "strategy": strategy, "rows": rows, "summary": summary,
            "sectors": _groups(sector_totals, "sector"), "issuers": issuers, "warnings": warnings}
