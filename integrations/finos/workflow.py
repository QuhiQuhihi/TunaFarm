"""Upgrade only the two locally bookmarked, owner-only FINOS layouts.

Run with PYTHONPATH=src and the new workspace backend on loopback. Default is
a dry run. The FINOS API retains source credentials and dashboard ownership.
"""
import argparse
import json
import time
from contextlib import closing
from copy import deepcopy
from http.client import HTTPConnection
from http.cookies import SimpleCookie
from pathlib import Path
from uuid import UUID, uuid4

from tuna_farm.research_desk import HOME
from tuna_farm.workflow_workspace import DEVELOP, MANAGE, default_home

_URL = "http://localhost:7798/"
_WEB = "http://localhost:3000"
_COLORS = ("#00B5E2", "#EF6689", "#57BD95")
_LOGIN = Path(__file__).resolve().parents[2] / "runs/checks/finos/test-login.json"


def _request(port, path, headers, body=None):
    with closing(HTTPConnection("127.0.0.1", port, timeout=20)) as client:
        client.request("GET" if body is None else "POST", "/" + path,
                       None if body is None else json.dumps(body).encode(), headers=headers)
        reply = client.getresponse()
        if not 200 <= reply.status < 300:
            raise ValueError(f"Local FINOS request failed ({reply.status})")
        if path == "app/login":
            jar = SimpleCookie()
            for value in reply.headers.get_all("Set-Cookie", []):
                jar.load(value)
            headers["Cookie"] = "; ".join(f"{k}={v.value}" for k, v in jar.items())
        return json.loads(reply.read())


