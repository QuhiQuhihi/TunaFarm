"""Read-only projections of an accepted release for FINOS and Python clients."""

from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from threading import Lock

from .analysis import identity
from .display_names import display_name
from .history import DEFAULT_HOME, _accepted_report, _state, screen
from .history_source import _fingerprint, exchange_date, snapshot

_PAGE_SIZE = 25
_FIELDS = {
    "quality": {"issue", "page"},
    "market": {"market", "filter", "search", "date", "page"},
    "security": {"listing", "date"},
}
_ISSUES = ("gap", "unpriced", "adjustment", "etf_cash", "stock_cash")
_PRIORITY = {"unresolved": 0, "review": 1, "ok": 2}


def _filters(slug, params):
    if slug not in _FIELDS:
        raise LookupError("unknown historical view")
    if params.keys() - _FIELDS[slug] - {"theme", "audit_id"}:
        raise ValueError("unexpected history parameter")
    if any(not isinstance(v, str) or len(v) > 128 or "\0" in v for v in params.values()):
        raise ValueError("expected short text parameters")
    values = {k: v.strip() for k, v in params.items() if v.strip()}
    page = values.get("page", "1")
    if not page.isascii() or not page.isdecimal() or int(page) < 1:
        raise ValueError("page must be a positive integer")
    if "date" in values:
        exchange_date(values["date"])
    listing = values.get("listing", "")
    if listing.isdecimal() and listing.startswith("0"):
        raise ValueError("Use the listing ID without leading zeros or qualify the symbol with its venue, e.g. 005930.XKRX")
    if values.get("issue", "gap") not in _ISSUES:
        raise ValueError("unknown quality issue")
    if values.get("filter", "attention") not in {*_PRIORITY, "attention", "zero", "high", "low", "all"}:
        raise ValueError("unknown market filter")
    if values.get("market", "KR") not in ("KR", "US"):
        raise ValueError("select KR or US")
    return values


