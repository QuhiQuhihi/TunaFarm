"""Bind Explorer controls to the placed team widgets and their existing save forms."""

import sqlite3

from . import development_workspace as development
from . import (
    explorer_ideas,
    external_peers,
    history_finos,
    workflow_research,
)
from .analysis import identity
from .workflow_workspace import _PREFIX, DEVELOP

_REQUESTS = {
    "market_atlas": {"op"},
    "theme_context": {"op", "idea_id", "version", "seeds"},
    "neighbors": {"op", "as_of", "snapshot", "window", "seeds", "symbols", "query", "seed_pct"},
    "stocks": {"op", "as_of", "snapshot", "window", "query"},
    "save_basket": {"op", "values", "confirm"},
    "catalog": {"op"},
    "prefill": {"op", "idea_id", "version"},
    "view": {"op", "widget", "params"},
    "submit": {"op", "widget", "params", "form", "values", "confirm"},
}
_INVALID = "화면과 입력 항목을 다시 확인하세요."
_LOOKUPS = {"market": "ETF 거래량", "quality": "데이터 품질"}
# FINOS keeps its experimental and review tools. Only these placements are
# available to Explorer, for both catalog discovery and direct requests.
_WIDGETS = {"inbox", "venture", "strategy", "patterns", "timing", "peers", "knowledge", "filings"}


def _overview(desk, slug, params):
    """Use the same authenticated selection for the cards and their supporting evidence."""
    if slug in {"inbox", "strategy"}:
        result = explorer_ideas.project(desk, slug, params)
        record = result.get("selected")
        if slug == "strategy" and record and record.get("basket", {}).get("seeds"):
            from . import strategy_brief, theme_backtest
            basket = _revision(desk, record["id"], record["version"])["basket"]
            try:
                study = theme_backtest.analyze(basket)
            except ValueError as exc:
                record["study_error"] = str(exc)
            else:
                record.update(study=study, brief=strategy_brief.build(study))
        return result
    if slug == "knowledge":
        query = params.get("query", "").strip().casefold()
        notes = [n for n in reversed(workflow_research._notes(desk))
                 if query in " ".join(map(str, n.values())).casefold()]
        return {"notes": [{k: row[k] for k in ("experiment_id", "actor", "question", "recorded_at",
                                               "finding", "challenge", "next_check")} for row in notes]}
    if slug == "peers":
        terms = [s.strip().casefold() for s in params.get("peer", "").split(",") if s.strip()]
        return {"peers": [{"id": key, **profile} for key, profile in external_peers._profiles().items()
                          if not terms or any(t in " ".join((key, profile["name"], profile["style"],
                                                            profile["method"])).casefold() for t in terms)]}
    return {}


def _fields(values, names):
    if (not isinstance(values, dict) or values.keys() - names
            or not all(isinstance(v, str) and "\0" not in v for v in values.values())):
        raise ValueError(_INVALID)
    return values


def _revision(desk, key, version):
    if not isinstance(key, str) or type(version) not in (str, int):
        raise ValueError("아이디어 ID와 제안 버전을 확인하세요.")
    versions = development._ideas(desk).get(key, {})
    return development._select(versions, max(versions, default=0) if version == "" else version)


