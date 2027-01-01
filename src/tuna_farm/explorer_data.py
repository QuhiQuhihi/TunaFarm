"""Read one verified public ACE run for the local ETF explorer."""

import sqlite3
from pathlib import Path

from . import (
    fund_monitor,
    history,
    history_source,
    issuer_research,
    issuer_risk,
    peer_study,
    research_compare,
)
from .display_names import display_name
from .research_desk import HOME

_STUDY_ERRORS = (OSError, ValueError, ArithmeticError, KeyError, TypeError, AttributeError, sqlite3.Error)


def _risk(fund):
    """Keep disclosed rows available if the separate market audit cannot be verified."""
    if fund["stale"] or fund["history_stale"]:
        return None, {}, ["공시 또는 시세 갱신에 실패해 위험 기여도 산출을 보류합니다."]
    try:
        study = issuer_research.study(history.DEFAULT_HOME, HOME, fund, 60)
    except _STUDY_ERRORS:
        return None, {}, ["시세 자료와 공시의 일치 여부를 확인할 수 없어 위험 기여도 산출을 보류합니다."]
    group = study["combined"]
    if group:
        # The issuer engine reports annual volatility in % and contributions in %p.
        group = {**{k: group[k] for k in ("start", "end", "n", "count", "weight")},
                 "volatility": group["volatility"] / 100, "residual": group["residual"] / 100}
    return group, {r["code"]: r for r in study["rows"]}, study["warnings"]


def _peers(fund):
    """Reuse the pilot's cached price panel and preserve failed windows with their reasons."""
    studies = {}
    if fund["fund_id"] not in peer_study.IDEAS:
        return studies, None
    for window in (20, 60, 120):
        try:
            study = peer_study.study(history.DEFAULT_HOME, fund, window, 1)
            if all(p["url"].startswith("https://") for p in study["products"]):
                studies[str(window)] = {k: v for k, v in study.items() if k != "basket"}
        except _STUDY_ERRORS:
            continue
    proposal = peer_study.proposal(fund["fund_id"], fund["fund_name"]) if studies else None
    return studies, proposal


def _fund(fund, comparison):
    group, details, warnings = _risk(fund)
    studies, proposal = _peers(fund)
    basket = []
    for item in sorted(fund["basket"], key=lambda r: r["weight"], reverse=True):
        code = item["security_id"]
        row = details.get(code, {})
        contribution = row.get("krw_contribution") if group else None
        basket.append({"id": code, "name": display_name(item["name"], code), "weight": item["weight"],
                       "asset_type": row.get("asset_type"), "currency": row.get("currency"),
                       "risk": contribution / 100 if contribution is not None else None,
                       "rank": row.get("rank") if contribution is not None else None,
                       "issue": row.get("issue", "")})
    check = fund["market_check"]
    return {
        "id": fund["fund_id"], "name": fund["fund_name"], "isin": fund["isin"],
        "style": comparison["운용 방식"], "benchmark": fund["benchmark_name"], "currency": fund["currency"],
        "date": fund["snapshot_date"], "listing_date": fund["listing_date"],
        "nav": [{"date": r["date"], "nav": r["nav"], "close": r["verified_close"],
                 "premium_bps": r["premium_bps"]} for r in fund["nav"]],
        "missing_nav": check["missing_nav"], "audit_id": check["audit_id"], "listing_id": check["listing_id"],
        "stale": fund["stale"], "history_stale": fund["history_stale"],
        "market_snapshot_id": check["market_snapshot_id"],
        "total": fund["basket_weight_total"], "top3": research_compare.top_three(comparison),
        "basket": basket, "risk": group, "warnings": warnings, "studies": studies, "proposal": proposal,
        "sources": [{k: s[k] for k in ("role", "url", "retrieved_at")} for s in fund["sources"]
                    if s["url"].startswith(("https://papi.aceetf.co.kr/api/funds/", "https://www.aceetf.co.kr/fund/"))],
    }


def _compare(pair):
    warning = research_compare.comparison_warning(pair)
    return {"warning": warning, "message": "" if warning else research_compare.difference(pair)}


def _market_available(funds):
    """Reject a replaced release once, before each study tries to hash the same file."""
    try:
        home = history.DEFAULT_HOME
        state = history._state(home)
        if not state.get("current") or state["current"] != state["last_attempt"]:
            return False
        checks = {(f["market_check"]["audit_id"], f["market_check"]["market_snapshot_id"])
                  for f in funds.values()}
        for audit, snapshot_id in checks:
            release = history._accepted_report(home, audit)["release"]
            path = Path(release["source_file"]).resolve()
            if snapshot_id != release["snapshot_id"] or path.stat().st_size != release["bytes"]:
                return False
            # Reuse the risk reader's verification for this exact file and fingerprint.
            issuer_risk._verify(path, release["sha256"], history_source._fingerprint(path), snapshot_id)
        return history._state(home) == state
    except _STUDY_ERRORS:
        return False


def snapshot():
    """Export public fields only. Weights and risk are fractions, top3 is a percentage."""
    run = fund_monitor.read_run(fund_monitor.PILOT_HOME / "funds")
    if (run["scope"] != "public" or run["data_kind"] != "historical" or run["phase"] != "monitor"
            or any("records_sha256" in f or f["fund_id"] != key for key, f in run["funds"].items())):
        raise ValueError("ACE 공개 공시 자료만 조회할 수 있습니다.")
    flags = {k: run[k] for k in ("scope", "stale", "history_stale")}
    if not flags["stale"] and not flags["history_stale"]:
        flags["history_stale"] = not _market_available(run["funds"])
    rows, funds = {}, []
    for key, data in run["funds"].items():
        fund = {**data, **flags}
        rows[key] = research_compare.project(fund)
        funds.append(_fund(fund, rows[key]))
    comparisons = {key: {other: _compare([row, peer]) for other, peer in rows.items() if other != key}
                   for key, row in rows.items()}
    return {"run_id": run["run_id"], "as_of": run["as_of"], "stale": run["stale"],
            "funds": funds, "comparisons": comparisons}