def _paginate(rows, params):
    pages = max(1, (len(rows) + _PAGE_SIZE - 1) // _PAGE_SIZE)
    page = min(pages, int(params.get("page", "1")))
    start = (page - 1) * _PAGE_SIZE
    return {"page": page, "pages": pages, "page_size": _PAGE_SIZE, "filtered_count": len(rows),
            "rows": rows[start:start + _PAGE_SIZE]}


def _catalog(path, digest, fingerprint):
    """Look up display labels and split terms on the same bytes as the screen."""
    with snapshot(path, digest) as (db, _, _):
        columns = {r["name"] for r in db.execute("PRAGMA table_info(listings)")}
        column = "name" if "name" in columns else "NULL"
        reference = "reference_name" if "reference_name" in columns else "NULL"
        names = {}
        for lid, identifier, name, ref, *fields in db.execute(f"""
            SELECT listing_id, identifier, {column}, {reference}, range_start, range_end, country,
                   asset_type, currency, row_count, identity FROM listings
        """):
            names[lid] = (identifier, name, display_name(name, identifier, ref), *fields)
        splits = {}
        for kind in ("etf", "stock"):
            for record in db.execute(f"""
                SELECT listing_id, ex_date, numerator, denominator, split_ratio FROM {kind}_splits
            """):
                fields = dict(record)
                splits[fields.pop("listing_id"), fields["ex_date"]] = fields
    return names, splits


def _quality(report, names, params):
    if ("coverage_exceptions" not in report or
            any("withheld_cash_days" not in summary for summary in report["actions"].values())):
        raise ValueError("this audit predates dated exception records, run history audit again")
    issue = params.get("issue", "gap")
    rows = []
    counts = dict.fromkeys(_ISSUES, 0)

    def add(kind, row, day=None):
        counts[kind] += 1
        if kind != issue:
            return
        lid = row["listing_id"]
        identifier, name, label, start, end, country, asset, currency, prices, match = names[lid]
        rows.append({"listing_id": lid, "identifier": identifier, "name": name, "display_name": label, "date": day,
                     "range_start": start, "range_end": end,
                     "country": country, "asset_type": asset, "listing_currency": currency,
                     "price_count": prices, "identity": match,
                     "currency": row.get("currency"), "components": row.get("components"),
                     "incomplete_adjustment_pairs": row.get("incomplete_adjustment_pairs") or None})

    for row in report["coverage_exceptions"]:
        if row["unpriced"]:
            add("unpriced", row)
        if row["incomplete_adjustment_pairs"]:
            add("adjustment", row)
        for day in row["missing_internal_dates"]:
            add("gap", row, day)
    actions = {}
    for asset, totals in report["actions"].items():
        for row in totals["withheld_cash_days"]:
            add(asset + "_cash", row, row["ex_date"])
        actions[asset] = {k: v for k, v in totals.items() if k != "withheld_cash_days"}
    rows.sort(key=lambda row: (row["date"] or "", -row["listing_id"]), reverse=True)
    summary = {key: report[key] for key in ("daily_price_count", "checks", "markets", "coverage", "flags",
                                           "source_validation", "overlapping_identifiers", "later_etf_profiles")}
    return {**summary, "issue": issue, "issue_counts": counts, "actions": actions,
            "audit_warnings": report["warnings"], **_paginate(rows, params)}


def _market(data, names, params):
    mode = params.get("filter", "attention")
    search = params.get("search", "")
    needle = search.casefold()
    items = data["items"]
    counts = {k: data["counts"].get(k, 0) for k in _PRIORITY}
    rows = []
    for item in items:
        status = item["status"]
        if (mode in _PRIORITY and status != mode) or (mode == "attention" and status == "ok"):
            continue
        if mode == "zero" and not item.get("zero_volume_days"):
            continue
        if mode in ("high", "low") and item["vs_prior_mean"] is None:
            continue
        lid = item["listing_id"]
        identifier, name, label = names[lid][:3]
        if needle and not any(needle in s.casefold() for s in (str(lid), identifier, name or "", label)):
            continue
        rows.append({"current_volume": None, **item, "name": name, "display_name": label})

    if mode in ("high", "low"):
        rows.sort(key=lambda r: r["vs_prior_mean"], reverse=mode == "high")
    elif mode == "zero":
        rows.sort(key=lambda r: -r["zero_volume_days"])
    else:
        rows.sort(key=lambda r: (_PRIORITY[r["status"]], -r.get("zero_volume_days", 0), r["listing_id"]))

    page = _paginate(rows, params)
    for row in page["rows"]:
        row["trace"] = [
            {"trade_date": day, "volume": volume, "status": status, "source_id": source_id, "flags": flags}
            for day, volume, status, source_id, flags in row.get("trace", [])
        ]
        row["session_status"] = {r["trade_date"]: r["status"] for r in row["trace"]}
    return {
        "market": data["market"], "as_of_date": items[0]["as_of_date"], "lookback": data["lookback"],
        "counts": counts, "total": len(items), "filter": mode, "search": search, "sources": data["sources"],
        "zero_count": sum(r.get("zero_volume_days", 0) > 0 for r in items),
        "zero_today_count": sum(r.get("current_volume") == 0 for r in items),
        "recurring_zero_count": sum(r.get("zero_volume_days", 0) >= 2 for r in items),
        "comparable_count": len(items) - counts["unresolved"],
        "status": next(status for status in _PRIORITY if counts[status]), **page,
    }


def _security(data, names, splits, listing, flags):
    row = data["items"][0]
    lid = row.get("listing_id")
    # An ambiguous or out-of-period request must not acquire a current issuer's label.
    name, label = names[lid][1:3] if lid is not None and "identifier" in row else (None, None)
    events = [splits[lid, day] for day in row.get("split_dates", [])]
    return {
        "listing": listing, "as_of_date": row["as_of_date"], "lookback": data["lookback"],
        "item": {"current_volume": None, **row, "name": name, "display_name": label, "splits": events},
        "sources": data["sources"], "flags": flags, "status": row["status"],
    }


def _read(home, audit_id, digest, fingerprint, day, market, listing):
    if market:
        opts = {"market": market, "market_trace": True}
    elif listing.isascii() and listing.isdecimal():
        opts = {"listing_ids": [int(listing)]}
    else:
        opts = {"identifiers": [listing]}
    result = screen(home=home, audit_id=audit_id, day=day, **opts)
    if result["sha256"] != digest:
        raise ValueError("history registration changed during read")
    # Never cache private exception details, e.g. a failed registration's local path.
    return {k: result[k] for k in ("items", "sources", "counts", "market", "lookback")}


class HistoryViews:
    """Cache immutable calculations only. Read registration status afresh on every request."""

    def __init__(self, home=DEFAULT_HOME):
        self.home = Path(home).resolve()
        self._lock = Lock()
        self._catalog = lru_cache(maxsize=2)(_catalog)
        self._read = lru_cache(maxsize=6)(_read)

    def get(self, slug, params):
        params = _filters(slug, params)
        try:
            return self._get(slug, params)
        except OSError:
            raise ValueError("history audit or source unavailable, check the registered release") from None

    def _get(self, slug, params):
        state = _state(self.home)
        chosen = params.get("audit_id") or state.get("current")
        report = _accepted_report(self.home, chosen)
        release = report["release"]
        path, digest = Path(release["source_file"]), release["sha256"]
        warnings = []
        if state["current"] != state["last_attempt"]:
            failed = identity(state["last_attempt"])
            warnings.append(f"latest audit {failed} failed, using an earlier verified snapshot")
        if chosen != state["current"]:
            warnings.append("pinned audit, not the current registration")

        # FINOS may open multiple tabs at once. Avoid redundant full-file digest checks.
        with self._lock:
            fingerprint = _fingerprint(path)
            names, splits = self._catalog(path, digest, fingerprint)
            if slug != "quality":
                day = params.get("date")
                market = params.get("market", "KR") if slug == "market" else None
                listing = params.get("listing", "3011") if slug == "security" else None
                data = self._read(self.home, chosen, digest, fingerprint, day, market, listing)
            if _fingerprint(path) != fingerprint:
                raise ValueError("history snapshot changed during read, run a fresh audit")

        if slug == "quality":
            view = _quality(report, names, params)
        elif slug == "market":
            view = _market(data, names, params)
        else:
            view = _security(data, names, splits, listing, release["flags"])
        common = {k: release[k] for k in ("snapshot_id", "sha256", "updated_utc", "first_seen_at", "through")}
        status = view.get("status", report["status"])
        if status == "ok" and warnings:
            status = "review"
        return deepcopy({
            **common, **view, "slug": slug, "audit_id": chosen, "checked_at": report["checked_at"],
            "audit_status": report["status"], "status": status, "warnings": warnings,
            "data_kind": "historical", "retrospective_only": True,
        })
