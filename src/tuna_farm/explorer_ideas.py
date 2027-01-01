"""Read-only summaries for the authenticated product-development workspace."""

import re
from collections import Counter

from . import development_workspace as development
from . import (
    idea_inbox,
    lab,
    lab_log,
    product_ideas,
    proposal_score,
    theme_cases,
    theme_lab,
    workflow_research,
)

_FIELDS = {
    "inbox": {"kind", "query", "version"},
    "strategy": {"version"},
    "validation": {"version", "experiment_id"},
    "incubation": {"version", "experiment_id"},
    "verdict": {"version", "experiment_id"},
}
_STAMP = ("title", "owner", "version", "recorded_at")


def _pick(row, *keys):
    return {key: row.get(key, "") for key in keys}


def _summary(key, versions, row):
    return {
        "id": key, **_pick(row, *_STAMP, "investor_value", "next_check"),
        "missing": [name for field, name in development._REQUIRED.items() if not row[field]],
        "versions": [_pick(v, *_STAMP) for v in reversed(versions.values())],
    }


def _status(study):
    if "retired" in study:
        return "고정안 중단"
    if "design_failed" in study:
        return "설계 실패"
    for row in reversed(study["events"]):
        if row["event"] in ("oos_failed", "forward_failed"):
            return "미사용 구간 검증 실패" if row["event"] == "oos_failed" else "후속 관측 실패"
        if row["event"] == "forward" and study["idea"]["data_kind"] != "live":
            return "후속 관측 반영"
        if row["event"] in ("oos", "forward", "freeze"):
            return development._OPERATIONS[row["event"]]
    statuses = {m["status"] for m in study["methods"].values()}
    if not statuses or statuses.intersection(("pending", "started")):
        return "후보 계산 대기"
    if "scored" in statuses:
        return "방법론 검토"
    return "후보 계산 실패" if statuses == {"failed"} else "선택 가능 후보 없음"


def _experiments(desk, key, ref, experiment):
    path = development._lab_path(desk)
    studies = []
    if path.is_file():
        # Replay the same events as development._studies without recomputing risk statistics.
        for kind in development._KINDS:
            for s in lab._studies(lab_log.history(path, kind, experiment or None)).values():
                if s["idea"]["idea_id"] == key and ref in s["idea"].get("resource_refs", []):
                    studies.append(s)
    if experiment:
        studies = [development._experiment(studies, experiment)]
    return [{"id": s["experiment_id"], "status": _status(s), "kind": development._KINDS[s["idea"]["data_kind"]],
             "as_of": s["idea"]["as_of"], "recorded_at": s["registration"]["recorded_at"],
             "method_id": s.get("freeze", {}).get("method_id", "")}
            for s in sorted(studies, key=lambda s: s["registration"]["recorded_at"], reverse=True)]


def _selected(desk, key, versions, version, experiment):
    row = development._select(versions, version or max(versions))
    ref = development._draft_ref(row)
    reviews = [{"label": development._VERDICTS[r["verdict"]], "owner": r["actor"],
                **_pick(r, "independent", "rationale", "next_check", "recorded_at", "experiment_id")}
               for r in reversed(development.review_history(desk)) if r["idea_id"] == key and r["draft_ref"] == ref]
    scores = [{"owner": r["actor"], **_pick(r, "total", "band", "next_check", "recorded_at")}
              for r in reversed(proposal_score.history(desk, key, row["version"])) if r["draft_ref"] == ref]
    return {**_summary(key, versions, row), **_pick(row, *development._OUTLINE, "brand"),
            "experiments": _experiments(desk, key, ref, experiment), "reviews": reviews, "scores": scores}


