"""Offline contract checks for the custom OpenBB Workspace backend."""

import json
import unittest
from copy import deepcopy
from pathlib import Path

from tuna_farm.analysis import analyze
from tuna_farm.journal import source_refs
from tuna_farm.widgets import WIDGET_IDS, apps, select_item, tables, widgets


def fixture(name):
    path = Path(__file__).resolve().parents[1] / "examples" / f"{name}.json"
    result = analyze(json.loads(path.read_text(encoding="utf-8")))
    return {"result": result, "refs": source_refs(result), "report": "fixture", "notes": [], "reviews": []}


class WidgetTests(unittest.TestCase):
    def setUp(self):
        self.passive, self.active = fixture("passive"), fixture("active")
        self.items = {item["result"]["run_id"]: item for item in (self.passive, self.active)}
        self.fund = self.passive["result"]["context"]["fund_id"]
        self.other = self.active["result"]["context"]["fund_id"]

    def test_discovery_matches_layout_and_shared_fund(self):
        definitions = widgets(self.items)
        app, = apps(self.items)
        json.dumps([app, definitions], allow_nan=False)
        group, = app["groups"]
        self.assertEqual(group["defaultValue"], self.fund)
        self.assertEqual(group["paramName"], "fund_id")
        self.assertEqual(set(group["widgetIds"]), set(definitions))
        self.assertEqual(set(definitions), {"tuna_farm_" + slug for slug in WIDGET_IDS})
        placed = []
        for tab in app["tabs"].values():
            used = set()
            for block in tab["layout"]:
                wid = block["i"]
                placed.append(wid)
                definition = definitions[wid]
                self.assertEqual(definition["endpoint"], "tuna-farm/" + wid.removeprefix("tuna_farm_"))
                self.assertEqual(block["state"]["params"], {"fund_id": self.fund})
                self.assertEqual(definition["gridData"], {"w": block["w"], "h": block["h"]})
                self.assertLessEqual(block["x"] + block["w"], 40)
                cells = {(block["x"] + x, block["y"] + y) for x in range(block["w"]) for y in range(block["h"])}
                self.assertTrue(cells and used.isdisjoint(cells))
                used.update(cells)
                selector = definition["params"][0]
                self.assertEqual(selector["value"], self.fund)
                self.assertEqual([opt["value"] for opt in selector["options"]], [self.fund, self.other])
        self.assertCountEqual(placed, definitions.keys())
        journal = definitions["tuna_farm_journal"]
        owner = journal["params"][1]
        self.assertEqual(owner["paramName"], "owner")
        self.assertNotIn("value", owner)
        fields = [col["field"] for col in journal["data"]["table"]["columnsDefs"]]
        self.assertEqual(fields[-3:], ["case_id", "fund_id", "id"])
        journal["params"].append({"type": "form"})
        self.assertEqual(len(definitions["tuna_farm_summary"]["params"]), 1)

    def test_declared_fields_cover_every_projected_row_and_chart(self):
        frozen = deepcopy(self.items)
        for widget in WIDGET_IDS:
            table = widgets(self.items)["tuna_farm_" + widget]["data"]["table"]
            fields = {col["field"]: col["cellDataType"] for col in table["columnsDefs"]}
            self.assertEqual(len(fields), len(table["columnsDefs"]))
            if "chartView" in table:
                chart = table["chartView"]
                axes = chart["cellRangeCols"][chart["chartType"]]
                self.assertEqual([fields[k] for k in axes], ["text", "number", "number"])
            if widget == "journal":
                self.assertIn("trading_r1", fields)
                self.assertIn("source_refs", fields)
                continue
            for fund in (self.fund, self.other):
                rows = tables(self.items, widget, fund)
                json.dumps(rows, allow_nan=False)
                for row in rows:
                    self.assertEqual(row.keys(), fields.keys())
                    for field, value in row.items():
                        if value is not None:
                            self.assertIsInstance(value, str if fields[field] == "text" else (float, int))
        self.assertEqual(self.items, frozen)

    def test_latest_run_uses_instant_then_id_and_never_mixes_runs(self):
        # Earlier wall clock but a later instant than the first 18:00 +09 run.
        for name in ("later-z", "later-a"):
            later = deepcopy(self.passive)
            later["result"]["run_id"] = name
            later["result"]["context"]["as_of"] = "2026-12-15T10:00:00Z"
            del later["result"]["portfolio"]
            later["result"]["checks_failed"] = {"portfolio": "missing cash"}
            self.items[name] = later
        summary = tables(self.items, "summary", self.fund)
        self.assertEqual(summary[0]["run_id"], "later-z")
        self.assertTrue(any(row["detail"] == "missing cash" for row in summary))
        self.assertEqual(tables(self.items, "holdings", self.fund), [])
        old_id = self.passive["result"]["run_id"]
        self.assertTrue(tables(self.items, "holdings", self.fund, old_id))
        self.assertIs(select_item(self.items, self.other), self.active)
        with self.assertRaises(ValueError):
            tables(self.items, "summary", self.other, old_id)
        with self.assertRaises(ValueError):
            tables(self.items, "holdings", "unknown")
        with self.assertRaises(ValueError):
            tables(self.items, "orders", self.fund)

    def test_active_and_passive_units_and_data_boundaries(self):
        active = tables(self.items, "holdings", self.other)[0]
        self.assertEqual((active["fund_pct"], active["active_pp"], active["gap_pp"]), (25, 3, -1))
        proposals = tables(self.items, "rebalance", self.other)
        self.assertEqual(proposals[0]["basis"], "매니저 제안")
        self.assertIsNone(proposals[0]["effective_pct"])
        self.assertEqual(tables(self.items, "execution", self.other), [])
        index = tables(self.items, "rebalance", self.fund)[0]
        self.assertAlmostEqual(index["effective_pct"], 22)
        self.assertAlmostEqual(index["change_pp"], -1.16)
        self.assertNotIn("trade_value", tables(self.items, "market", self.fund)[0])
        total, = tables(self.items, "execution", self.fund)
        self.assertNotIn("order_id", total)
        self.assertAlmostEqual(total["cost_variance_nav_bps"], -.3234)
        self.assertEqual(total["coverage_pct"], 100)

    def test_returns_residual_and_unavailable_flow(self):
        series = tables(self.items, "performance", self.other)
        self.assertAlmostEqual(series[-1]["fund_pct"], 4.75)
        self.assertAlmostEqual(series[-1]["benchmark_pct"], 3.56)
        rows = tables(self.items, "attribution", self.other)
        self.assertIsNone(rows[-1]["security_id"])
        self.assertAlmostEqual(rows[-1]["contribution_bps"], -6.8)
        self.assertAlmostEqual(sum(row["contribution_bps"] for row in rows), 119)
        etf = tables(self.items, "etf", self.other)
        self.assertIsNone(etf[-1]["estimated_flow"])
        self.assertEqual(etf[0]["estimated_flow"], 1047500000)
        for entry in tables(self.items, "summary", self.other):
            self.assertIn(entry["source_refs"], self.active["refs"])


if __name__ == "__main__":
    unittest.main()