class ExplorerWorkspace:
    """A server-selected analyst, without any generic route or agent access."""

    def __init__(self, desk, owner="local-analyst"):
        if not development._team(desk):
            raise ValueError("팀 연구 작업공간을 확인하세요.")
        self.desk = desk
        self.owner = identity(owner)
        self.widgets = {}
        self.tabs = []
        for app in desk.discovery["/apps.json"]:
            if app["name"] != DEVELOP:
                continue
            for tab in app["tabs"].values():
                placed = []
                for item in tab["layout"]:
                    slug = item["i"].removeprefix(_PREFIX)
                    if slug not in _WIDGETS:
                        continue
                    widget = desk.discovery["/widgets.json"][item["i"]]
                    self.widgets[slug] = widget
                    fields = [{k: v for k, v in p.items() if k != "endpoint"} for p in widget["params"]]
                    if slug == "inbox":
                        fields.append({"paramName": "version", "label": "제안 버전", "type": "text", "value": ""})
                    placed.append({"id": slug, "name": widget["name"], "description": widget["description"],
                                   "params": fields})
                if tab["id"] == "compare":
                    # Market lookups use the price registry directly. No fund or reviewed run is required.
                    selectors = history_finos.view_params()
                    for slug, label in _LOOKUPS.items():
                        fields = [*selectors[slug], history_finos._field("audit_id", "검증 ID · 선택")]
                        self.widgets[slug] = {"params": fields}
                        placed.append({"id": slug, "name": label, "description": label, "params": fields})
                if placed:
                    self.tabs.append({"id": tab["id"], "name": tab["name"], "widgets": placed})

    def handle(self, request):
        op = request.get("op") if isinstance(request, dict) else None
        if not isinstance(op, str) or op not in _REQUESTS or request.keys() - _REQUESTS[op]:
            raise ValueError(_INVALID)
        if op == "market_atlas":
            from .explorer_atlas import load_atlas
            return {"atlas": load_atlas()}
        if op in ("stocks", "save_basket", "theme_context", "neighbors"):
            from . import timing_discovery
            if op == "theme_context":
                key, version = request.get("idea_id", ""), request.get("version", "")
                if not isinstance(key, str) or not isinstance(version, str) or (version and not key):
                    raise ValueError(_INVALID)
                row = _revision(self.desk, key, version) if key else None
                return timing_discovery.context(self.desk, row, request.get("seeds"))
            if op == "neighbors":
                return timing_discovery.neighbors(self.desk, request)
            if op == "stocks":
                return timing_discovery.screen(self.desk, request.get("as_of"), request.get("snapshot"),
                                               request.get("window"), request.get("query", ""))
            return timing_discovery.save(self.desk, self.owner, request)
        if op == "catalog":
            ideas = [{"id": key, "title": versions[max(versions)]["title"], "version": max(versions),
                      "versions": list(versions), "titles": {str(v): row["title"] for v, row in versions.items()}}
                     for key, versions in development._ideas(self.desk).items() if versions]
            return {"tabs": self.tabs, "ideas": ideas, "owner": self.owner}
        if op == "prefill":
            key = request.get("idea_id")
            row = _revision(self.desk, key, request.get("version", ""))
            # Each citation must be explicitly chosen and rechecked on save.
            fields = {k: row.get(k, "") for k in ("title", *development._OUTLINE, "brand")}
            return {"values": {**fields, "idea_id": key, "source_ref": ""}, "version": row["version"]}

        slug = request.get("widget")
        if not isinstance(slug, str) or slug not in self.widgets:
            raise ValueError(_INVALID)
        widget = self.widgets[slug]
        names = {p["paramName"] for p in widget["params"] if p["type"] != "form"}
        if slug == "inbox":
            names.add("version")
        params = _fields(request.get("params", {}), names | {"theme"})
        if params.get("theme", "") not in ("", "dark", "light"):
            raise ValueError(_INVALID)
        if op == "view":
            if slug == "strategy":
                key = params.get("idea_id", "").strip()
                if not params.get("version") and key in development._ideas(self.desk):
                    params = {**params, "version": str(_revision(self.desk, key, "")["version"])}
            if slug == "timing":
                from . import timing_view
                return timing_view.view(self.desk, params)
            if slug in _LOOKUPS:
                return {"html": history_finos.read_view(history_finos._HTML + slug, params, self.desk.markets),
                        "overview": {}}
            if slug == "knowledge":
                result = {"html": workflow_research.knowledge(self.desk, params, include_management=False)}
            else:
                # The original inbox contains the entire history, including earlier versions.
                original = {k: v for k, v in params.items() if slug != "inbox" or k != "version"}
                result = {"html": self.desk.get("/" + widget["endpoint"], original)}
            if 'role="alert">조회 보류' not in result["html"]:
                try:
                    result["overview"] = _overview(self.desk, slug, params)
                except (ValueError, OSError, KeyError, TypeError, ArithmeticError, sqlite3.Error):
                    # A missing optional source must not hide the primary report or its warnings.
                    result["overview_unavailable"] = True
            return result
        form = next((p for p in widget["params"]
                     if p["type"] == "form" and p["paramName"] == request.get("form")), None)
        if not form or request.get("confirm") is not True:
            raise ValueError("저장할 양식과 저장 버튼을 확인하세요.")
        return self._submit(form, params, request.get("values"))

    def _submit(self, form, params, values):
        names = {p["paramName"] for p in form["inputParams"] if p["type"] != "button"}
        values = _fields(values, names)
        route = "/" + form["endpoint"].format(**params)
        if route not in self.desk.write_routes:
            raise ValueError(_INVALID)
        ticker, stage, action = self.desk.write_routes[route]
        if ticker or stage or action not in ("ideas", "note"):
            raise ValueError(_INVALID)
        idea = params.get("idea_id", "").strip()
        if action == "ideas" and idea and values.get("idea_id", "").strip():
            if values["idea_id"].strip() != idea:
                raise ValueError("화면과 같은 아이디어 ID를 선택하세요.")
            return workflow_research.save_proposal(self.desk, self.owner, {**values, "save_record": True},
                                                   base_version=params.get("version", ""))
        return self.desk.submit(self.owner, route, {**values, "save_record": True})
