"""Read-only, selection-bound data for the local Explorer management views."""

import sqlite3

from . import development_workspace, fund_render, managed_workspace, research_render
from .display_names import display_name
from .research_desk import PHASES, _history

_PRODUCTS = {"brief", "funds", "issuer", "postlaunch"}
_CASES = {"evidence", "report", "decision", "followup"}


def _quote(row):
    # Market prices in the issuer chart are not verified exchange closes.
    return {"date": row["date"], "nav": row.get("nav"), "close": row.get("verified_close"),
            "premium_bps": row.get("premium_bps") if row.get("verified_close") is not None else None}


def _product(positions, nav, run_id, window):
    if any(positions[k] != nav[k] for k in ("fund_id", "scope", "run_id", "sha256", "snapshot_date", "as_of")):
        raise ValueError("공시 버전 불일치")
    public = positions["scope"] == "public"
    review = positions["review"]
    components = positions["basket"] if public else review["holdings"]
    rows = [{"id": r["security_id"], "name": display_name(r.get("name"), r["security_id"]),
             "weight": r["weight" if public else "fund_weight"]} for r in components]
    check = positions["market_check"]
    series = [_quote(r) for r in nav["nav"]]
    series.extend(_quote({"date": day}) for day in check["missing_nav"])
    series.sort(key=lambda r: r["date"])
    if window != "all":
        series = series[-int(window):]
    fund = {"id": positions["fund_id"], "name": positions["fund_name"], "strategy": positions["strategy"],
            "benchmark": positions["benchmark_name"], "currency": positions["currency"], "scope": positions["scope"],
            "status": positions["status"], "data_kind": positions["data_kind"],
            "stage": "monitor", "stage_label": PHASES["monitor"], "run_id": run_id,
            "disclosure_id": positions["run_id"], "as_of": positions["as_of"], "date": positions["snapshot_date"],
            "listing_date": positions["listing_date"], "stale": positions["stale"] or positions["history_stale"],
            "pinned": positions["pinned"]}
    return {"fund": fund, "latest": _quote(nav["latest"]), "nav": series, "missing_nav": check["missing_nav"],
            "component_kind": "basket" if public else "holdings",
            "components": sorted(rows, key=lambda r: -r["weight"]),
            "checks": {"matched": check["matched"], "sessions": check["sessions"], "gaps": len(check["missing_nav"]),
                       "issues": len(review["issues"]), "mismatches": len(check["mismatches"]),
                       "unconfirmed": len(check["unconfirmed_closes"]), "off_calendar": len(check["off_calendar"])}}


def _counts(rows):
    return {"total": len(rows), "pending": sum(not r["reviews"] for r in rows),
            "missing": sum(not r["outcomes"] for r in rows), "reported": sum(bool(r["outcomes"]) for r in rows),
            "revisit": sum(bool(r["reviews"]) and r["reviews"][-1]["verdict"] != "checked" for r in rows)}


def _records(desk, ticker, rows):
    decisions, outstanding = [], []
    runs = desk.catalog[ticker]["runs"]
    for row in reversed(rows):
        snapshot = row["snapshot"]
        stage = snapshot["stage"]
        review = row["reviews"][-1]["verdict"] if row["reviews"] else "pending"
        done = review == "checked" and bool(row["outcomes"])
        if review == "checked":
            status = "결과 기록" if done else "결과 미기록"
        else:
            status = "독립 검토 대기" if review == "pending" else research_render._VERDICTS[review]
        item = {k: row[k] for k in ("id", "owner", "choice", "next_check", "run_id", "as_of", "recorded_at")}
        item.update(stage=stage, stage_label=PHASES[stage], data_kind=snapshot["data_kind"],
                    can_open=runs.get(stage) == row["run_id"], status=status, review=review,
                    outcomes=len(row["outcomes"]))
        decisions.append(item)
        if not done:
            outstanding.append(item)
    return {"counts": _counts(rows), "decisions": decisions, "open": outstanding}


def _team(desk, fund, counts):
    # Read one summary for the whole cohort, rather than rebuilding every replay.
    summary = desk._data("funds", {"fund_id": fund["id"], "view": "summary"})
    if summary["run_id"] != fund["disclosure_id"]:
        raise ValueError("상품 목록과 공시 버전 불일치")
    team = []
    for row in summary["funds"]:
        ticker = row["fund_id"]
        item = {"id": ticker, "name": row["fund_name"], "strategy": row["strategy"],
                "status": row["status"], **_quote(row["latest"])}
        try:
            item.update(counts if ticker == fund["id"] else _counts(_history(desk.path, ticker)))
        except (ValueError, KeyError, OSError, sqlite3.Error):
            item.update(dict.fromkeys(counts))  # Unverified history must not become zero.
        team.append(item)
    return team


def project(desk, slug, params):
    """Called only after Explorer validates the active widget and its selectors."""
    if not development_workspace._team(desk) or slug not in _PRODUCTS | _CASES | {"history"}:
        return {}
    ticker = params.get("fund_id")
    if not ticker or ticker not in desk.catalog:
        return {}
    if slug == "history":
        data = desk._data(slug, params)
        return {"fund": {"id": ticker, "name": data["fund_name"]}, **_records(desk, ticker, data["decisions"])}
    if slug in _CASES:
        # Never use current fund data to fill in a historical proposal or simulation.
        stage = params.get("stage") or "monitor"
        data = desk._data("evidence" if slug == "evidence" else "followup", params)
        summary = data["summary"]
        if (summary["fund_id"] != ticker or summary["stage"] != stage
                or summary["run_id"] != desk.catalog[ticker]["runs"][stage]):
            raise ValueError("상품과 검토 단계 불일치")
        fund = {k: summary[k] for k in ("strategy", "currency", "stage", "data_kind", "as_of", "run_id")}
        fund.update(id=ticker, name=data["fund_name"], scope=data["scope"], stage_label=PHASES[summary["stage"]],
                    benchmark=summary["benchmark_id"], stale=data.get("stale", False), pinned=data.get("pinned", False))
        rows = _history(desk.path, ticker, summary["run_id"]) if slug == "evidence" else data["decisions"]
        return {"fund": fund, "summary": summary, **_records(desk, ticker, rows)}

    if slug == "funds":
        if params.get("view", "summary") not in {"summary", "positions", "nav"}:
            raise ValueError("공시 조회 범위 확인 필요")
        window = fund_render.nav_window(params)[0] if params.get("view") == "nav" else "252"
        disclosure = params.get("run_id") or None
        positions = desk.sources.fund_view(ticker, "positions", disclosure)
        nav = desk.sources.fund_view(ticker, "nav", disclosure)
        # An alternate disclosure does not own the registered review run.
        run = desk.catalog[ticker]["runs"]["monitor"] if positions["run_id"] == desk.sources.snapshot_id else None
        return _product(positions, nav, run, window)

    extra = {"brief": (), "issuer": ("study_days", "issuer"), "postlaunch": ("study_days",)}
    managed_workspace._selection(desk, params, *extra[slug])
    context = desk._select(ticker, "monitor")
    result = _product(context["fund"], context["nav"], context["run"]["run_id"], "252")
    if slug == "brief":
        records = desk._data("history", {"fund_id": ticker})["decisions"]
        result.update(_records(desk, ticker, records))
        result["windows"] = len(context["event"]["windows"]) if context["event"] else 0
        try:
            result["team"] = _team(desk, result["fund"], result["counts"])
        except (ValueError, KeyError, OSError, sqlite3.Error):
            result["team"] = []
    return result