def _param(p, index):
    value = {"multiple": False, "multiSelect": False, "show": True, "hidden": False,
             "value": None, "options": [], "row": index // 4, **deepcopy(p)}
    if p["type"] == "form":
        if not p["endpoint"].startswith("tuna-farm/desk/"):
            raise ValueError("Unknown form destination")
        value["endpoint"] = _URL + p["endpoint"]
    return value


def layout(original, app, widgets, source):
    """Build the saved FINOS representation without copying parameter values or cached results."""
    doc = deepcopy(original)
    data = doc["data"]
    if doc.get("isShared") or doc.get("isFolder") or data.get("storedFileUUIDs"):
        raise ValueError("Expected an unshared dashboard without file attachments")
    old = data["widgets"]
    if any(w.get("sourceId") != source["uuid"] or not w["widgetId"].startswith("tuna_farm_desk_")
           for w in old if w["widgetId"] != "navigation_bar"):
        raise ValueError("This layout contains unrelated widgets")
    nav, = [w for w in old if w["widgetId"] == "navigation_bar"]
    tabs = app["tabs"]
    nav["innerTab"] = next(iter(tabs))
    nav["storage"] = {"tabs": [{"id": key, "name": page["name"]} for key, page in tabs.items()], "params": {}}
    groups, links = [], {}
    for n, g in enumerate(app["groups"]):
        group_id = str(uuid4())
        groups.append({"id": group_id, "color": _COLORS[n], "name": g["name"], "type": "param",
                       "groupById": g["paramName"], "value": g["defaultValue"]})
        for wid in g["widgetIds"]:
            links.setdefault(wid, {})[g["paramName"]] = group_id
    instances, grid = [], {}
    stamp = time.time_ns() // 1_000_000
    for tab, spec in tabs.items():
        grid[tab] = [{"i": nav["id"], "x": 0, "y": 0, "w": 40, "h": 2, "minW": 40, "minH": 2,
                      "maxH": 2, "moved": False, "static": True}]
        for entry in spec["layout"]:
            wid, key = entry["i"], str(uuid4())
            w = widgets[wid]
            if not w["endpoint"].startswith("finos/desk/") or not w["disableRetrievalForCopilot"]:
                raise ValueError("Unexpected widget scope")
            params = [_param(p, i) for i, p in enumerate(w["params"])]
            instances.append({"id": key, "widgetId": wid, "name": w["name"], "showTitle": True, "type": "html",
                              "description": w["description"], "innerTab": tab, "disableRetrievalForCopilot": True,
                              "storage": {"params": {p["paramName"]: p["value"] for p in params}}, "external": True,
                              "params": params, "staleTime": 1000, "refetchInterval": 900000, "runButton": False,
                              "exportable": False, "category": w["category"], "subCategory": w["subCategory"],
                              "connectionType": "advanced-backend", "endpoint": {"url": _URL + w["endpoint"],
                                                                                 "method": "GET"},
                              "data": {}, "source": ["Tuna Farm"], "sourceId": source["uuid"], "sourceName": source["name"],
                              "isMinimized": False, "originalH": entry["h"], "paramGroups": links.get(wid, {}),
                              "refreshQuery": stamp})
            grid[tab].append({"i": key, "x": entry["x"], "y": entry["y"] + 2, "w": entry["w"], "h": entry["h"],
                              "minW": 8, "minH": 4, "moved": False, "static": False})
    data.update(name=app["name"], widgets=[*instances, nav], gridLayout=grid, groups=groups, currentTab=next(iter(tabs)),
                numberOfChanges=data["numberOfChanges"] + 1, lastUpdated=stamp)
    return doc


def _extend_filing_filters(saved, template):
    """Upgrade an existing search in place, retaining selected filters and widget identity."""
    fields = {p["paramName"]: p for p in saved["params"]}
    values = saved["storage"]["params"]
    if len(fields) != len(saved["params"]) or not isinstance(values, dict):
        raise ValueError("Conflicting saved filing filters")
    changed = False
    for param in template["params"]:
        name = param["paramName"]
        if name not in ("filing_mode", "filing_scope", "filing_text", "filing_through"):
            continue
        if name not in fields:
            if name not in ("filing_mode", "filing_scope"):
                raise ValueError("Missing original filing filter")
            saved["params"].append(param)
            values.setdefault(name, param["value"])
            changed = True
            continue
        current = fields[name]
        if current["type"] != param["type"] or current.get("endpoint"):
            raise ValueError("Unexpected saved filing filter")
        if name in ("filing_mode", "filing_scope"):
            if current["options"] != param["options"]:
                raise ValueError("Conflicting saved filing choices")
            continue
        for key in ("label", "description"):
            if current.get(key) != param[key]:
                current[key] = param[key]
                changed = True
    if changed:
        saved["refreshQuery"] = template["refreshQuery"]
    return changed


def add_filings(original, app, widgets, source):
    """Append or extend only the filing search. Retain dashboard IDs, groups and existing values."""
    template = layout(original, app, widgets, source)["data"]
    tab = "filings_m" if app["name"] == MANAGE else "filings"
    widget, = [w for w in template["widgets"] if w["widgetId"] == "tuna_farm_desk_" + tab]
    if not {"filing_mode", "filing_scope"} <= {p["paramName"] for p in widget["params"]}:
        raise ValueError("Restart the workspace with the current filing controls first")
    nav, = [w for w in template["widgets"] if w["widgetId"] == "navigation_bar"]
    entry, = [t for t in nav["storage"]["tabs"] if t["id"] == tab]
    doc = deepcopy(original)
    data = doc["data"]
    bar, = [w for w in data["widgets"] if w["widgetId"] == "navigation_bar"]
    tabs = bar["storage"]["tabs"]
    existing = [w for w in data["widgets"] if w["widgetId"] == widget["widgetId"]]
    if existing or tab in data["gridLayout"] or any(t["id"] == tab for t in tabs):
        if (len(existing) != 1 or sum(t["id"] == tab for t in tabs) != 1
                or existing[0]["innerTab"] != tab or existing[0]["endpoint"] != widget["endpoint"]
                or not existing[0].get("disableRetrievalForCopilot") or existing[0].get("exportable")
                or not any(c["i"] == existing[0]["id"] for c in data["gridLayout"].get(tab, []))):
            raise ValueError("Conflicting filing tab. Existing layout retained.")
        if not _extend_filing_filters(existing[0], widget):
            return doc
    else:
        tabs.append(entry)
        data["widgets"].insert(data["widgets"].index(bar), widget)
        data["gridLayout"][tab] = template["gridLayout"][tab]
    data["numberOfChanges"] += 1
    data["lastUpdated"] = template["lastUpdated"]
    return doc


def migrate(apply=False, *, filings_only=False):
    key = (default_home() / "workspace-manager.key").read_text(encoding="ascii").strip()
    headers = {"X-API-KEY": key}
    if _request(7798, "", headers)["scope"] != "workspace":
        raise ValueError("Start the private workspace first")
    apps = _request(7798, "apps.json", headers)
    widgets = _request(7798, "widgets.json", headers)
    if [a["name"] for a in apps] != [DEVELOP, MANAGE]:
        raise ValueError("Check the registered workspace")
    login = json.loads(_LOGIN.read_text(encoding="utf-8-sig"))
    web = {"X-Workspace-Client": "web", "Origin": _WEB, "Referer": _WEB + "/", "Content-Type": "application/json"}
    owned = _request(8000, "app/login", web, {k: login[k] for k in ("email", "password")})["dash_sync"]["owned"]
    source, = [s for s in _request(8000, "app/data-connectors/api-source", web)
               if s["url"] == _URL and s["name"] == "Tuna Farm Research" and not s["isEntityBackend"]]
    if source["endpointHeaders"] != [{"key": "X-API-KEY", "location": "headers"}]:
        raise ValueError("Unrecognized local connection settings")
    previous, updated = {}, {}
    for role, label, app in zip(("app", "review"), ("Tuna Farm Research", "Tuna Farm Review"), apps, strict=True):
        uid = str(UUID((HOME / f"finos-{role}.id").read_text(encoding="ascii").strip()))
        item = owned[uid]
        doc = item["content"]
        if (item["is_shared"] or not item["creator"] or doc["index"] != uid
                or doc["data"]["name"] not in (label, app["name"])):
            raise ValueError("Verify ownership and the two local dashboard bookmarks")
        previous[uid] = doc
        updated[uid] = (add_filings if filings_only else layout)(doc, app, widgets, source)
        print(app["name"], len(app["tabs"]), "tabs", _WEB + "/app/" + uid + "?tab=" + next(iter(app["tabs"])))
    if not apply or updated == previous:
        return
    root = default_home().parent / "backup"
    root.mkdir(exist_ok=True, parents=True)
    with (root / f"finos-{time.time_ns()}.json").open("x", encoding="utf-8") as stream:
        json.dump(previous, stream, ensure_ascii=False)
    live = _request(8000, "app/dash/sync/owned", web)["owned"]
    if any(live[u]["content"] != previous[u] or live[u]["is_shared"] for u in previous):
        raise ValueError("Dashboard changed during migration")
    if not filings_only:
        endpoint = "app/data-connectors/api-source/" + source["uuid"]
        _request(8000, endpoint, web, {"name": source["name"], "url": _URL,
                                       "endpointHeaders": [{"key": "X-API-KEY", "value": key, "location": "headers"}]})
    _request(8000, "app/dash/sync", web, {"items": updated})
    saved = _request(8000, "app/dash/sync/owned", web)["owned"]
    for u, expected in updated.items():
        actual = saved[u]["content"]["data"]
        if any(actual[k] != expected["data"][k] for k in ("name", "gridLayout", "widgets", "groups", "currentTab")):
            raise ValueError("Saved dashboard differs from its template")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Back up and rebuild only the two local dashboards")
    parser.add_argument("--add-filings", action="store_true", help="Append or extend the filing tab, preserving layout and filters")
    options = parser.parse_args()
    migrate(options.apply, filings_only=options.add_filings)
