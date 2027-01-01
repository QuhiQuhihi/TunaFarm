"""Independent checks for a complete US/KR SQLite market-history release."""

import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import date

_BITS = (1, 2, 4, 8, 16, 32, 64, 128)
_CURRENCY = {"KR": "KRW", "US": "USD"}

# Group in SQLite, retaining only one aggregate per listing. The source uses
# fractional volume and missing O/H/L on some reference marks. A declared
# warning is distinct from a missing flag or an impossible price.
_PRICE_CHECKS = {
    "off_session": "c.trade_date IS NULL",
    "unknown_source": "p.source_id IS NULL OR p.source_id <= 0 OR p.source_id NOT IN (SELECT source_id FROM sources)",
    "invalid_flags": "typeof(flags) != 'integer' OR flags NOT BETWEEN 0 AND 255",
    "invalid_close": "close IS NULL OR close <= 0 OR close > :max_number",
    "invalid_volume": "volume < 0 OR volume > :max_number",
    "volume_flag_mismatch": "((flags & 1) != 0) != (volume IS NULL OR volume = 0)",
    "unflagged_OHLC": """(flags & 2) = 0 AND (low IS NULL OR high IS NULL OR open IS NULL
                         OR low <= 0 OR high > :max_number OR open NOT BETWEEN low AND high
                         OR close NOT BETWEEN low AND high)""",
    "adjusted_flag_mismatch": "((flags & 4) != 0) != (adjusted_close IS NULL)",
    "invalid_adjustment": """adjusted_close <= 0 OR adjusted_close > :max_number
                             OR adjustment_factor <= 0 OR adjustment_factor > :max_number""",
}


def _prices(db, through):
    counts = {**_PRICE_CHECKS, **{f"bit{n}": f"flags & {n}" for n in _BITS}}
    # Interpolate constant aliases and predicates only. Snapshot dates are bound.
    filters = ", ".join(f"count(*) FILTER (WHERE {test}) AS {key}" for key, test in counts.items())
    sql = f"""
        SELECT p.listing_id, count(*) AS row_count,
               count(*) - count(DISTINCT p.trade_date) AS duplicate_dates,
               min(p.trade_date) AS first_date, max(p.trade_date) AS last_date,
               min(p.trade_date) FILTER (WHERE volume > 0) AS first_trade,
               max(p.trade_date) FILTER (WHERE volume > 0) AS last_trade,
               count(adjusted_close) AS adjusted_rows,
               count(*) FILTER (WHERE (adjusted_close IS NULL) != (adjustment_factor IS NULL))
                   AS incomplete_adjustment_pairs,
               count(*) FILTER (WHERE volume = 0) AS zero_volume,
               count(*) FILTER (WHERE volume IS NULL) AS missing_volume,
               count(*) FILTER (WHERE p.trade_date =
                  CASE l.country WHEN 'KR' THEN :KR WHEN 'US' THEN :US END) AS final_session_quotes,
               {filters}
        FROM prices p LEFT JOIN listings l USING (listing_id)
        LEFT JOIN trading_calendar c ON c.country=l.country AND c.trade_date=p.trade_date
        GROUP BY p.listing_id
    """
    params = {**through, "max_number": sys.float_info.max}
    return {row["listing_id"]: dict(row) for row in db.execute(sql, params)}


