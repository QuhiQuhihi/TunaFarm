"""Point-in-time market comparisons for a fixed, long-only equity trade list."""

from collections import defaultdict
from datetime import UTC, datetime
from math import fsum, isclose, isfinite
from re import fullmatch


def _time(value, name):
    if name != "as_of":
        if not isinstance(value, str) or "T" not in value:
            raise ValueError(f"{name} requires an ISO 8601 timestamp")
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError(f"{name} requires a timestamp with a UTC offset")
    return value.astimezone(UTC)


def _number(value, name, *, positive=False, signed=False):
    if type(value) not in (float, int) or not isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    if positive and value <= 0:
        raise ValueError(f"{name} must be positive")
    if not signed and value < 0:
        raise ValueError(f"{name} cannot be negative")
    return value


def _identified_rows(data, name):
    rows = data.get(name)
    if not isinstance(rows, list):
        raise ValueError(f"{name} must be a list")
    for row in rows:
        sid = row.get("security_id") if isinstance(row, dict) else None
        if not isinstance(sid, str) or not sid or sid != sid.strip():
            raise ValueError(f"invalid security_id in {name}")
        yield sid, row


def _basket(data):
    basket = {}
    for sid, item in _identified_rows(data, "basket"):
        if sid in basket:
            raise ValueError(f"duplicate security_id in basket: {sid}")
        if item.get("currency", data["currency"]) != data["currency"]:
            raise ValueError(f"{sid}: inconsistent basket currency")
        weight = _number(item.get("weight"), f"{sid} weight")
        if weight > 1:
            raise ValueError(f"{sid}: weight exceeds 1")
        trade = _number(item.get("trade_value"), f"{sid} trade_value", signed=True)
        basket[sid] = (weight, trade)
    total = fsum(w for w, _ in basket.values())
    if not isclose(total, 1, rel_tol=0, abs_tol=1e-9):
        raise ValueError(f"long-only basket weights must sum to 1, received {total}")
    return basket


def _history(data, basket, cutoff, exceptions):
    history = defaultdict(list)
    for sid, row in _identified_rows(data, "observations"):
        available = _time(row.get("available_at"), "available_at")
        if available > cutoff:
            continue
        observed = _time(row.get("observed_at"), "observed_at")
        if observed > available:
            raise ValueError(f"{sid} available_at precedes observed_at")
        if sid not in basket:
            exceptions.append(f"{sid}: observation outside basket, excluded")
            continue
        if row.get("currency", data["currency"]) != data["currency"]:
            raise ValueError(f"{sid}: inconsistent observation currency")
        history[sid].append((observed, available, row))
    return history


def _snapshot(history, cutoff, label, trade, rate, max_age, exceptions):
    # Compare observation times first. A late correction to yesterday cannot
    # supersede today's observation. Ties use the latest then-available version.
    known = [record for record in history if record[1] <= cutoff]
    if not known:
        exceptions.append(f"{label}: missing observation at cutoff")
        return None
    observed, available, row = max(known, key=lambda record: record[:2])
    matches = [r for t, a, r in known if (t, a) == (observed, available)]
    if any(r != row for r in matches):
        exceptions.append(f"{label}: conflicting observations, excluded")
        return None
    if len(matches) > 1:
        exceptions.append(f"{label}: duplicate observation counted once")
    if (cutoff - observed).total_seconds() > max_age * 3600:
        exceptions.append(f"{label}: stale observation {row['observed_at']}, excluded")
        return None
    source = row.get("source_ref")
    if not isinstance(source, str) or not source.strip():
        raise ValueError(f"{label}: missing source_ref")
    required = ("price", "daily_value", "bid", "ask")
    missing = [name for name in required if row.get(name) is None]
    if missing:
        exceptions.append(f"{label}: missing {', '.join(missing)}, excluded")
        return None
    snap = {key: row[key] for key in ("observed_at", "available_at", "source_ref")}
    for name in required:
        snap[name] = _number(row[name], f"{label} {name}", positive=name != "daily_value")
    for name in ("volatility", "auction_value"):
        snap[name] = None
        if row.get(name) is None:
            exceptions.append(f"{label}: missing {name}")
        else:
            snap[name] = _number(row[name], f"{label} {name}")

    bid, ask = snap["bid"], snap["ask"]
    if bid > ask:
        raise ValueError(f"{label}: bid exceeds ask")
    snap["spread_bps"] = (ask - bid) / ((ask + bid) / 2) * 10_000
    days = 0.0
    if trade and not snap["daily_value"]:
        exceptions.append(f"{label}: zero daily_value, days to trade unresolved")
        days = None
    elif trade:
        days = abs(trade) / snap["daily_value"] / rate
    snap["days_to_trade"] = days
    snap["stress_days_to_trade"] = days * 2 if days is not None else None
    return snap


