"""Bind Explorer controls to the placed team widgets and their existing save forms."""

import sqlite3

from . import development_workspace as development
from . import (
    explorer_ideas,
    explorer_management,
    external_peers,
    journal,
    research_render,
    workflow_research,
)
from .analysis import identity
from .research_desk import PHASES
from .workflow_workspace import _PREFIX, MANAGE

_REQUESTS = {
    "catalog": {"op"},
    "prefill": {"op", "idea_id", "version"},
    "view": {"op", "widget", "params"},
    "submit": {"op", "widget", "params", "form", "values", "confirm"},
}
_INVALID = "화면과 입력 항목을 다시 확인하세요."


def _overview(desk, slug, params):
    """Use the same authenticated selection for the cards and their supporting evidence."""
    if slug in {"inbox", "strategy", "validation", "incubation", "verdict"}:
        return explorer_ideas.project(desk, slug, params)
    if slug in {"brief", "funds", "issuer", "postlaunch", "evidence", "report", "decision", "followup", "history"}:
        return explorer_management.project(desk, slug, params)
    if slug in {"knowledge", "knowledge_m"}:
        query = params.get("query", "").strip().casefold()
        notes = [n for n in reversed(workflow_research._notes(desk))
                 if query in " ".join(map(str, n.values())).casefold()]
        return {"notes": [{k: row[k] for k in ("experiment_id", "actor", "question", "recorded_at",
                                               "finding", "challenge", "next_check")} for row in notes]}
    if slug in {"peers", "peers_m"}:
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


def _funds(desk):
    # WorkflowDesk registered these runs when it pinned the selected research
    # cohort. Reading their timestamps avoids rebuilding every replay on launch.
    if not desk.catalog:
        return []
    runs = {row["id"]: row for row in journal.records(desk.path, kind="run")}
    funds = []
    for ticker, fund in desk.catalog.items():
        stages = []
        for stage, run_id in fund["runs"].items():
            row = runs.get(run_id, {})
            phase = "monitor" if stage == "proposal" else stage
            if row.get("fund_id") != ticker or row.get("phase") != phase:
                raise ValueError("등록된 ETF와 실행 기록을 확인하세요.")
            stages.append({"id": stage, "label": PHASES[stage], "run_id": run_id, "as_of": row["as_of"]})
        funds.append({"id": ticker, "name": fund["name"], "stages": stages})
    return funds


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
            for tab in app["tabs"].values():
                placed = []
                for item in tab["layout"]:
                    slug = item["i"].removeprefix(_PREFIX)
                    widget = desk.discovery["/widgets.json"][item["i"]]
                    self.widgets[slug] = widget
                    fields = [{k: v for k, v in p.items() if k != "endpoint"} for p in widget["params"]]
                    if slug == "inbox":
                        fields.append({"paramName": "version", "label": "제안 버전", "type": "text", "value": ""})
                    placed.append({"id": slug, "name": widget["name"], "description": widget["description"],
                                   "params": fields})
                self.tabs.append({"id": tab["id"], "name": tab["name"], "manage": app["name"] == MANAGE,
                                  "widgets": placed})

    def handle(self, request):
        op = request.get("op") if isinstance(request, dict) else None
        if not isinstance(op, str) or op not in _REQUESTS or request.keys() - _REQUESTS[op]:
            raise ValueError(_INVALID)
        if op == "catalog":
            ideas = [{"id": key, "title": versions[max(versions)]["title"], "version": max(versions),
                      "versions": list(versions), "titles": {str(v): row["title"] for v, row in versions.items()}}
                     for key, versions in development._ideas(self.desk).items() if versions]
            return {"tabs": self.tabs, "funds": _funds(self.desk), "ideas": ideas, "owner": self.owner}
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
        if "fund_id" in names:
            fund = self.desk.catalog.get(params.get("fund_id"))
            if not fund or ("stage" in names and params.get("stage") not in fund["runs"]):
                raise ValueError("ETF와 검토 단계를 확인하세요.")
        if op == "view":
            if slug == "followup":
                # Bind the picker and the report to one dated, verified set of decisions.
                data = self.desk._data(slug, params)
                targets = [{"value": row["id"], "label": f'{PHASES[row["snapshot"]["stage"]]} · '
                            f'{row["choice"][:48]} · {row["owner"]} · {row["id"]}',
                            "independent": row["owner"].casefold() != self.owner.casefold()}
                           for row in reversed(data["decisions"])]
                result = {"html": research_render.render(slug, data, params.get("theme")), "targets": targets}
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
        if ticker and values.get("run_id") != self.desk.catalog[ticker]["runs"][stage]:
            raise ValueError("현재 ETF와 검토 단계의 실행 ID를 확인하세요.")
        idea = params.get("idea_id", "").strip()
        if idea and (action != "ideas" or values.get("idea_id", "").strip()):
            if values.get("idea_id", "").strip() != idea:
                raise ValueError("화면과 같은 아이디어 ID를 선택하세요.")
            if "version" in names:
                selected = _revision(self.desk, idea, params.get("version", ""))
                if values.get("version") != str(selected["version"]):
                    raise ValueError("화면과 같은 제안 버전을 선택하세요.")
        experiment = params.get("experiment_id", "").strip()
        if (experiment and "experiment_id" in names and action != "study"
                and values.get("experiment_id", "") != experiment):
            raise ValueError("화면과 같은 실험 ID를 선택하세요.")
        return self.desk.submit(self.owner, route, {**values, "save_record": True})
