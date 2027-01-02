"""Read-only summaries for the authenticated product-development workspace."""

import re
from collections import Counter
from unicodedata import normalize

from . import development_workspace as development
from . import (
    idea_candidates,
    idea_inbox,
    lab,
    lab_log,
    periods,
    product_ideas,
    proposal_score,
    theme_cases,
    theme_lab,
    theme_markets,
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
    summary = {
        "id": key, **_pick(row, *_STAMP, "investor_value", "next_check"),
        "missing": [name for field, name in development._REQUIRED.items() if not row[field]],
        "versions": [_pick(v, *_STAMP) for v in reversed(versions.values())],
    }
    if basket := row.get("basket"):
        summary["basket"] = {"as_of": basket["as_of"], "period": periods.basket_label(basket["window"]),
                             "members": [_pick(m, "symbol", "name") for m in basket["members"]]}
        if "atlas_origin" in basket:
            summary["basket"]["atlas_origin"] = basket["atlas_origin"]
        if basket.get("method") in workflow_research._STOCK_METHODS:
            summary["basket"]["market"] = theme_markets.market(basket["snapshot"])
            if summary["basket"]["market"] != "us":
                summary["basket"]["period"] = f'{basket["window"]}거래일'
            summary["basket"].update(_pick(basket, "method", "seeds", "window", "tracking_error",
                                            "start", "market_corr", "eligible"))
        if basket.get("method") in workflow_research._WEIGHTED_METHODS:
            summary["basket"].update(_pick(basket, "weighting", "seed_pct", "weights", "equal_te", "optimized_te"))
    return summary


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
             "methods": list(s["methods"]), "observations": len(s["forward"]),
             "next_step": "" if "retired" in s or "design_failed" in s else
                          "forward" if "oos" in s else "oos" if "freeze" in s else "design",
             "method_id": s.get("freeze", {}).get("method_id", "")}
            for s in sorted(studies, key=lambda s: s["registration"]["recorded_at"], reverse=True)]


def _selected(desk, slug, key, versions, version, experiment):
    row = development._select(versions, version or max(versions))
    selected = {**_summary(key, versions, row), **_pick(row, *development._OUTLINE, "brand")}
    if slug in ("inbox", "strategy"):
        return selected
    ref = development._draft_ref(row)
    reviews = [{"label": development._VERDICTS[r["verdict"]], "owner": r["actor"],
                **_pick(r, "independent", "rationale", "next_check", "recorded_at", "experiment_id")}
               for r in reversed(development.review_history(desk)) if r["idea_id"] == key and r["draft_ref"] == ref
               and (not experiment or not r.get("experiment_id") or r["experiment_id"] == experiment)]
    scores = [{"owner": r["actor"], **_pick(r, "total", "band", "next_check", "recorded_at")}
              for r in reversed(proposal_score.history(desk, key, row["version"])) if r["draft_ref"] == ref]
    return {**selected, "experiments": _experiments(desk, key, ref, experiment), "reviews": reviews, "scores": scores}


def _link(source, origins):
    """Expose an opaque idea selection, never the team's external source ID."""
    if source["kind"] not in ("theme", "task"):
        return {}
    linked = origins.get(source["source_id"], [])
    if len(linked) > 1:
        return {"idea_id": "", "saved": False, "choices": linked}
    return {"idea_id": linked[0] if linked else product_ideas.theme_id(source), "saved": bool(linked)}


def _origins(ideas):
    return product_ideas.theme_origins((idea, versions[min(versions)])
                                       for idea, versions in ideas.items() if versions)


def intake_choices(desk, query=""):
    """Current, unambiguous task and theme selections for the private basket editor."""
    if not development._team(desk):
        raise ValueError("팀 연구 화면에서 원본을 선택하세요.")
    query = product_ideas._text(query, 256, optional=True)
    terms = re.findall(r"[^\W_]+", normalize("NFKC", query).casefold())
    rows = idea_inbox.read(desk.inbox_path)
    refs = Counter(workflow_research._ref(row) for row in rows)
    ideas = development._ideas(desk)
    origins = _origins(ideas)
    choices = []
    for row in rows:
        title = re.sub(r"[\W_]+", "", normalize("NFKC", row["title"]).casefold())
        if any(term not in title for term in terms):
            continue
        link = _link(row, origins)
        ref = workflow_research._ref(row)
        if not link.get("idea_id") or refs[ref] != 1:
            continue
        version = str(max(ideas[link["idea_id"]])) if link["saved"] else ""
        choices.append({**_pick(row, "kind", "title"), **link, "ref": ref, "version": version})
    return choices


