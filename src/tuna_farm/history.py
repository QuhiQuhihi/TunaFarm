"""Register validated market releases and review dated watchlists independently of the ETF journal."""
import json
import sqlite3
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from secrets import token_hex

from . import __version__
from .analysis import identity, instant
from .history_audit import audit
from .history_source import (
    COVERED,
    exchange_date,
    release_checks,
    snapshot,
    source_path,
)
from .history_window import analyze_window

# Change this separately from the portfolio engine for incompatible report or check changes.
HISTORY_VERSION = 1
DEFAULT_HOME = Path("runs/history")
_LISTING = "listing_id, identifier, symbol, mic, asset_type, country, currency, identity, range_start, range_end"


def _run_id():
    # Several processes or rapid retries can observe the same Windows clock tick.
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + token_hex(8)


def _save(path, data):
    text = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as f:
        f.write(text + "\n")


def _state(home):
    path = home / "state.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _publish(home, state):
    # Readers see either the old or the new complete pointer. Never replace an audit or screen.
    temp = home / (state["last_attempt"] + ".tmp")
    _save(temp, state)
    temp.replace(home / "state.json")


def _report(home, audit_id):
    return json.loads((home / "audits" / (identity(audit_id) + ".json")).read_text(encoding="utf-8"))


def _accepted_report(home, chosen):
    if not chosen:
        raise ValueError("no accepted history snapshot, run history audit first")
    report = _report(home, chosen)
    if (report["audit_id"] != chosen or report["status"] not in ("ok", "review")
            or report["failures"] or report["version"] != HISTORY_VERSION):
        raise ValueError("a passing audit of the current format is required")
    return report


def register(path, home=DEFAULT_HOME):
    """Audit a standalone snapshot. Only successful, non-regressing releases become current."""
    home = Path(home).resolve()
    requested = Path(path).expanduser().resolve()
    if home == requested.parent or home == requested:
        raise ValueError("store history reports outside the source directory")
    run_id = _run_id()
    previous = _state(home).get("current")
    state = {"last_attempt": run_id, "current": previous}
    try:
        path = source_path(requested)
        with snapshot(path) as (db, meta, manifest):
            result = audit(db, meta)
            release_checks(db, meta, result)
        prior = _report(home, previous)["release"] if previous else None
        if prior and (instant(manifest["updated_utc"]) < instant(prior["updated_utc"]) or
                      any(end < prior["through"][c] for c, end in manifest["through"].items())):
            result["failures"].append("release predates current snapshot")
        if prior and prior["sha256"] == manifest["sha256"]:
            manifest["first_seen_at"] = prior["first_seen_at"]
        else:
            manifest["first_seen_at"] = manifest["retrieved_at"]
        result.update(release=manifest, replaces=previous)
    except (sqlite3.Error, OSError, ValueError) as error:
        # Keep the last good registration and the reason the requested refresh failed.
        result = {"failures": [str(error)], "warnings": [], "replaces": previous}
    result.update(audit_id=run_id, version=HISTORY_VERSION, engine_version=__version__,
                  checked_at=datetime.now(UTC).isoformat(), data_kind="historical",
                  status="failed" if result["failures"] else ("review" if result["warnings"] else "ok"))
    _save(home / "audits" / (run_id + ".json"), result)
    if previous != _state(home).get("current"):
        raise ValueError("another release was registered while auditing, retry after it finishes")
    if not result["failures"]:
        state["current"] = run_id
    _publish(home, state)
    return result


def _dates(db, country, end, lookback):
    days = [r[0] for r in db.execute("""
        SELECT trade_date FROM trading_calendar WHERE country=? AND trade_date<=?
        ORDER BY trade_date DESC LIMIT ?
    """, (country, end, lookback + 1))]
    if not days or days[0] != end:
        raise ValueError(f"{end} is not a recorded {country} session")
    return days[::-1]