def _change(before, after, key, *, relative=False):
    if not before or not after or before[key] is None or after[key] is None:
        return None
    if relative:
        return after[key] / before[key] - 1 if before[key] else None
    return after[key] - before[key]


def _summary(rows):
    gross = fsum(abs(r["trade_value"]) for r in rows)
    paired = [r for r in rows if r["price_return"] is not None]
    weight = fsum(r["weight"] for r in paired)
    covered = fsum(abs(r["trade_value"]) for r in paired)
    sized = [r for r in rows if r["trade_value"] and r["current"]
             and r["current"]["days_to_trade"] is not None]
    sized_value = fsum(abs(r["trade_value"]) for r in sized)
    longest = max((r["current"]["days_to_trade"] for r in sized), default=None)

    def weighted(key):
        return fsum(r["weight"] * r[key] for r in paired) / weight if weight else None

    return {
        "gross_trade_value": gross,
        "covered_weight": weight,
        "covered_trade_value": covered,
        "trade_coverage": covered / gross if gross else None,
        "weighted_price_return": weighted("price_return"),
        "weighted_spread_change_bps": weighted("spread_change_bps"),
        "days_trade_coverage": sized_value / gross if gross else None,
        "max_days_to_trade": longest,
        "stress_max_days_to_trade": longest * 2 if longest is not None else None,
    }


def compare_market(data: dict, as_of: datetime) -> dict:
    """Compare two vintages. Keep the input basket, trade notionals and rate fixed.

    Price returns exclude distributions. Relative changes and annualized volatility
    are fractions. Coverage denominators are basket weight and gross trade value.
    Only current, measurable trades enter the maximum days estimate.
    """
    if not isinstance(data, dict):
        raise ValueError("market must be an object")
    currency = data.get("currency")
    if not isinstance(currency, str) or not fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("currency must be a three-letter code")
    baseline = _time(data.get("baseline_at"), "baseline_at")
    current = _time(data.get("current_at"), "current_at")
    if not baseline < current <= _time(as_of, "as_of"):
        raise ValueError("expected baseline_at < current_at <= as_of")
    rate = _number(data.get("participation_rate"), "participation_rate", positive=True)
    if rate > 1:
        raise ValueError("participation_rate cannot exceed 1")
    max_age = _number(data.get("max_age_hours"), "max_age_hours", positive=True)
    basket = _basket(data)
    exceptions = []
    history = _history(data, basket, current, exceptions)
    rows = []
    for sid, (weight, trade) in basket.items():
        before = _snapshot(history[sid], baseline, f"{sid} baseline", trade, rate, max_age, exceptions)
        after = _snapshot(history[sid], current, f"{sid} current", trade, rate, max_age, exceptions)
        row = {"security_id": sid, "weight": weight, "trade_value": trade,
               "baseline": before, "current": after}
        if before and after:
            if _time(before["observed_at"], "baseline") == _time(after["observed_at"], "current"):
                exceptions.append(f"{sid}: no new observation, market changes unresolved")
                after = None
            elif before["daily_value"] == 0 or before["auction_value"] == 0:
                exceptions.append(f"{sid}: relative change undefined for a zero baseline value")
        row.update(
            price_return=_change(before, after, "price", relative=True),
            daily_value_change=_change(before, after, "daily_value", relative=True),
            auction_value_change=_change(before, after, "auction_value", relative=True),
            spread_change_bps=_change(before, after, "spread_bps"),
            volatility_change=_change(before, after, "volatility"),
            days_to_trade_change=_change(before, after, "days_to_trade"),
        )
        rows.append(row)
    return {
        "currency": currency, "baseline_at": data["baseline_at"], "current_at": data["current_at"],
        "participation_rate": rate, "max_age_hours": max_age,
        "summary": _summary(rows), "rows": rows, "exceptions": exceptions,
    }