def demo_choices(desk):
    """Stable example selections only. Never expose an external ID or save on read."""
    if not development._team(desk):
        raise ValueError("팀 연구 화면에서 예시 테마를 선택하세요.")
    return _demos(idea_inbox.read(desk.inbox_path), development._ideas(desk))


def _demos(rows, ideas):
    refs = Counter(workflow_research._ref(row) for row in rows)
    origins = _origins(ideas)
    result = {}
    for ref in workflow_research._DEMO_TITLES:
        choices = []
        for row in workflow_research._demo_sources(ref, rows, ideas):
            if row["kind"] == "demo":
                key, code = product_ideas.theme_id(row), ref
            else:
                key, code = _link(row, origins).get("idea_id"), workflow_research._ref(row)
                if not key or refs[code] != 1:
                    continue
            versions = ideas.get(key, {})
            latest = versions[max(versions)] if versions else {}
            choice = dict(kind=row["kind"], ref=code, saved=bool(latest), idea_id=key,
                          title=latest.get("title", row["title"]), version=str(latest.get("version", "")))
            if seeds := (latest.get("basket") or {}).get("seeds"):
                choice["seeds"] = seeds
            choices.append(choice)
        result[ref.removeprefix("demo-")] = choices
    return result


def _theme_rows(batch, rows, key, origins):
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
            **_pick(case, "code", "title", "status", "gate"), **_link(source, origins), "as_of": batch["as_of"],
            "summary": case["proposal"]["investor_value"], "next_check": case["proposal"]["next_check"],
            "observation": theme_cases._short(case), "ref": theme_cases._token(batch, case) if valid else "",
            "draft": _pick(case["proposal"], "title", *development._OUTLINE) if valid else {},
        })
    return themes


def _source_rows(desk, batch, rows, kind, key, query, origins):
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
                       **_link(source, origins),
                       "next_check": source["next"], "code": code, "ref": ref if refs[ref] == 1 else ""})
    return result


def _curate(desk, result, ideas, key):
    try:
        entries = idea_candidates.read(desk)
    except (OSError, ValueError, TypeError, KeyError):
        entries = {}
        result["candidate_error"] = "아이디어 후보 설정과 대표 종목을 확인하세요."
    if entries is None:
        return
    if key:
        # An explicit research code still opens its own dated evidence.
        for row in result["sources"]:
            idea_id = row.get("idea_id")
            row.update(entries.get(idea_id, {}))
            if row.get("stocks") and row.get("saved"):
                versions = ideas[idea_id]
                result["ideas"].append(_summary(idea_id, versions, versions[max(versions)]))
        return
    result["curated"] = True
    result["demos"] = {}
    result["sources"] = idea_candidates.select(entries, result["sources"], ideas)
    links = {(r["idea_id"], r["code"]) for r in result["sources"] if r.get("kind") == "theme"}
    result["themes"] = [r for r in result["themes"] if (r["idea_id"], r["code"]) in links]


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
    ideas = development._ideas(desk)
    if key and not candidate:
        versions = ideas.get(key)
        if versions:
            result["selected"] = _selected(desk, slug, key, versions, version, experiment)
        return result
    if not key:
        for idea, versions in ideas.items():
            if versions and (not query or any(product_ideas._matches(v, query, idea) for v in versions.values())):
                result["ideas"].append(_summary(idea, versions, versions[max(versions)]))
    batch = theme_cases._batch(desk) if key or (not query and kind == "all") else None
    if batch or slug == "inbox" or candidate:
        rows = idea_inbox.read(desk.inbox_path)
        origins = _origins(ideas)
        if slug == "inbox" and not key:
            result["demos"] = _demos(rows, ideas)
        result["themes"] = _theme_rows(batch, rows, key.upper(), origins)
        if slug == "inbox" or candidate:
            result["sources"] = _source_rows(desk, batch, rows, kind, key.upper(), query, origins)
        if slug == "inbox" and not query and kind == "all":
            _curate(desk, result, ideas, key)
    return result