def _theme_rows(batch, rows, key):
    if not batch:
        return []
    # A dated preview remains readable after a Notion edit. Only its current,
    # unambiguous source and guide may be used to create a new proposal.
    versions = {s["source_id"]: s["version"] for s in rows}
    guide = batch["guide"]
    current = versions.get(guide["source_id"]) == guide["version"]
    counts = Counter(c["code"] for c in batch["cases"])
    themes = []
    for case in sorted(batch["cases"], key=lambda c: -c["score"]):
        if key and case["code"] != key:
            continue
        source = case["source"]
        valid = current and counts[case["code"]] == 1 and versions.get(source["source_id"]) == source["version"]
        themes.append({
            **_pick(case, "code", "title", "status", "gate"), "as_of": batch["as_of"],
            "summary": case["proposal"]["investor_value"], "next_check": case["proposal"]["next_check"],
            "observation": theme_cases._short(case), "ref": theme_cases._token(batch, case) if valid else "",
            "draft": _pick(case["proposal"], "title", *development._OUTLINE) if valid else {},
        })
    return themes


def _source_rows(desk, batch, rows, kind, key, query):
    codes = {}
    try:
        # Filtering the inbox hides the draft list, not the links from matched
        # Notion sources to their dated investigations.
        if not key and (kind == "theme" or query and kind == "all"):
            batch = theme_cases._batch(desk)
        if batch:
            codes = {c["source"]["version"]: c["code"] for c in batch["cases"]}
        plan = theme_lab.tasks(theme_lab.home(desk.team_home))
        if plan["batch"] == (batch["id"] if batch else ""):
            codes.update({j["version"]: j["code"] for j in plan["jobs"] if not j["original"]})
    except (OSError, ValueError, KeyError, TypeError):
        pass  # The optional investigation queue does not determine Notion eligibility.
    # Citation IDs must be unambiguous even outside the active search.
    refs = Counter(workflow_research._ref(s) for s in rows)
    if query and not key:
        rows = idea_inbox.read(desk.inbox_path, query)
    result = []
    for source in rows:
        code = codes.get(source["version"], "")
        if kind not in ("all", source["kind"]) or key and code != key:
            continue
        ref = workflow_research._ref(source)
        result.append({**_pick(source, "kind", "title", "status", "summary", "date", "edited_at", "captured_at"),
                       "next_check": source["next"], "code": code, "ref": ref if refs[ref] == 1 else ""})
    return result


def project(desk, slug, params):
    """Expose only the rows permitted by the same selection as the detailed report."""
    if (not development._team(desk) or slug not in _FIELDS or not isinstance(params, dict)
            or params.keys() - _FIELDS[slug] - {"idea_id", "theme"}
            or not all(isinstance(v, str) for v in params.values())
            or params.get("theme", "") not in ("", "dark", "light")
            or params.get("kind", "all") not in ("all", *workflow_research._KINDS)):
        raise ValueError("신상품 개발 조회 조건 확인 필요")
    key = product_ideas._text(params.get("idea_id", ""), 96, optional=True)
    query = product_ideas._text(params.get("query", ""), 256, optional=True)
    kind = params.get("kind", "all")
    version, experiment = params.get("version", ""), params.get("experiment_id", "").strip()
    result = {"themes": [], "sources": [], "ideas": [], "selected": None}
    candidate = re.fullmatch("T[0-9]{2}|N[0-9A-F]{10}", key.upper())
    if (not key or candidate) and (version or experiment):
        return result
    if key and not candidate:
        versions = development._ideas(desk).get(key)
        if versions:
            result["selected"] = _selected(desk, key, versions, version, experiment)
        return result
    if not key:
        for idea, versions in development._ideas(desk).items():
            if versions and (not query or any(product_ideas._matches(v, query, idea) for v in versions.values())):
                result["ideas"].append(_summary(idea, versions, versions[max(versions)]))
    batch = theme_cases._batch(desk) if key or (not query and kind == "all") else None
    if batch or slug == "inbox" or candidate:
        rows = idea_inbox.read(desk.inbox_path)
        result["themes"] = _theme_rows(batch, rows, key.upper())
        if slug == "inbox" or candidate:
            result["sources"] = _source_rows(desk, batch, rows, kind, key.upper(), query)
    return result
