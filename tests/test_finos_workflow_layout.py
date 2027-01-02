"""Test local FINOS migration without sessions, saved user settings or a running browser."""
import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from integrations.finos import workflow
from integrations.finos.workflow import add_filings, layout
from tuna_farm.workflow_workspace import dashboards


class LayoutTests(TestCase):
    def setUp(self):
        self.widgets, self.apps = dashboards({
            "000001": {"name": "시험 상품", "strategy": "passive", "runs": {"monitor": "test-run"}}
        }, False)
        self.source = {"uuid": str(uuid4()), "name": "Tuna Farm Research"}
        self.doc = {"index": str(uuid4()), "isShared": False, "data": {
            "numberOfChanges": 1, "currentTab": "old", "widgets": [
                {"widgetId": "navigation_bar", "id": "bar", "storage": {"tabs": []}},
                {"widgetId": "tuna_farm_desk_overview", "sourceId": self.source["uuid"],
                 "storage": {"params": {"query": "discard cached filters"}}}
            ]}}

    def test_native_groups_layout_and_form_urls(self):
        for app in self.apps:
            before = deepcopy(self.doc)
            result = layout(self.doc, app, self.widgets, self.source)
            self.assertEqual(self.doc, before)
            self.assertEqual(result["index"], self.doc["index"])
            data = result["data"]
            self.assertNotIn("discard cached filters", str(data))
            self.assertEqual(data["currentTab"], next(iter(app["tabs"])))
            group_ids = {g["groupById"]: g["id"] for g in data["groups"]}
            for w in data["widgets"][:-1]:
                self.assertTrue(w["disableRetrievalForCopilot"])
                grid = data["gridLayout"][w["innerTab"]]
                self.assertIn(w["id"], {cell["i"] for cell in grid})
                self.assertEqual(grid[0]["i"], "bar")
                self.assertEqual(w["data"], {})
                for p in w["params"]:
                    name = p["paramName"]
                    if name in group_ids:
                        self.assertEqual(w["paramGroups"][name], group_ids[name])
                    if p["type"] == "form":
                        self.assertTrue(p["endpoint"].startswith("http://localhost:7798/tuna-farm/desk/"))

    def test_shared_foreign_and_attached_layouts_are_never_replaced(self):
        for doc in ({**self.doc, "isShared": True}, {**self.doc, "isFolder": True},
                    {**self.doc, "data": {**self.doc["data"], "storedFileUUIDs": ["file"]}}):
            with self.assertRaises(ValueError):
                layout(doc, self.apps[0], self.widgets, self.source)
        self.doc["data"]["widgets"][-1]["sourceId"] = "other"
        with self.assertRaises(ValueError):
            layout(self.doc, self.apps[0], self.widgets, self.source)

    def test_append_filings_preserves_previous_tabs_filters_and_groups(self):
        for app, tab in zip(self.apps, ("filings", "filings_m"), strict=True):
            original = deepcopy(app)
            del original["tabs"][tab]
            old = layout(self.doc, original, self.widgets, self.source)
            old["data"]["currentTab"] = list(original["tabs"])[-1]
            old["data"]["widgets"][0]["storage"]["params"]["query"] = "보존할 선택"
            protected = deepcopy(old)
            new = add_filings(old, app, self.widgets, self.source)
            self.assertEqual(old, protected)
            self.assertEqual(add_filings(new, app, self.widgets, self.source), new)
            for key in ("currentTab", "groups", "name"):
                self.assertEqual(old["data"][key], new["data"][key])
            self.assertEqual(old["data"]["widgets"][:-1], new["data"]["widgets"][:-2])
            self.assertEqual(new["data"]["widgets"][-1]["storage"]["tabs"][-1]["id"], tab)
            added = new["data"]["widgets"][-2]
            self.assertEqual(added["innerTab"], tab)
            self.assertTrue(added["disableRetrievalForCopilot"])
            self.assertEqual(new["data"]["gridLayout"][tab][1]["i"], added["id"])
            new["data"]["widgets"][-2]["disableRetrievalForCopilot"] = False
            with self.assertRaises(ValueError):
                add_filings(new, app, self.widgets, self.source)

    def test_extend_filing_search_in_place_preserves_selections_and_other_widgets(self):
        for app, tab in zip(self.apps, ("filings", "filings_m"), strict=True):
            old = layout(self.doc, app, self.widgets, self.source)
            data = old["data"]
            data["currentTab"] = tab
            data["groups"][0]["value"] = "기존 선택"
            data["widgets"][0]["storage"]["params"]["query"] = "다른 탭의 검색어"
            pos = next(i for i, w in enumerate(data["widgets"]) if w["innerTab"] == tab)
            widget = data["widgets"][pos]
            widget["params"] = widget["params"][:8]
            widget["params"][0].update(label="본문 검색어", value="영업권")
            widget["params"][6].update(label="제출일 상한", value="2024-05-01")
            widget["storage"]["params"] = {p["paramName"]: p["value"] for p in widget["params"]}
            expected = deepcopy(old)
            new = add_filings(old, app, self.widgets, self.source)
            self.assertEqual(old, expected)
            self.assertEqual(add_filings(new, app, self.widgets, self.source), new)
            current = new["data"]["widgets"][pos]
            self.assertEqual(current["params"][6]["label"], "기준일")
            self.assertEqual([p["row"] for p in current["params"][8:]], [2, 2])
            self.assertEqual(current["storage"]["params"],
                             dict(widget["storage"]["params"], filing_mode="retrospective", filing_scope="body"))
            current["storage"]["params"].update(filing_scope="audit", filing_mode="point_in_time")
            self.assertEqual(add_filings(new, app, self.widgets, self.source), new)
            for key in ("params", "storage", "refreshQuery"):
                current[key] = widget[key]
            for key in ("numberOfChanges", "lastUpdated"):
                new["data"][key] = data[key]
            self.assertEqual(new, old)

    def test_filter_conflicts_leave_original_untouched(self):
        app = self.apps[0]
        doc = layout(self.doc, app, self.widgets, self.source)
        widget = next(w for w in doc["data"]["widgets"] if w["innerTab"] == "filings")
        for extra in ("duplicate", "options", "type"):
            broken = deepcopy(doc)
            target = next(w for w in broken["data"]["widgets"] if w["id"] == widget["id"])
            if extra == "duplicate":
                target["params"].append(target["params"][-1])
            else:
                target["params"][-1][extra] = "unknown"
            protected = deepcopy(broken)
            with self.assertRaises(ValueError):
                add_filings(broken, app, self.widgets, self.source)
            self.assertEqual(broken, protected)

    def test_saved_layout_migration_backs_up_both_dashboards_and_blocks_concurrent_edits(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "desk").mkdir()
            (root / "desk/workspace-manager.key").write_text("fixture")
            login = root / "login.json"
            login.write_text(json.dumps({"email": "fixture", "password": "fixture"}))
            original = {}
            for role, app in zip(("app", "review"), self.apps, strict=True):
                uid = str(uuid4())
                (root / f"finos-{role}.id").write_text(uid)
                doc = layout(dict(self.doc, index=uid), app, self.widgets, self.source)
                widget = next(w for w in doc["data"]["widgets"] if w["innerTab"].startswith("filings"))
                widget["params"] = widget["params"][:8]
                widget["storage"]["params"] = {"filing_text": "저장한 검색어"}
                original[uid] = dict(creator=True, is_shared=False, content=doc)
            source = dict(self.source, url=workflow._URL, isEntityBackend=False,
                          endpointHeaders=[{"key": "X-API-KEY", "location": "headers"}])
            state, writes = deepcopy(original), []
            conflict = False

            def fake_request(port, path, headers, body=None):
                if port == 7798:
                    return {"": {"scope": "workspace"}, "apps.json": self.apps, "widgets.json": self.widgets}[path]
                self.assertEqual(port, 8000)
                if path == "app/login":
                    return {"dash_sync": {"owned": deepcopy(state)}}
                if path == "app/data-connectors/api-source":
                    return [source]
                if path == "app/dash/sync/owned":
                    live = deepcopy(state)
                    if conflict:
                        live[uid]["content"]["data"]["currentTab"] = "changed"
                    return {"owned": live}
                self.assertEqual(path, "app/dash/sync")
                writes.append(body["items"])
                for key, updated in body["items"].items():
                    state[key]["content"] = deepcopy(updated)

            with (patch.object(workflow, "HOME", root), patch.object(workflow, "_LOGIN", login),
                  patch.object(workflow, "default_home", return_value=root / "desk"),
                  patch.object(workflow, "_request", side_effect=fake_request), patch("builtins.print")):
                workflow.migrate(filings_only=True)
                self.assertFalse(writes)
                self.assertFalse((root / "backup").exists())
                conflict = True
                with self.assertRaisesRegex(ValueError, "changed during migration"):
                    workflow.migrate(apply=True, filings_only=True)
                self.assertFalse(writes)
                conflict = False
                workflow.migrate(apply=True, filings_only=True)
                workflow.migrate(apply=True, filings_only=True)
            self.assertEqual(len(writes), 1)
            self.assertEqual(writes[0].keys(), original.keys())
            self.assertEqual(len(list((root / "backup").glob("*.json"))), 2)
            for backup in (root / "backup").glob("*.json"):
                self.assertEqual(json.loads(backup.read_text(encoding="utf8")),
                                 {key: item["content"] for key, item in original.items()})
