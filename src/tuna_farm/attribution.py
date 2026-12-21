"""Single-period arithmetic attribution using long-only starting weights."""

import math
import re
from datetime import datetime
from fractions import Fraction


def _text(row: dict, field: str) -> str:
    value = row.get(field)
    if not isinstance(value, str) or not value or value.strip() != value:
        raise ValueError(f"{field} must be nonempty trimmed text")
    return value


def _time(row: dict, field: str) -> datetime:
    text = _text(row, field)
    stamp = datetime.fromisoformat(text)
    if "T" not in text or stamp.utcoffset() is None:
        raise ValueError(f"{field} requires a timestamp with time zone")
    return stamp


def _number(row: dict, field: str, security: str = "") -> Fraction:
    value = row.get(field)
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError(f"Missing or invalid {field} for {security or 'reported period'}")
    valid = 0 <= value <= 1 if field.endswith("_weight") else value >= -1
    if not valid:
        raise ValueError(f"Missing or invalid {field} for {security or 'reported period'}")
    return Fraction(str(value))


def attribute(data: dict, as_of: datetime) -> dict:
    """Reconcile reported NAV minus benchmark return on a single common basis.

    Each row must explicitly give both starting weights and one aligned total
    return. Coverage is conditional on the supplied union. Never infer a member,
    a cash return or the cause of a residual from the weights.
    """
    if not isinstance(data, dict) or not isinstance(as_of, datetime) or as_of.utcoffset() is None:
        raise ValueError("Expected attribution data and a cutoff with time zone")
    metadata = {k: _text(data, k) for k in ("currency", "benchmark_id", "source_ref", "basis")}
    if not re.fullmatch("[A-Z]{3}", metadata["currency"]):
        raise ValueError("Expected a three-letter reporting currency")
    start, end, available = (_time(data, key) for key in ("start_at", "end_at", "available_at"))
    if not start < end <= available <= as_of:
        raise ValueError("Invalid or unavailable attribution interval")
    nav, benchmark = _number(data, "nav_return"), _number(data, "benchmark_return")
    if not isinstance(data.get("rows"), list) or not data["rows"]:
        raise ValueError("Expected an explicit union of securities including CASH")

    seen = set()
    rows = []
    sectors = {}
    fund_total = benchmark_total = Fraction(0)
    fund_model = benchmark_model = Fraction(0)
    for row in data["rows"]:
        if not isinstance(row, dict):
            raise ValueError("Invalid security row")
        security = _text(row, "security_id")
        if security in seen:
            raise ValueError(f"Duplicate security {security}")
        seen.add(security)
        _text(row, "name")
        sector = _text(row, "sector")
        fund_weight = _number(row, "fund_weight", security)
        benchmark_weight = _number(row, "benchmark_weight", security)
        total_return = _number(row, "total_return", security)
        if row.keys() - {"security_id", "name", "sector", "fund_weight", "benchmark_weight", "total_return"}:
            raise ValueError("Only portfolio-level period, currency and return basis are supported")
        fund_total += fund_weight
        benchmark_total += benchmark_weight
        fund_model += fund_weight * total_return
        benchmark_model += benchmark_weight * total_return
        contribution = (fund_weight - benchmark_weight) * total_return * 10_000
        sectors[sector] = sectors.get(sector, 0) + contribution
        rows.append({**row, "active_contribution_bps": float(contribution)})

    if "CASH" not in seen:
        raise ValueError("Missing explicit CASH row, including when both cash weights are zero")
    for label, total in (("fund", fund_total), ("benchmark", benchmark_total)):
        if abs(total - 1) > Fraction(1, 10**9):
            raise ValueError(f"{label} starting weights including CASH sum to {float(total):.12g}, expected 1")

    explained = sum(sectors.values())
    excess = (nav - benchmark) * 10_000
    fund_residual = (nav - fund_model) * 10_000
    benchmark_residual = (benchmark - benchmark_model) * 10_000
    residual = fund_residual - benchmark_residual
    if explained + residual != excess:
        raise ValueError("Sector contributions and residual do not reconcile to excess return")
    warnings = []
    if fund_residual or benchmark_residual:
        warnings.append("Reported and modeled returns differ. Residual causes require independent evidence.")
    return {
        **metadata, "start_at": start.isoformat(), "end_at": end.isoformat(),
        "available_at": available.isoformat(), "rows": rows,
        "sectors": [{"sector": sector, "active_contribution_bps": float(value)}
                    for sector, value in sorted(sectors.items())],
        "summary": {
            "nav_return": float(nav), "benchmark_return": float(benchmark),
            "fund_coverage": float(fund_total), "benchmark_coverage": float(benchmark_total),
            "fund_modeled_return": float(fund_model), "benchmark_modeled_return": float(benchmark_model),
            "excess_bps": float(excess), "explained_bps": float(explained),
            "fund_residual_bps": float(fund_residual), "benchmark_residual_bps": float(benchmark_residual),
            "residual_bps": float(residual),
        },
        "warnings": warnings,
    }
