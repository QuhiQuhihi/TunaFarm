"""Navigate from an isolated US map through the Explorer basket editor in Chrome."""

import gzip
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from playwright.async_api import async_playwright, expect

from tuna_farm import (
    explorer,
    explorer_atlas,
    explorer_server,
    explorer_workspace,
    workflow_workspace,
)

TITLE = "데이터센터 전력 인프라"
OBSERVATION = "20250630-CL2101-V1"
SEEDS = ["VRT", "ETN", "VST"]
SYMBOLS = [*SEEDS, "CEG", "GEV", "NVT", "NRG", "APH", "MOD", "HUBB"]


def atlas_fixture(days):
    """The June observation is C165. Its preset seeds differ from centrality order."""
    stocks = [[symbol, "모의 " + symbol] for symbol in SYMBOLS]
    stocks.extend([[f"X{i}", f"모의 기업 {i}"] for i in range(164 * 3)])
    examples = {"2101": "power", "1035": "semi", "1734": "gold", "2700": "grid"}
    baskets = {}
    central = [3, 4, 5, 0, 1, 2, 6, 7, 8, 9]
    timeline = []
    months = {d[:7]: d for d in days if "2024-03" <= d[:7] <= "2026-09"}
    for i, day in enumerate(months.values()):
        quarter = i % 3 == 0
        snap = {"d": day, "b": days[days.index(day)-252], "v": {}, "end": {}, "score": .4,
                "n": len(stocks), "total": len(stocks)}
        for layer, offset, count in (("a", 1, 80), ("f", 101, 180), ("x", 3000, 165 if quarter else 0)):
            snap[layer] = []
            for j in range(count):
                track = offset + j if quarter else 0
                title, event = f"모의 묶음 {j}", ""
                if layer == "x" and j < 5:
                    track = [1035, 1734, 2700, 2051, 2390][j]
                if layer == "x" and j == 164 and day == "2025-06-30":
                    track, title, event = 2101, TITLE, "split"
                members = central if j == count-1 else list(range(10+j, len(stocks), count-1))
                if key := examples.get(str(track)):
                    seeds = SEEDS if key == "power" else [stocks[m][0] for m in members[:3]]
                    baskets.setdefault(key, {"formed": day, "seeds": seeds})
                lineage = 1248 if track == 2101 else track if layer != "a" else 0
                snap[layer].append([track, lineage, title, members, 3500, j, 0, event, None, (j+1) % count, 300])
        timeline.append(snap)
    return {"s": stocks, "dates": timeline, "digest": explorer_atlas._SNAPSHOT, "ref": explorer_atlas._REF,
            "examples": examples, "baskets": baskets}


class ExplorerAtlasTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("NumPy is required for SVD")
        from tuna_farm import timing_data, timing_stocks, timing_theme

        root = Path(self.enterContext(TemporaryDirectory()))
        self.desk = workflow_workspace.WorkflowDesk(None, root / "public", root / "team", history=root / "history")
        self.enterContext(patch.dict(os.environ, TUNA_ATLAS_DATA=str(root)))
        days = np.busday_offset("2023-01-02", np.arange(1000)).astype(str).tolist()
        atlas = atlas_fixture(days)
        universe = [s for s, _ in atlas["s"]]
        (root / "core.json.gz").write_bytes(gzip.compress(json.dumps(atlas).encode()))
        rng = np.random.default_rng(14)
        returns = rng.normal(0, .01, size=(len(universe)+1, len(days)))
        # Ensure both an original member and an outsider track the seeds after PC1 removal.
        returns[:-1] += returns[-1]
        for i in (3, len(SYMBOLS)):
            returns[i] = returns[:3].mean(axis=0) + (returns[i] - returns[-1]) * .25
        prices = 100 * np.exp(returns.cumsum(axis=1))
        stocks = [{"symbol": s, "name": "모의 " + s, "isin": f"US000000000{i}", "listing_id": i+1, "mic": "XNAS",
                   "period_id": i, "cusip": f"00000000{i}"} for i, s in enumerate(universe)]

        def quotes(path, stamp, dates):
            return len(stocks), stocks, prices[:-1, [days.index(d) for d in dates]], None

        def resolve(dates, symbols, **kwargs):
            return [stocks[universe.index(s)] for s in symbols]

        def columns(dates, selected, home, snapshot):
            return [{d: prices[s["listing_id"]-1, days.index(d)] for d in dates} for s in selected]

        self.panel = {"dates": days, "snapshot": explorer_atlas._SNAPSHOT, "prices": {"SPY": prices[-1].tolist()}}
        self.enterContext(patch.object(timing_data, "load_panel", return_value=self.panel))
        self.enterContext(patch.object(timing_stocks, "_source", return_value=(root / "fixture", 1)))
        self.enterContext(patch.object(timing_stocks, "_quotes", side_effect=quotes))
        self.enterContext(patch.object(timing_stocks, "resolve", side_effect=resolve))
        self.enterContext(patch.object(timing_theme, "_prices", side_effect=columns))
        self.enterContext(patch.object(timing_data, "_stamp", return_value=1))
        self.enterContext(patch("tuna_farm.stock_profiles.describe", return_value="모의 산업"))

        server = self.enterContext(explorer_server.make_server(
            explorer.render({"funds": []}), lambda: explorer_workspace.ExplorerWorkspace(self.desk)))
        thread = Thread(target=server.serve_forever, args=(.05,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        playwright = await self.enterAsyncContext(async_playwright())
        browser = await playwright.chromium.launch(channel="chrome", chromium_sandbox=True)
        self.addAsyncCleanup(browser.close)
        self.page = await browser.new_page(reduced_motion="reduce")
        self.page.set_default_timeout(5000)
        self.requests = []
        errors = []

        def observe(request):
            if request.url == server.origin + "/api/workspace" and request.method == "POST":
                self.requests.append(request.post_data_json)
            elif request.url.startswith("http") and request.url != server.origin + "/":
                errors.append("Unexpected network request")

        self.page.on("request", observe)
        self.page.on("pageerror", lambda error: errors.append(str(error)))
        self.page.on("popup", lambda _: errors.append("Unexpected popup"))
        self.addCleanup(self.assertEqual, errors, [])
        await self.page.goto(server.url)
        await expect(self.page.locator("#workResult iframe")).to_be_attached()
        self.assertFalse(self.calls("market_atlas"))

    def calls(self, op):
        return [p for p in self.requests if p["op"] == op]

    async def open_power(self):
        page = self.page
        await page.locator("#rail [data-step=atlas]").click()
        await expect(page.locator("#ma-date")).to_contain_text("2026.09.30")
        search = page.locator("#ma-search")
        await search.fill(OBSERVATION)
        await search.press("Enter")
        await expect(page.locator("#ma-date")).to_contain_text("2025.06.30")
        await expect(page.locator("#ma-panel")).to_contain_text("C165")
        await page.locator("#ma-panel [data-tab=members]").click()
        await page.locator("[data-basket]").click()

    async def test_dated_seeds_resume_editor_and_save_only_on_request(self):
        page = self.page
        await self.open_power()
        form = page.locator("#seedForm")
        await expect(form.locator("[name=title]")).to_have_value(TITLE)
        await expect(form.locator("[name=as_of]")).to_have_value("2025-06-30")
        await expect(form.locator("[name=as_of]")).to_have_attribute("min", "2025-06-30")
        await expect(form.locator("[name=seeds]")).to_have_value(", ".join(SEEDS))
        await expect(form.locator("[name=window]")).to_have_value("252")
        await expect(page.locator(".chosen-row")).to_have_count(3)
        self.assertEqual(self.calls("neighbors")[0]["symbols"], SEEDS)
        # A member may not rank among the top 100 positive SVD matches.
        rows = page.locator(".stock-rows [data-choose-stock]")
        original = await rows.evaluate_all("els => els.map(el => el.dataset.chooseStock)")
        matching = [ticker for ticker in original if ticker in SYMBOLS]
        self.assertIn("CEG", matching)
        self.assertIn("X0", original)
        self.assertLess(len(matching), len(original))
        await page.locator("[data-group-only]").click()
        await expect(rows).to_have_count(len(matching))
        self.assertEqual(await rows.evaluate_all("els => els.map(el => el.dataset.chooseStock)"), matching)
        await expect(page.locator(".stock-rows .stock-name em")).to_have_count(len(matching))
        await page.locator("[data-group-only]").click()
        await expect(rows).to_have_count(len(original))
        await page.locator(".stock-rows [data-choose-stock]").first.click()
        await expect(page.locator(".chosen-row")).to_have_count(4)
        await page.locator("[data-route-back]").click()
        await expect(page.locator("#ma-date")).to_contain_text("2025.06.30")
        await expect(page.locator("#ma-panel [data-tab=members]")).to_have_attribute("aria-pressed", "true")
        await page.locator("[data-basket]").click()
        await expect(page.locator(".chosen-row")).to_have_count(4)
        # A later SVD run must still link back to the original map observation.
        await form.locator("[name=as_of]").fill("2025-09-30")
        await form.locator("[type=submit]").click()
        await expect(page.locator(".screen-basis summary")).to_contain_text("2025-09-30")
        await expect(page.locator("[data-group-only]")).to_have_count(0)
        await expect(page.locator(".stock-name em")).to_have_count(0)
        self.assertFalse(self.calls("save_basket"))
        self.assertFalse(self.desk.idea_path.exists())
        await page.locator(".theme-draft [type=submit]").click()
        await expect(page.locator(".strategy-page h2")).to_have_text(TITLE)
        save, = self.calls("save_basket")
        self.assertTrue(save["confirm"])
        values = save["values"]
        self.assertEqual(values["atlas_snapshot_id"], OBSERVATION)
        self.assertEqual(values["as_of"], "2025-09-30")
        self.assertEqual((values["idea_id"], values["version"], values["source_ref"]), ("", "", ""))
        self.assertEqual(len(values["symbols"]), 4)
        await page.locator(".strategy-page [data-atlas-observation]").click()
        await expect(page.locator("#ma-date")).to_contain_text("2025.06.30")
        await expect(page.locator("#ma-panel [data-share]")).to_contain_text("CL-2101")
        await page.locator("[data-route-back]").click()
        await page.locator(".strategy-page [data-build-idea]").click()
        await expect(page.locator(".chosen-row")).to_have_count(4)
        await expect(form.locator("[name=as_of]")).to_have_value("2025-09-30")
        await expect(page.locator("#stockDiscovery")).to_contain_text("CL-2101")

    async def test_mismatched_delivery_does_not_run_or_save(self):
        self.panel["snapshot"] = "b"*64
        await self.open_power()
        await expect(self.page.locator("#workResult .warning")).to_contain_text("시세 자료판")
        self.assertFalse(self.calls("neighbors"))
        self.assertFalse(self.calls("save_basket"))
        self.assertFalse(self.desk.idea_path.exists())

    async def test_mobile_monthly_cluster_preserves_an_unrelated_manual_draft(self):
        page = self.page
        await page.set_viewport_size({"width": 390, "height": 844})
        await page.locator("#tabs [data-tab=discovery]").click()
        title = page.locator("#seedForm [name=title]")
        await title.fill("별도 가설 초안")
        await page.locator("#tabs [data-tab=atlas]").click()
        search = page.locator("#ma-search")
        await search.fill("M-20250829-F140-V1")
        await search.press("Enter")
        await expect(page.locator("#ma-panel .panel-foot")).to_contain_text("3개")
        await expect(page.locator("[data-basket]")).to_have_count(0)
        await search.fill("M-20250829-F180-V1")
        await search.press("Enter")
        await expect(page.locator("#ma-date")).to_contain_text("2025.08.29")
        await expect(page.locator("#ma-panel [data-share]")).to_contain_text("M-20250829-F180")
        self.assertTrue(await page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        await page.locator("[data-basket]").click()
        await expect(page.locator(".chosen-row")).to_have_count(3)
        await expect(page.locator("#seedForm [name=as_of]")).to_have_value("2025-08-29")
        self.assertEqual(self.calls("neighbors")[0]["seeds"], ["CEG", "GEV", "NVT"])
        await page.go_back()
        await expect(page.locator("#ma-date")).to_contain_text("2025.08.29")
        await page.go_back()
        await expect(title).to_have_value("별도 가설 초안")
        self.assertFalse(self.desk.idea_path.exists())