def _watchlist(db, through, day, listing_ids, identifiers, market, asset):
    if market:
        if market not in through or asset not in ("ETF", "Stock") or listing_ids or identifiers:
            raise ValueError("choose one market and asset or an explicit watchlist")
        end = day or through[market]
        # Include past listings as of their interval. The release's active flag is for its cutoff only.
        for item in db.execute(f"""
            SELECT {_LISTING} FROM listings WHERE country=? AND asset_type=?
              AND ? BETWEEN range_start AND range_end ORDER BY listing_id
        """, (market, asset, end)):
            yield dict(item), end, None
        return
    if asset != "ETF":
        raise ValueError("--asset applies only to market screens")
    for key, values in (("listing_id", listing_ids), ("identifier", identifiers)):
        for value in values:
            if key == "listing_id":
                if type(value) is not int or not 0 < value < 2**63:
                    raise ValueError("expected a positive listing ID")
            elif not isinstance(value, str) or not value.strip() or value != value.strip():
                raise ValueError("expected an exact exchange-qualified identifier")
            matches = [dict(r) for r in db.execute(
                f"SELECT {_LISTING} FROM listings WHERE {key}=? ORDER BY listing_id", (value,))]
            active = [m for m in matches if m["range_start"] and m["range_end"]
                      and m["range_start"] <= (day or through[m["country"]]) <= m["range_end"]]
            if len(active) == 1:
                item = active[0]
                yield item, day or through[item["country"]], None
            else:
                issue = ("ambiguous listing period" if active else
                         "outside listing period" if matches else "unknown listing")
                yield {key: value, "candidate_ids": [m["listing_id"] for m in matches]}, day, issue


def _actions(db, table, listing_id, days, currency):
    coverage = {r["event_family"]: r for r in db.execute(
        f"SELECT * FROM {table}_event_coverage WHERE listing_id=?", (listing_id,))}

    def covered(family):
        r = coverage.get(family)
        return bool(r and r["result"] in COVERED[family] and r["start_date"] and r["end_date"]
                    and r["start_date"] <= days[0] and days[-1] <= r["end_date"])

    args = listing_id, days[0], days[-1]
    split_days = [r[0] for r in db.execute(f"""
        SELECT ex_date FROM {table}_splits WHERE listing_id=? AND ex_date BETWEEN ? AND ? ORDER BY ex_date
    """, args)]
    payments = [dict(r) for r in db.execute(f"""
        SELECT ex_date, currency, cash_per_share, conflicting_amounts FROM {table}_distribution_days
        WHERE listing_id=? AND ex_date BETWEEN ? AND ? ORDER BY ex_date, currency
    """, args)]
    issues = []
    if not covered("dividend"):
        issues.append("cash history incomplete")
    if any(r["conflicting_amounts"] for r in payments):
        issues.append("conflicting cash components, aggregate withheld")
    if any(r["currency"] != currency for r in payments):
        issues.append("cash currency differs from listing")
    return split_days, covered("split"), payments, issues


def _review(db, item, days, lookback):
    lid = item["listing_id"]
    first = max(days[0], item["range_start"])
    # Stay within this listing period and never extend the baseline over an absent price.
    rows = [dict(r) for r in db.execute("""
        SELECT c.trade_date, p.open, p.high, p.low, p.close, p.volume, p.adjusted_close,
               p.adjustment_factor, p.flags, p.source_id
        FROM trading_calendar c LEFT JOIN prices p ON p.listing_id=? AND p.trade_date=c.trade_date
        WHERE c.country=? AND c.trade_date BETWEEN ? AND ? ORDER BY c.trade_date
    """, (lid, item["country"], first, days[-1]))]
    table = {"Stock": "stock", "ETF": "etf"}[item["asset_type"]]
    splits, covered, payments, issues = _actions(db, table, lid, days, item["currency"])
    result = analyze_window(rows, lookback=lookback, split_dates=splits, split_covered=covered)
    last = result["observations"][-1]
    result["current_volume"] = last["volume"] if last["volume_usable"] else None
    result["cash_events"] = payments
    result["issues"].extend(issues)
    for row in result["observations"]:
        if row["source_id"] is not None:
            row["source_ref"] = f"prices/{lid}/{row['trade_date']}"
    if result["issues"] and result["status"] == "ok":
        result["status"] = "review"
    return {**item, **result}


