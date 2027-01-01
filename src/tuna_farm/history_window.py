"""Session-aligned activity for one listing, in unadjusted shares or ETF units."""

from datetime import date
from math import isfinite
from statistics import mean, median

_PRICES = ("open", "high", "low", "close")
_NUMBERS = (*_PRICES, "volume", "adjusted_close", "adjustment_factor")


def _finite(value):
    try:
        return type(value) in (float, int) and isfinite(value)
    except OverflowError:
        return False


def _day(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("expected an exchange date in YYYY-MM-DD format")
    return value


def _observation(raw):
    """Retain source numbers and qualify them before computing comparisons."""
    issues = []
    row = {"trade_date": _day(raw.get("trade_date")), "issues": issues}
    for key in _NUMBERS:
        value = raw.get(key)
        row[key] = value if _finite(value) else None
    for key in ("flags", "source_id"):
        row[key] = raw.get(key) if type(raw.get(key)) is int else None
    row.update(status="missing", volume_usable=False, adjusted_close_usable=False)
    if all(raw.get(key) is None for key in (*_NUMBERS, "flags", "source_id")):
        issues.append("missing session observation")
        return row

    row["status"] = "disputed"
    flags = row["flags"]
    if flags is None or not 0 <= flags <= 255:
        issues.append("missing or unsupported quality flags")
        return row
    if row["source_id"] is None or row["source_id"] <= 0:
        issues.append("missing or invalid source ID")
    if flags & 64:
        issues.append("identity discrepancy")

    o, h, low, close = (row[key] for key in _PRICES)
    price_ok = all(x is not None and x > 0 for x in (o, h, low, close))
    if flags & 2 or not price_ok or not (low <= o <= h and low <= close <= h):
        issues.append("missing, inconsistent or flagged OHLC range")
    volume = row["volume"]
    if volume is None or volume < 0:
        issues.append("missing or invalid volume")
    elif bool(flags & 1) != (volume == 0):
        issues.append("volume flag conflicts with reported volume")

    # A confirmed zero is usable as a count, never as evidence of a trade.
    if not issues:
        row["volume_usable"] = True
        row["status"] = "reference" if volume == 0 else "usable"
        if volume == 0:
            issues.append("zero volume, reference price only")

    # The supplemental KRX source (32) is provenance. A missing or disputed
    # adjustment blocks the adjusted price independently of share volume.
    if flags & 8:
        issues.append("ticker or venue differs from the historical identifier")
    if flags & 16:
        issues.append("listing interval inferred from archived observations")
    adj, factor = row["adjusted_close"], row["adjustment_factor"]
    if flags & 4 or adj is None or adj <= 0:
        issues.append("missing or invalid adjusted close")
    elif flags & 128 or factor is None or factor <= 0:
        issues.append("adjustment factor missing or unreconciled")
    else:
        row["adjusted_close_usable"] = row["status"] == "usable"
    return row


def analyze_window(rows: list[dict], *, split_dates: list[str], split_covered: bool,
                   lookback: int) -> dict:
    """Expect one row per local session, including placeholders for missing quotes.

    The zero count includes the selected close. Both baselines exclude it.
    Count only confirmed observations and never extend a window to fill holes.
    """
    if type(lookback) is not int or lookback < 1 or len(rows) > lookback + 1:
        raise ValueError("expected a positive lookback and at most lookback + 1 sessions")
    observations = [_observation(r) for r in rows]
    dates = [r["trade_date"] for r in observations]
    if dates != sorted(set(dates)):
        raise ValueError("expected unique, chronological exchange sessions")
    splits = sorted(d for d in split_dates if dates and dates[0] <= _day(d) <= dates[-1])
    issues = list(dict.fromkeys(issue for r in observations for issue in r["issues"]))
    recent = observations[-lookback:]
    valid = [r for r in recent if r["volume_usable"]]
    prior = [r["volume"] for r in observations[:-1] if r["volume_usable"]]
    current = observations[-1]["volume"] if observations and observations[-1]["volume_usable"] else None
    if len(observations) < lookback + 1:
        issues.append("insufficient calendar sessions")
    if len(prior) < lookback:
        issues.append(f"only {len(prior)} of {lookback} prior volume observations usable")
    if split_covered is not True:
        issues.append("split history incomplete")
    if splits:
        issues.append("split in window, volume units require reconciliation")

    result = {
        "as_of_date": dates[-1] if dates else None, "volume_unit": "shares or ETF units",
        "lookback": lookback, "observations": observations, "issues": issues,
        "split_dates": splits, "split_covered": split_covered is True,
        "window_start": recent[0]["trade_date"] if recent else None,
        "expected_sessions": lookback, "valid_sessions": len(valid),
        "zero_volume_days": sum(r["volume"] == 0 for r in valid),
        "last_positive_date": next((r["trade_date"] for r in reversed(valid) if r["volume"] > 0), None),
        "prior_start": dates[0] if len(dates) >= 2 else None,
        "prior_end": dates[-2] if len(dates) >= 2 else None,
        "valid_prior_sessions": len(prior), "prior_mean": None, "prior_median": None,
        "vs_prior_mean": None, "vs_prior_median": None,
    }
    if len(prior) == lookback and split_covered is True and not splits:
        for name, metric in (("mean", mean), ("median", median)):
            baseline = metric(prior)
            if not isfinite(baseline):
                issues.append(f"prior {name} exceeds numeric range")
                continue
            result["prior_" + name] = baseline
            if baseline == 0:
                issues.append(f"zero prior {name} volume")
            elif current is not None:
                ratio = current / baseline
                if isfinite(ratio):
                    result["vs_prior_" + name] = ratio
                else:
                    issues.append(f"volume ratio to {name} exceeds numeric range")

    result["status"] = "review" if issues else "ok"
    if result["vs_prior_mean"] is None or result["vs_prior_median"] is None:
        result["status"] = "unresolved"
    return result
