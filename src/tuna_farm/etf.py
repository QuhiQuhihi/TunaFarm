"""Point-in-time ETF market quality and estimated fund flows for either mandate."""

from datetime import datetime
from fractions import Fraction
from re import fullmatch

from .market import _number, _time

_FIELDS = ("nav_per_share", "market_price", "bid", "ask", "shares_outstanding", "daily_value")


def _history(data, cutoff, warnings):
    """Latest known revision of each observation, never a future correction."""
    if not isinstance(data.get("snapshots"), list):
        raise ValueError("snapshots must be a list")
    versions = {}
    for item in data["snapshots"]:
        if not isinstance(item, dict):
            raise ValueError("expected an ETF snapshot object")
        available = _time(item.get("available_at"), "available_at")
        if available > cutoff:
            continue
        observed = _time(item.get("observed_at"), "observed_at")
        if observed > available:
            raise ValueError("ETF snapshot available before observation")
        versions.setdefault(observed, {}).setdefault(available, []).append(item)

    for _, revisions in sorted(versions.items()):
        candidates = revisions[max(revisions)]
        first = candidates[0]
        stamp = first["observed_at"]
        for row in candidates:
            if row.get("currency", data["currency"]) != data["currency"]:
                raise ValueError(f"{stamp} inconsistent ETF currency")
            for key in _FIELDS:
                if row.get(key) is not None:
                    _number(row[key], key, positive=key not in ("shares_outstanding", "daily_value"))
            if any(row.get(k) != first.get(k) for k in _FIELDS):
                raise ValueError(f"{stamp} conflicting ETF snapshots at the same availability time")
        if len(candidates) > 1:
            warnings.append(f"{stamp} duplicate ETF snapshot counted once")
        missing = [key for key in _FIELDS if first.get(key) is None]
        if missing:
            warnings.append(f"{stamp} missing ETF data: {', '.join(missing)}")
        yield {key: first.get(key) for key in ("observed_at", "available_at", *_FIELDS)}


def _metrics(row, previous):
    # Use the supplied decimal values exactly until the final JSON conversion.
    def value(item, key):
        return Fraction(str(item[key])) if item and item[key] is not None else None

    nav, price, bid, ask, shares = (value(row, key) for key in _FIELDS[:5])
    prev_nav = value(previous, "nav_per_share")
    prev_shares = value(previous, "shares_outstanding")
    if bid is not None and ask is not None and bid > ask:
        raise ValueError("ETF bid exceeds ask")

    premium = (price / nav - 1) * 10_000 if None not in (nav, price) else None
    spread = (ask - bid) * 20_000 / (ask + bid) if None not in (bid, ask) else None
    assets = shares * nav if None not in (shares, nav) else None
    change = shares - prev_shares if None not in (shares, prev_shares) else None
    flow = change * nav if None not in (change, nav) else None
    effect = prev_shares * (nav - prev_nav) if None not in (prev_shares, nav, prev_nav) else None
    residual = None
    if None not in (assets, effect, flow):
        residual = assets - prev_shares * prev_nav - flow - effect

    metrics = {
        "premium_bps": premium, "spread_bps": spread, "net_assets": assets,
        "shares_change": change, "estimated_flow": flow, "nav_effect": effect,
        "aum_residual": residual,
    }
    try:
        return {k: float(v) if v is not None else None for k, v in metrics.items()}
    except OverflowError as exc:
        raise ValueError("ETF metric exceeds numeric range") from exc


def analyze_etf(data: dict, as_of: datetime) -> dict:
    """Use contemporaneous per-share marks, quotes and shares in one currency.

    The caller must supply comparable share units across dates. No adjustment
    for splits, mergers or other corporate actions is made. Estimated net flow
    values the share-count change at ending NAV. It does not measure actual
    creations or redemptions. The opening shares times the NAV change explain
    the other part of the assets bridge, including any ex-distribution drop.
    """
    if not isinstance(data, dict):
        raise ValueError("etf must be an object")
    currency = data.get("currency")
    if not isinstance(currency, str) or not fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("currency must be three uppercase letters")
    ref = data.get("source_ref")
    if not isinstance(ref, str) or not ref.strip():
        raise ValueError("missing ETF source_ref")
    max_age = _number(data.get("max_age_hours"), "max_age_hours", positive=True)
    cutoff = _time(as_of, "as_of")
    rows, warnings = [], []
    for row in _history(data, cutoff, warnings):
        row.update(_metrics(row, rows[-1] if rows else None))
        rows.append(row)
    if not rows:
        warnings.append("No ETF snapshots available at cutoff")
    else:
        latest = _time(rows[-1]["observed_at"], "observed_at")
        if (cutoff - latest).total_seconds() / 3600 > max_age:
            warnings.append("Latest ETF snapshot is stale. Use as historical data only.")
        if len(rows) == 1:
            warnings.append("ETF flow requires a prior snapshot")
    return {"source_ref": ref, "currency": currency, "max_age_hours": max_age,
            "rows": rows, "warnings": warnings}