def screen(*, home=DEFAULT_HOME, listing_ids=(), identifiers=(), market=None, asset="ETF",
           day=None, lookback=20, audit_id=None, as_of=None, source=None, market_trace=False):
    """Reopen only an audited release. This is a retrospective, never an as-traded forecast."""
    home = Path(home).resolve()
    state = _state(home)
    chosen = audit_id or state.get("current")
    report = _accepted_report(home, chosen)
    release = report["release"]
    if as_of is not None:
        cutoff = instant(as_of)
        if cutoff < max(instant(release["first_seen_at"]), instant(release["updated_utc"])):
            raise ValueError("snapshot not available by the requested cutoff")
    if day is not None:
        exchange_date(day)
        if not release["start"] <= day <= release["end"]:
            raise ValueError("date outside the registered release")
    if type(lookback) is not int or not 1 <= lookback <= 10000:
        raise ValueError("lookback must be 1–10000 sessions")
    warnings = []
    if state["current"] != state["last_attempt"]:
        last = _report(home, state["last_attempt"])
        warnings.append(f"latest audit {last['audit_id']} failed, using an earlier verified snapshot")
        warnings.extend(last["failures"])
    if chosen != state["current"]:
        warnings.append("pinned audit, not the current registration")
    items, calendars, seen = [], {}, set()
    with snapshot(source or release["source_file"], release["sha256"]) as (db, _, verified):
        through = verified["through"]
        listing_rows = _watchlist(db, through, day, listing_ids, identifiers, market, asset)
        for item, end, issue in listing_rows:
            if not issue:
                if item["listing_id"] in seen:
                    raise ValueError("duplicate listing in watchlist")
                seen.add(item["listing_id"])
                if item["asset_type"] not in ("ETF", "Stock"):
                    issue = "outside ETF and equity listing scope"
                elif item["identity"] not in ("matched", "KRX", "exchange_match", "confirmed_rename", "latest_metadata"):
                    issue = "listing identity unresolved"
            if issue:
                items.append({**item, "as_of_date": end, "status": "unresolved", "issues": [issue],
                              "observations": [], "vs_prior_mean": None, "vs_prior_median": None})
                continue
            country = item["country"]
            if country not in calendars:
                calendars[country] = _dates(db, country, end, lookback)
            review = _review(db, item, calendars[country], lookback)
            if market:
                # Preserve a compact source trace only for the dashboard's expandable rows.
                observations = review.pop("observations")
                if market_trace:
                    review["trace"] = [(r["trade_date"], r["volume"], r["status"], r["source_id"], r["flags"])
                                       for r in observations]
                else:
                    review["session_status"] = {r["trade_date"]: r["status"] for r in observations}
                review["cash_event_count"] = len(review.pop("cash_events"))
            items.append(review)
    if not items:
        raise ValueError("empty watchlist or no listings for the requested session")
    counts = Counter(item["status"] for item in items)
    status = "unresolved" if counts["unresolved"] else ("review" if warnings or counts["review"] else "ok")
    return {
        "screen_id": _run_id(), "version": HISTORY_VERSION, "engine_version": __version__,
        "data_kind": "historical", "retrospective_only": True, "audit_id": chosen,
        "snapshot_id": release["snapshot_id"], "sha256": release["sha256"], "sources": release["sources"],
        "updated_utc": release["updated_utc"], "first_seen_at": release["first_seen_at"],
        "as_of": as_of, "requested_date": day, "lookback": lookback, "status": status,
        "market": market, "asset": asset if market else None, "reviewed_at": datetime.now(UTC).isoformat(),
        "counts": dict(counts), "warnings": warnings, "items": items,
    }