def _date_valid(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except (ValueError, TypeError):
        return False


def _calendars(db, meta, errors):
    sessions = defaultdict(dict)
    for country, day in db.execute("SELECT country, trade_date FROM trading_calendar ORDER BY trade_date"):
        if country not in _CURRENCY or not _date_valid(day) or not meta["start"] <= day <= meta["end"]:
            errors["invalid_calendar_session"] += 1
            continue
        days = sessions[country]
        if day in days:
            errors["duplicate_calendar_session"] += 1
        days[day] = len(days)
    for country in _CURRENCY:
        key = f"{country.lower()}_through"
        if key in meta and meta[key] != max(sessions[country], default=None):
            errors[f"metadata_{key}"] += 1
    return sessions


def _reconcile(listing, prices, days, through, errors, warnings):
    count = prices.get("row_count", 0)
    first, last = prices.get("first_date"), prices.get("last_date")
    left, right = listing["range_start"], listing["range_end"]
    if not _date_valid(left) or not _date_valid(right) or left > right:
        (errors if count else warnings)["invalid_listing_window"] += 1
    elif count and (not _date_valid(first) or not _date_valid(last) or first < left or last > right):
        errors["price_outside_listing_window"] += 1

    gaps = 0
    if first in days and last in days and not prices["off_session"] and not prices["duplicate_dates"]:
        gaps = max(0, days[last] - days[first] + 1 - count)
        if listing["is_active_listing"] == 1 and last != through:
            warnings["active_listing_missing_final_session"] += 1
    expected = {"row_count": count, "first_date": first, "last_date": last,
                "first_trade": prices.get("first_trade"), "last_trade": prices.get("last_trade"),
                "adjusted_rows": prices.get("adjusted_rows", 0),
                "zero_volume_rows": prices.get("zero_volume", 0) + prices.get("missing_volume", 0),
                "missing_internal_sessions": gaps}
    for key, value in expected.items():
        if key in listing and listing[key] != value:
            errors[f"listing_{key}_mismatch"] += 1
    if listing["identity"] == "review" and prices.get("bit64", 0) != count:
        errors["unflagged_identity_review"] += 1
    return gaps


def audit(db: sqlite3.Connection, meta: dict[str, str]) -> dict:
    """Validate actual rows independently of the release's saved validation log."""
    errors, warnings = Counter(), Counter()
    integrity = [row[0] for row in db.execute("PRAGMA integrity_check")]
    errors["integrity_check"] = 0 if integrity == ["ok"] else len(integrity) or 1
    errors["foreign_key_check"] = sum(1 for _ in db.execute("PRAGMA foreign_key_check"))
    days = _calendars(db, meta, errors)
    through = {c: max(days[c], default=None) for c in _CURRENCY}
    rows = _prices(db, through)
    totals, flags, groups = Counter(), Counter(), defaultdict(Counter)
    exceptions = []
    for item in db.execute("SELECT * FROM listings"):
        listing = dict(item)
        country, kind = listing["country"], listing["asset_type"]
        if country not in _CURRENCY or listing["currency"] != _CURRENCY.get(country):
            errors["listing_market_or_currency"] += 1
            country = "unknown"
        if not isinstance(kind, str) or not kind:
            errors["missing_listing_asset_type"] += 1
            kind = "unknown"
        p = rows.pop(listing["listing_id"], {})
        n = p.get("row_count", 0)
        gaps = _reconcile(listing, p, days[country], through.get(country), errors, warnings)
        # Include keys for follow-up without exporting a second copy of daily prices.
        if not n or gaps or p.get("incomplete_adjustment_pairs"):
            missing = []
            if gaps:
                missing = [r[0] for r in db.execute("""
                    SELECT c.trade_date FROM trading_calendar c
                    LEFT JOIN prices p ON p.listing_id=? AND p.trade_date=c.trade_date
                    WHERE c.country=? AND c.trade_date BETWEEN ? AND ? AND p.trade_date IS NULL
                    ORDER BY c.trade_date
                """, (listing["listing_id"], country, p["first_date"], p["last_date"]))]
                if len(missing) != gaps:
                    errors["gap_dates_mismatch"] += 1
            exceptions.append({
                "listing_id": listing["listing_id"], "identifier": listing["identifier"],
                "unpriced": not n, "missing_internal_dates": missing,
                "incomplete_adjustment_pairs": p.get("incomplete_adjustment_pairs", 0),
            })
        for name in (*_PRICE_CHECKS, "duplicate_dates"):
            errors[name] += p.get(name, 0)
        for bit in _BITS:
            flags[str(bit)] += p.get(f"bit{bit}", 0)
        totals["daily_price_count"] += n
        totals[f"{kind.lower()}_listings"] += 1
        totals[f"{kind.lower()}_price_count"] += n
        totals[f"{country.lower()}_final_session_quotes"] += p.get("final_session_quotes", 0)
        stats = groups[country, kind]
        stats.update(listings=1, priced_listings=int(n > 0), prices=n,
                     zero_volume=p.get("zero_volume", 0),
                     missing_volume=p.get("missing_volume", 0), missing_internal_sessions=gaps,
                     missing_adjusted_close=n - p.get("adjusted_rows", 0),
                     incomplete_adjustment_pairs=p.get("incomplete_adjustment_pairs", 0),
                     identity_warnings=p.get("bit64", 0), ohlc_warnings=p.get("bit2", 0))
    errors["unknown_listing"] = sum(p["row_count"] for p in rows.values())
    if not totals["daily_price_count"]:
        errors["no_prices"] += 1
    for key in ("daily_price_count", "kr_final_session_quotes", "us_final_session_quotes",
                *(f"{asset}_{field}" for asset in ("etf", "stock", "preferred", "dr")
                  for field in ("listings", "price_count"))):
        if key in meta and str(totals[key]) != meta[key]:
            errors[f"metadata_{key}"] += 1

    coverage = [{"country": c, "asset_type": k, **v} for (c, k), v in sorted(groups.items())]
    markets = []
    for c, calendar in sorted(days.items()):
        if calendar:
            markets.append({"country": c, "sessions": len(calendar), "first_date": min(calendar),
                            "last_date": max(calendar),
                            "prices": sum(r["prices"] for r in coverage if r["country"] == c),
                            "final_session_quotes": totals[f"{c.lower()}_final_session_quotes"]})
    warnings["unpriced_listings"] = sum(r["listings"] - r["priced_listings"] for r in coverage)
    warnings["missing_internal_sessions"] = sum(r["missing_internal_sessions"] for r in coverage)
    warnings["reference_volume"] = flags["1"]
    warnings["OHLC_warnings"] = flags["2"]
    warnings["missing_adjusted_close"] = flags["4"]
    # Bit 4 describes the adjusted price alone. A missing factor prevents
    # using the pair without invalidating the raw quote or volume.
    warnings["incomplete_adjustment_pairs"] = sum(r["incomplete_adjustment_pairs"] for r in coverage)
    warnings["identity_warnings"] = flags["64"]
    warnings["adjustment_warnings"] = flags["128"]
    return {
        "failures": [f"{name}: {n}" for name, n in errors.items() if n],
        "warnings": [f"{name}: {n}" for name, n in warnings.items() if n],
        "checks": dict(errors), "coverage": coverage, "coverage_exceptions": exceptions, "markets": markets,
        "flags": dict(flags), "daily_price_count": totals["daily_price_count"],
    }
