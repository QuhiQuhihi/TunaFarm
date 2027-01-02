"""Exercise the offline ETF export and local workflows with synthetic Chrome fixtures."""

import json
import sys
import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.async_api import async_playwright, expect

from tuna_farm import (
    explorer,
    explorer_data,
    explorer_server,
    explorer_workspace,
    timing_data,
    workflow_workspace,
)


def sample():
    funds, rows = [], {}
    for code, name, day, first in (("101", "모의 성장", "2025-03-31", 50),
                                   ("102", "모의 가치", "2025-03-31", 40),
                                   ("103", "모의 배당", "2025-04-01", 45)):
        basket = [{"name": f"기업 {code}-{i}", "id": f"S{code}{i}", "weight": w / 100,
                   "asset_type": "Stock", "currency": "KRW", "risk": None, "rank": None}
                  for i, w in enumerate((first, 20, 20, 60 - first))]
        nav = [{"date": d, "open": 99, "high": 101, "low": 98, "close": 100,
                "nav": 100, "premium_bps": 0, "volume": 300} for d in ("2025-02-27", "2025-02-28", day)]
        funds.append({"id": code, "name": name, "style": "패시브", "benchmark": "모의 지수",
                      "date": day, "listing_date": nav[0]["date"], "nav": nav, "missing_nav": ["2025-03-28"],
                      "basket": basket, "total": 1, "top3": first + 40, "risk": None, "warnings": [],
                      "sources": [], "studies": {}})
        rows[code] = {"상품명": name, "기준일": day, "갱신 실패": False, "항목 수": 4, "상위 3개 합계(%)": first + 40}
    comparisons = {a: {b: explorer_data._compare([rows[a], rows[b]]) for b in rows if b != a} for a in rows}
    return {"funds": funds, "comparisons": comparisons, "stale": False}


class ExplorerTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        path = folder / "index.html"
        path.write_text(explorer.render(sample()), encoding="utf-8")
        playwright = await self.enterAsyncContext(async_playwright())
        browser = await playwright.chromium.launch(channel="chrome", chromium_sandbox=True)
        self.addAsyncCleanup(browser.close)
        self.page = await browser.new_page(offline=True, reduced_motion="reduce")
        errors = []
        self.page.on("pageerror", lambda e: errors.append(str(e)))
        self.page.on("request", lambda r: errors.append(r.url) if r.url.startswith("http") else None)
        self.addCleanup(self.assertEqual, errors, [])
        await self.page.goto(path.as_uri())

    async def test_keyboard_search_updates_fund_basket_and_offline_context(self):
        page = self.page
        for code, name in (("102", "모의 가치"), ("S1010", "모의 성장")):
            await page.keyboard.press("/")
            lookup = page.get_by_role("searchbox", name="ETF 및 종목 검색")
            await expect(lookup).to_be_focused()
            await lookup.fill(code)
            await lookup.press("Enter")
            await expect(page.locator("h1")).to_contain_text(name)
        dialog = page.get_by_role("dialog")
        await expect(dialog).to_contain_text("기업 101-0")
        await expect(dialog).to_contain_text("50.00%")
        await page.keyboard.press("Escape")
        await expect(page.locator("#fundTabs [aria-current]")).to_have_text("설정 바스켓")
        await expect(page.locator("#stockTable")).to_contain_text("S1010")
        await expect(page.locator("[data-desk=manage]")).to_have_count(0)
        await page.locator("[data-desk=library]").click()
        await expect(page.locator("#tabs [aria-current]")).to_have_text("ETF 리서치")
        await page.locator("[data-tab=knowledge]").click()
        await expect(page.locator("#content")).to_contain_text("Tuna Farm Explorer.cmd")
        await page.locator("[data-tab=etf]").click()
        await expect(page.locator("#fundTabs [aria-current]")).to_have_text("설정 바스켓")
        await expect(page.locator("#content a")).to_have_count(0)
        await page.locator("[data-desk=develop]").click()
        await expect(page.locator("#content h1")).to_have_text("신상품 개발")

    async def test_chart_keyboard_and_table_keep_the_same_month_end_gap(self):
        page = self.page
        await page.get_by_role("button", name="1개월").click()
        await page.get_by_role("button", name="종가와 NAV 차트").click()
        plot = page.locator("#plot")
        for key, date in (("Home", "2025-02-28"), ("ArrowRight", "2025-03-28"), ("End", "2025-03-31")):
            await plot.press(key)
            if key == "Home":
                await page.set_viewport_size({"width": 1180, "height": 800})
            await expect(page.locator("#summary")).to_contain_text(date)
        await page.get_by_role("button", name="일별 시세 표").click()
        rows = page.locator(".daily tbody tr")
        await expect(rows.locator("td:first-child")).to_have_text(["2025-03-31", "2025-03-28", "2025-02-28"])
        await expect(rows.nth(0).locator("td").nth(6)).to_have_text("0.00")
        await expect(rows.nth(1).locator("td").nth(6)).to_have_text("—")

    async def test_comparison_is_staged_until_apply_and_withheld_across_dates(self):
        page = self.page
        await page.locator("#fundTabs").get_by_role("button", name="ETF 비교").click()
        peer = page.get_by_role("combobox", name="비교 ETF")
        result = page.locator("#content")
        await peer.select_option("103")
        await page.get_by_role("button", name="관심 ETF 추가").click()
        await expect(peer).to_have_value("103")
        await expect(result).to_contain_text("적용 전")
        await expect(result).to_contain_text("10.00%p")
        await expect(page.locator(".pair")).to_contain_text("모의 가치")
        await page.get_by_role("button", name="초기화").click()
        await expect(peer).to_have_value("102")
        await expect(result).not_to_contain_text("적용 전")
        await peer.select_option("103")
        await page.get_by_role("button", name="적용", exact=True).click()
        await expect(result).to_contain_text("기준일이 달라")
        await expect(result).not_to_contain_text("10.00%p")
        await expect(page.locator(".pair h2")).to_have_text(["모의 성장", "모의 배당"])
        await peer.select_option("102")
        await page.get_by_role("button", name="적용", exact=True).click()
        await expect(result).to_contain_text("10.00%p")
        await expect(result).not_to_contain_text("기준일이 달라")

    async def test_mobile_basket_map_and_table_open_the_same_security(self):
        page = self.page
        await page.set_viewport_size({"width": 390, "height": 844})
        await page.locator("#fundTabs [data-go=basket]").click()
        for selector in (".map .tile", "#stockTable button.security"):
            await page.locator(selector).first.click()
            panel = page.get_by_role("dialog")
            await expect(panel).to_contain_text("기업 101-0")
            await expect(panel).to_contain_text("50.00%")
            await page.keyboard.press("Escape")
        self.assertTrue(await page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


class WorkspaceTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        try:
            from test_research_sources import ResearchFixture
        finally:
            sys.path.pop(0)
        fixture = ResearchFixture()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.desk = workflow_workspace.WorkflowDesk(
            fixture.sources, fixture.path.parent, fixture.home.parent / "team", history=fixture.history)
        data = sample()
        self.tickers = list(self.desk.catalog)
        for row, ticker in zip(data["funds"], self.tickers):
            row["id"] = ticker
            row["name"] = self.desk.catalog[ticker]["name"]
        data["funds"][0]["proposal"] = {"title": "가설 예시", "investor_value": "모의 분산",
                                       "reference": data["funds"][0]["name"] + " · 모의 경쟁 상품"}
        server = self.enterContext(explorer_server.make_server(
            explorer.render(data), lambda: explorer_workspace.ExplorerWorkspace(self.desk)))
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        playwright = await self.enterAsyncContext(async_playwright())
        browser = await playwright.chromium.launch(channel="chrome", chromium_sandbox=True)
        self.addAsyncCleanup(browser.close)
        self.page = await browser.new_page(reduced_motion="reduce")
        self.page.set_default_timeout(5000)
        errors = []
        self.page.on("pageerror", lambda error: errors.append(str(error)))
        self.page.on("request", lambda r: errors.append("non-local") if r.url.startswith("http")
                     and not r.url.startswith(server.origin + "/") else None)
        self.page.on("popup", lambda _: errors.append("popup"))
        self.addCleanup(self.assertEqual, errors, [])
        await self.page.goto(server.url)
        self.assertEqual(self.page.url, server.origin + "/")
        self.report = self.page.frame_locator("#workResult iframe").locator("body")
        self.editor = self.page.locator("#editor")

    def timing_fixture(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("NumPy is required for market timing")
        days = np.busday_offset("2021-01-04", np.arange(700)).astype(str).tolist()
        rng = np.random.default_rng(154)
        risk = np.resize(np.repeat([.003, .012, .025], 75), len(days))
        prices = {k: (100 * np.exp(rng.normal(0, risk).cumsum())).tolist() for k in timing_data._SYMBOLS}
        panel = dict(dates=days, prices=prices, source="synthetic", snapshot="test", issues=[],
                     coverage=dict(sessions=len(days), basic=len(days), strict=len(days), returns=len(days)-1))
        self.enterContext(patch.object(timing_data, "load_panel", return_value=panel))
        return panel

    async def test_timing_dates_and_sector_under_product_development(self):
        days = self.timing_fixture()["dates"]
        page = self.page
        await expect(page.locator("#globalNav button")).to_have_text(
            ["신상품 개발", "연구 자료"])
        await page.locator("[data-desk=develop]").click()
        await expect(page.locator("#tabs")).not_to_contain_text("VC 투자 동향")
        await page.locator("[data-desk=library]").click()
        await page.locator("[data-tab=venture]").click()
        await expect(self.report).to_contain_text("VC 투자 동향")
        await page.locator("#rail [data-step=outlook]").click()
        await expect(page.locator("#globalNav [aria-current]")).to_have_text("신상품 개발")
        await expect(page.locator("#tabs [aria-current]")).to_have_text("출시 타이밍")
        await expect(page.locator("#tabs")).not_to_contain_text("VC 투자 동향")
        grid = page.locator(".timing-grid")
        await expect(grid.locator("thead th")).to_have_count(8)
        await expect(grid.locator(".basket-highlight")).to_contain_text("바스켓 국면")
        await expect(grid.locator("tbody tr")).to_have_count(9)
        await expect(page.locator("#timingTabs [data-timing-page]")).to_have_text(
            ["출시 판단", "종합 전망", "타이밍 분석"])
        await expect(page.locator(".conclusion-line button")).to_have_count(4)
        await expect(grid).to_contain_text("상승 섹터")
        await expect(grid).to_contain_text("HYG − VCSH")
        await expect(grid).not_to_contain_text("중변동")
        await expect(grid.locator("tbody tr").first).to_contain_text("바스켓 국면")
        await expect(grid).not_to_contain_text("시나리오")
        await expect(page.locator(".regime-plot")).to_be_visible()
        await expect(page.locator("[name=timing_window]")).to_have_count(0)
        await page.locator('[data-mode="series1"]').click()
        await expect(page.locator(".regime-chart")).to_have_attribute("data-series", "1")
        await expect(grid).to_contain_text(days[-1])
        await page.select_option("[name=timing_symbol]", "XLF")
        await expect(grid).to_contain_text("금융 · XLF")
        await page.locator("[name=timing_date]").fill(days[-21])
        await page.locator("#workFilters [type=submit]").click()
        await expect(grid).to_contain_text(days[-21])
        await page.set_viewport_size({"width":390, "height":844})
        self.assertTrue(await page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        await page.locator("[data-timing-column='7']").click()
        await expect(grid.locator("thead th").last).to_be_in_viewport()
        await page.locator("[data-timing-column='3']").click()
        await expect(grid.locator("thead th").nth(3)).to_be_in_viewport()
        await page.locator(".conclusion-line button[data-month='4']").click()
        await expect(page.locator("[data-scope=month][aria-pressed=true]")).to_have_text("12개월 후")
        await expect(page.locator(".odds-panel")).to_have_count(3)
        await page.locator("[data-scope=month][data-mode='2']").click()
        await expect(page.locator(".timing-validation summary")).to_contain_text("3개월 후")
        await page.locator(".timing-validation summary").click()
        self.assertTrue(await page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        await expect(page.locator("#researchOverview")).to_contain_text("브라이어")
        await page.locator("[data-desk=library]").click()
        await expect(self.report).to_contain_text("VC 투자 동향")
        await page.locator("[data-tab=compare]").click()
        await page.locator("[data-widget=market]").click()
        await page.select_option("[name=market]", "US")
        await page.locator("#workFilters [type=submit]").click()
        await page.locator("[data-desk=develop]").click()
        await expect(page.locator("[name=timing_symbol]")).to_have_value("XLF")
        await expect(page.locator("[name=timing_date]")).to_have_value(days[-21])
        await expect(page.locator(".timing-validation summary")).to_contain_text("3개월 후")
        await expect(page.locator("#researchOverview")).to_contain_text("브라이어")
        await page.locator("[data-desk=library]").click()
        await expect(page.locator("[name=market]")).to_have_value("US")
        await expect(self.report).to_be_visible()
        self.assertFalse(self.desk.idea_path.exists())

    async def test_regime_hover_pin_drag_keyboard_and_series(self):
        days = self.timing_fixture()["dates"]
        page = self.page
        await page.locator("#rail [data-step=outlook]").click()
        zone = page.locator(".regime-zone")
        period = page.locator(".regime-interval")
        tip = page.locator(".regime-tip")
        await page.locator('[data-horizon="63"]').click()
        await expect(period).to_contain_text(days[-64])
        await zone.scroll_into_view_if_needed()
        box = await zone.bounding_box()
        x, y = box["x"]+box["width"]*.25, box["y"]+box["height"]/2
        await page.mouse.move(x, y)
        await expect(tip).to_be_visible()
        await expect(tip.locator(".chance")).to_have_count(3)
        await page.mouse.click(x, y)
        pinned = await tip.inner_text()
        self.assertIn("고정", pinned)
        await page.mouse.move(x+box["width"]*.4, y)
        await expect(tip).to_have_text(pinned, use_inner_text=True)
        await page.locator("[data-unpin]").click()
        await zone.scroll_into_view_if_needed()
        box = await zone.bounding_box()
        x, y = box["x"]+box["width"]*.25, box["y"]+box["height"]/2
        await page.mouse.move(x, y)
        await page.mouse.down()
        await page.mouse.move(x+box["width"]*.5, y, steps=4)
        await expect(page.locator(".regime-brush")).to_be_visible()
        await page.mouse.up()
        await expect(period).not_to_contain_text(days[-64])
        custom = await period.inner_text()
        await page.locator('[data-mode="series1"]').click()
        await expect(period).to_have_text(custom)
        await page.locator("[data-back-range]").click()
        await expect(period).to_contain_text(days[-64])
        await page.locator('[data-band="2"]').click()
        await expect(page.locator('[data-band="2"]')).to_have_attribute("aria-pressed", "true")
        await zone.press("Home")
        await expect(tip).to_contain_text(days[-64])
        await zone.press("ArrowRight")
        await expect(tip).to_contain_text(days[-63])
        await zone.press("Escape")
        await expect(page.locator('[data-horizon="0"]')).to_have_attribute("aria-pressed", "true")
        self.assertFalse(self.desk.idea_path.exists())

    def discovery_fixture(self):
        panel = self.timing_fixture()
        import numpy as np
        from tuna_farm import theme_neighbors, timing_stocks, timing_theme

        names = ("AVGO", "NVDA", "MRVL", "PANW", "NET", "CSCO", "CRWD", "ALAB")
        rows = [dict(symbol=s, name="가상 설계사" if not i else "가상 " + s, listing_id=i+1,
                     original=s, mic="XNAS", isin=f"US000000000{i}") for i, s in enumerate(names)]
        def fit(path, stamp, days, spy):
            rng = np.random.default_rng(19)
            x = rng.normal(0, .018, size=(len(rows),len(days)-1))
            x[6] = x[3:6].mean(axis=0) + x[6]*.35
            x[7] = x[:3].mean(axis=0) + x[7]*.35
            z = x - x.mean(axis=1, keepdims=True)
            axis = np.diff(spy)
            axis -= axis.mean()
            axis /= np.linalg.norm(axis)
            z -= np.outer(z@axis,axis)
            return len(rows),rows,x,axis,z/np.linalg.norm(z,axis=1)[:,None],.85

        self.enterContext(patch.object(timing_stocks, "_source", return_value=("fixture", 1)))
        self.enterContext(patch.object(timing_data, "_stamp", return_value=1))
        self.enterContext(patch.object(theme_neighbors, "_fit", side_effect=fit))
        def inputs(basket, _home):
            n = basket["window"] + 1
            spy = np.asarray(panel["prices"]["SPY"][-n:])
            days = panel["dates"][-n:]
            x = fit(None, None, days, spy)[2]
            return (days, x[[names.index(m["symbol"]) for m in basket["members"]]],
                    x[[names.index(s) for s in basket["seeds"]]], np.diff(spy)/spy[:-1],
                    {r["symbol"]:r["name"] for r in rows})

        self.enterContext(patch("tuna_farm.theme_backtest._inputs", side_effect=inputs))
        self.enterContext(patch("tuna_farm.stock_profiles.describe", return_value="가상 산업 소개"))
        self.enterContext(patch.object(timing_theme, "replay", return_value={
            "dates": panel["dates"], "levels": panel["prices"]["SPY"], "currency": "USD"}))
        return panel

    async def test_svd_requires_explicit_shorter_window_and_one_extra_close(self):
        days = self.discovery_fixture()["dates"]
        page = self.page
        await page.locator("[data-desk=develop]").click()
        await page.locator("#rail [data-step=discovery]").click()
        form = page.locator("#seedForm")
        seeds = form.locator("[name=seeds]")
        window = form.locator("[name=window]")
        date = form.locator("[name=as_of]")
        submit = form.locator("[type=submit]")
        await seeds.fill("2330.TW, 0981.HK, 005930")
        await expect(window.locator("option")).to_have_text(["1개월", "3개월", "6개월", "12개월"])
        await seeds.fill("AVGO, NVDA, MRVL")
        await date.fill(days[21])
        await submit.click()
        await expect(page.locator(".seed-status")).to_contain_text("253개")
        await expect(window).to_have_value("252")
        await expect(page.locator(".stock-body")).to_be_hidden()
        await window.select_option(label="1개월")
        await date.fill(days[20])
        await submit.click()
        await expect(page.locator(".seed-status")).to_contain_text("22개")
        await expect(page.locator(".stock-body")).to_be_hidden()
        await date.fill(days[21])
        await submit.click()
        await expect(page.locator(".stock-rows")).to_be_visible()
        await expect(page.locator(".screen-basis summary")).to_contain_text(f"{days[0]} ~ {days[21]}")
        await expect(page.locator(".stock-rows th")).to_have_text(
            ["", "종목", "잔차 상관", "1개월 수익률 (변동성)"])
        await page.set_viewport_size({"width": 390, "height": 844})
        cell = page.locator(".stock-rows tbody tr").first.locator("td").last
        self.assertIn("1개월", await cell.evaluate("el => getComputedStyle(el, '::before').content"))
        self.assertTrue(await page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        self.assertFalse(self.desk.idea_path.exists())

    async def test_svd_windows_preserve_short_samples_and_reopen_each_revision(self):
        self.discovery_fixture()
        page = self.page
        await page.locator("[data-desk=develop]").click()
        await page.locator("#rail [data-step=discovery]").click()
        await page.locator("[data-design-example]").click()
        selector = page.locator("#seedForm [name=window]")
        await expect(selector).to_have_value("252")
        months = ["1개월", "3개월", "6개월", "12개월"]
        await expect(selector.locator("option")).to_have_text(months)
        await expect(page.locator(".chosen-row")).to_have_count(3)
        for i, days in enumerate(("21", "63", "126", "252")):
            await selector.select_option(label=months[i])
            await expect(selector).to_have_value(days)
            await expect(page.locator(".stock-body")).to_be_hidden()
            await page.locator("#seedForm [type=submit]").click()
            await expect(page.locator(".stock-rows")).to_be_visible()
            horizon = "1개월" if days == "21" else "3개월"
            await expect(page.locator(".stock-rows th").last).to_have_text(f"{horizon} 수익률 (변동성)")
            await expect(page.locator(".stock-rows tbody tr").first.locator("td").last).to_contain_text("% (")
            await page.locator(".screen-basis summary").click()
            await expect(page.locator(".screen-basis")).to_contain_text(f"거래일 수익률 {days}개")
            await page.locator(".theme-draft [type=submit]").click()
            await expect(page.locator(".strategy-basis span")).to_have_text(months[i])
            await expect(page.locator(".strategy-basis span")).to_have_attribute("title", f"거래일 수익률 {days}개")
            await page.locator(".strategy-attribution summary").click()
            await expect(page.locator(".strategy-attribution th")).to_have_text(
                ["종목", "목표 비중", "기여도", *months[:i+1]])
            await page.locator(".strategy-page [data-build-idea]").click()
            await expect(selector).to_have_value(days)
            await expect(page.locator(".chosen-row")).to_have_count(3)

    async def test_svd_legacy_period_is_available_only_on_its_saved_basket(self):
        panel = self.discovery_fixture()
        handle = explorer_workspace.ExplorerWorkspace(self.desk).handle
        page = self.page
        seeds = ["AVGO", "NVDA", "MRVL"]
        selector = page.locator("#seedForm [name=window]")
        for days, label in [(40, "2개월"), (120, "6개월 (기존)"), (504, "24개월")]:
            values = dict(title=f"이전 바스켓 {days}", as_of=panel["dates"][-1], snapshot=panel["snapshot"],
                          seeds=seeds, symbols=seeds, window=days, investor_value="", idea_id="", version="",
                          source_ref="", weighting="equal", seed_pct=60)
            saved = handle(dict(op="save_basket", confirm=True, values=values))
            await page.reload()
            await page.locator("[data-desk=develop]").click()
            await page.select_option("#workIdea", saved["idea_id"])
            await page.locator(".idea-design [data-build-idea]").click()
            await expect(selector.locator("option")).to_have_count(5)
            await expect(selector.locator("option:checked")).to_have_text(label)
            await expect(selector).to_have_value(str(days))
            await expect(page.locator(".screen-basis summary")).to_contain_text(panel["dates"][-days-1])
            await page.locator("[data-reset-draft]").click()
            await expect(selector.locator("option")).to_have_text(["1개월", "3개월", "6개월", "12개월"])
            await expect(selector).to_have_value("252")

    async def test_create_svd_theme_and_reopen_the_same_asset(self):
        self.discovery_fixture()
        page = self.page
        await page.locator("#rail [data-step=launch]").click()
        await expect(page.locator("#timingTabs [aria-current]")).to_have_text("출시 판단")
        await expect(page.locator("[data-scope=launchLevel]")).to_have_count(2)
        await expect(page.locator(".launch-comparison")).to_have_attribute("data-level", "market")
        await expect(page.locator(".launch-call h2")).not_to_contain_text("출시 우선 검토")
        await page.locator("[name=timing_date]").fill("2022-01-05")
        await page.locator("#workFilters [type=submit]").click()
        await expect(page.locator(".launch-call h2")).to_have_text("출시 판단 보류")
        await expect(page.locator(".launch-comparison table")).to_have_count(0)
        await page.locator("#workFilters [data-clear]").click()
        await expect(page.locator(".launch-comparison table")).to_be_visible()
        await expect(page.locator("[data-timing-page=factors]")).to_have_count(0)
        await expect(page.locator("#stockDiscovery")).to_have_count(0)
        await page.locator("[data-desk=develop]").click()
        await page.locator("#rail [data-step=discovery]").click()
        await page.locator("[data-design-example]").click()
        await expect(page.locator("[name=seeds]")).to_have_value("AVGO, NVDA, MRVL")
        await expect(page.locator(".chosen-row")).to_have_count(3)
        await expect(page.locator("[data-weight=optimized] b")).to_have_text("0.00%")
        self.assertFalse(self.desk.idea_path.exists())
        await page.locator(".theme-draft [type=submit]").click()
        await expect(page.locator(".strategy-lead")).to_contain_text("추적오차 0.00%")
        await expect(page.locator(".strategy-blanks dd")).to_have_text(["", "", ""])
        await expect(page.locator(".strategy-evidence tbody tr")).to_have_count(4)
        await expect(page.locator(".strategy-stats")).to_contain_text("편도 회전율 (분기 리밸런싱)")
        await expect(page.locator(".strategy-page")).not_to_contain_text("실질 종목")
        await expect(page.locator("#workResult>details,.proposal-original")).to_have_count(0)
        await page.locator(".strategy-attribution summary").click()
        await expect(page.locator(".strategy-attribution th")).to_have_text(
            ["종목", "목표 비중", "기여도", "1개월", "3개월", "6개월", "12개월"])
        await expect(page.locator(".strategy-attribution tbody tr").first).to_contain_text("% (")
        await page.locator(".strategy-attribution summary").click()
        await page.locator(".strategy-chart").press("Home")
        await expect(page.locator(".strategy-tip")).to_be_visible()
        await page.locator(".strategy-page [data-timing-idea]").click()
        await expect(page.locator("#rail [aria-current]")).to_have_text("출시 판단")
        await expect(page.locator(".timing-ident")).to_contain_text("반도체 설계 · 1차")
        levels = page.locator("[data-scope=launchLevel]")
        await expect(levels).to_have_count(4)
        comparison = page.locator(".launch-comparison")
        await expect(comparison).to_have_attribute("data-level", "combined")
        for level in ("basket", "sector", "market", "combined"):
            await page.locator(f"[data-scope=launchLevel][data-mode={level}]").click()
            await expect(comparison).to_have_attribute("data-level", level)
            await expect(comparison.locator("thead th")).to_have_count(6)
            await expect(comparison.locator("thead th").last).to_contain_text("12개월 후")
        await page.locator("[data-scope=launchLevel][data-mode=sector]").click()
        await page.go_back()
        await expect(page.locator(".strategy-lead")).to_be_visible()
        await page.go_back()
        await expect(page.locator(".chosen-row")).to_have_count(3)
        await page.go_forward()
        await expect(page.locator(".strategy-lead")).to_be_visible()
        await page.go_forward()
        await expect(page.locator(".timing-ident")).to_contain_text("반도체 설계 · 1차")
        await expect(comparison).to_have_attribute("data-level", "sector")
        await page.locator("#rail [data-step=outlook]").click()
        await expect(page.locator(".basket-highlight .prob-cell")).to_have_count(7)
        await expect(page.locator(".regime-chart")).to_have_attribute("data-series", "2")
        key = await page.locator("#workIdea").input_value()
        await page.locator("[data-theme-develop]").click()
        await expect(page.locator("#researchOverview")).to_contain_text("가상 설계사 (AVGO)")
        await page.locator("[data-timing-idea]").first.click()
        await expect(page.locator("#workIdea")).to_have_value(key)
        await page.locator("[data-theme-edit]").click()
        await page.locator("[data-remove-stock=NVDA]").click()
        await expect(page.locator("[data-weight=optimized] b")).not_to_have_text("0.00%")
        await page.locator(".theme-draft [type=submit]").click()
        await page.locator(".strategy-page [data-timing-idea]").click()
        await expect(page.locator(".timing-ident")).to_contain_text("반도체 설계 · 2차")
        await expect(page.locator(".timing-ident")).to_contain_text("2종목")
        await expect(page.locator("#workIdea")).to_have_value(key)
        await page.select_option("#workVersion", "1")
        await expect(page.locator(".timing-ident")).to_contain_text("3종목")
        self.assertNotIn("반도체 설계", await page.evaluate("JSON.stringify([localStorage,sessionStorage])"))

    async def test_task_demo_preview_matches_edit_and_keeps_research_id(self):
        self.discovery_fixture()
        from tuna_farm import explorer_ideas, idea_inbox
        task = dict(source_id="ui-source", title="사이버 보안-양자내성암호", kind="task",
                    작업유형="리서치", url="https://www.notion.so/task", edited_at="2023-01-02T00:00:00Z")
        idea_inbox.ingest(self.desk.inbox_path, dict(captured_at="2023-02-01T00:00:00Z", records=[task]))
        key = explorer_ideas.intake_choices(self.desk, "사이버보안")[0]["idea_id"]
        page = self.page
        await page.set_viewport_size({"width":390,"height":844})
        await page.locator("[data-desk=develop]").click()
        await expect(page.locator(".candidate-name", has_text="사이버 보안")).to_have_count(1)
        await page.locator(".candidate-name", has_text="사이버 보안").click()
        await page.locator("[data-build-source]").first.click()
        await expect(page.locator("[name=seeds]")).to_have_value("PANW, NET, CSCO")
        await expect(page.locator(".seed-actions")).to_contain_text(key)
        await expect(page.locator(".stock-rows")).to_be_visible()
        await page.locator("[data-reset-draft]").click()
        seeds = page.locator("#seedForm [name=seeds]")
        await seeds.fill("PANW NET")
        await page.locator("#seedForm [type=submit]").click()
        await expect(page.locator(".seed-status")).to_contain_text("3~5개")
        await page.locator("[data-cyber-example]").click()
        await expect(page.locator(".seed-actions")).to_contain_text(key)
        candidate = page.locator(".stock-rows tbody tr").first
        await expect(candidate).to_contain_text("CRWD")
        await expect(page.locator(".stock-rows th")).to_have_text(
            ["", "종목", "잔차 상관", "1개월 수익률 (변동성)", "3개월 수익률 (변동성)"])
        await expect(candidate.locator("summary")).to_contain_text("(CRWD)")
        await candidate.locator("summary").click()
        await expect(candidate.locator("details div")).to_have_text("가상 산업 소개")
        await expect(candidate.locator("td").nth(3)).to_contain_text("% (")
        await page.locator("[data-choose-stock=CRWD]").click()
        await expect(page.locator("[data-remove-stock=CRWD]")).to_be_visible()
        await expect(page.locator(".basket-count")).to_contain_text("60.0%")
        estimated = await page.locator("[data-weight=optimized] b").inner_text()
        await expect(page.locator(".te-box")).to_contain_text("CRWD 추가")
        await page.locator("[data-remove-stock=CRWD]").click()
        await expect(page.locator("[data-weight=optimized] b")).to_have_text("0.00%")
        await expect(page.locator(".te-history")).to_contain_text("2회")
        await page.locator("[data-choose-stock=CRWD]").click()
        await expect(page.locator("[data-weight=optimized] b")).to_have_text(estimated)
        self.assertFalse(self.desk.idea_path.exists())
        self.assertTrue(await page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        await page.locator(".theme-draft [type=submit]").click()
        await expect(page.locator(".strategy-stats")).to_contain_text(estimated)
        await page.locator(".strategy-page [data-timing-idea]").click()
        await expect(page.locator(".timing-ident")).to_contain_text(estimated)
        await expect(page.locator("#workIdea")).to_have_value(key)
        await expect(page.locator(".timing-ident")).to_contain_text("4종목")

    async def test_allocation_round_trip_with_unsaved_then_frozen_revision(self):
        self.discovery_fixture()
        page = self.page
        await page.locator("[data-desk=develop]").click()
        await page.locator(".candidate-name", has_text="반도체 설계").click()
        await page.locator("[name=idea_extras]").fill("ALAB")
        await page.locator("[name=idea_pct]").fill("67")
        await page.locator("#rail [data-step=discovery]").click()
        await expect(page.locator("[data-remove-stock=ALAB]")).to_have_count(1)
        await expect(page.locator("#seedShare")).to_have_value("67")
        await page.locator("#seedShare").fill("65")
        await expect(page.locator(".basket-count")).to_contain_text("65.0%")
        await page.locator("#rail [data-step=inbox]").click()
        await expect(page.locator("[name=idea_pct]")).to_have_value("65")
        await expect(page.locator("[name=idea_extras]")).to_have_value("ALAB")
        await page.locator("[name=idea_mode]").select_option("equal")
        await page.locator("[data-build-source]").click()
        await expect(page.locator("[data-weight=equal]")).to_have_attribute("aria-pressed", "true")
        await expect(page.locator(".chosen-row b")).to_have_text(["25.00%"] * 4)
        self.assertFalse(self.desk.idea_path.exists())
        await page.locator(".theme-draft [type=submit]").click()
        await expect(page.locator(".strategy-lead")).to_contain_text("전체 동일비중")
        key = await page.locator("#workIdea").input_value()
        await page.locator(".strategy-page [data-build-idea]").click()
        await page.locator("#seedShare").fill("70")
        await expect(page.locator(".basket-count")).to_contain_text("70.0%")
        await page.locator("#rail [data-step=inbox]").click()
        await expect(page.locator("[name=idea_pct]")).to_have_value("70")
        await page.locator("[name=idea_seeds]").fill("NVDA, MRVL, ALAB")
        await page.locator("[name=idea_extras]").fill("AVGO")
        await page.locator("#rail [data-step=discovery]").click()
        await expect(page.locator("#seedForm [name=seeds]")).to_have_value("NVDA, MRVL, ALAB")
        await page.locator(".theme-draft [type=submit]").click()
        await expect(page.locator(".strategy-page")).to_contain_text("대표 70.0%")
        await expect(page.locator("#workIdea")).to_have_value(key)
        await page.select_option("#workVersion", "1")
        await expect(page.locator(".strategy-page")).to_contain_text("대표 75.0%")

    async def test_save_revise_and_read_original_idea_without_leaving_page(self):
        page = self.page
        await page.locator("[data-desk=develop]").click()
        await expect(page.locator(".idea-counts .board-metric")).to_have_count(3)
        await expect(page.locator(".idea-counts")).not_to_contain_text("노션 원본")
        await page.locator("#workResult>details>summary").click()
        await expect(self.report).to_be_visible()
        await page.locator("[data-edit=idea_form]").click()
        await self.editor.locator("[name=title]").fill("가상 성장")
        await self.editor.locator("[type=submit]").click()
        await expect(self.editor.locator("[role=alert]")).to_contain_text("투자자")
        self.assertFalse(self.desk.idea_path.exists())
        await self.editor.locator("[name=investor_value]").fill("투자 대상 분산")
        await self.editor.locator("[type=submit]").click()
        await expect(page.locator(".receipt")).to_contain_text("1차")
        await expect(page.locator("#rail [aria-current]")).to_have_text("아이디어 발굴")
        await expect(page.locator(".idea-design [data-build-idea]")).to_be_visible()
        await expect(page.locator(".desk-lead")).to_have_text("투자 대상 분산")
        await expect(page.locator("#workResult>details,[data-proof],[data-version]")).to_have_count(0)
        key = await page.locator("#workIdea").input_value()
        self.assertTrue(key.startswith("idea-"))
        await page.locator("[data-revise]").click()
        await expect(self.editor.locator("[name=title]")).to_have_value("가상 성장")
        await self.editor.locator("[name=title]").fill("두 번째 이름")
        await self.editor.locator("[name=investor_value]").fill("보완한 가설")
        await self.editor.locator("[type=submit]").click()
        await expect(page.locator(".receipt")).to_contain_text("2차")
        await expect(page.locator("#workIdea")).to_have_value(key)
        await expect(page.locator(".desk-lead")).to_have_text("보완한 가설")
        await page.select_option("#workVersion", "1")
        await expect(page.locator(".desk-lead")).to_have_text("투자 대상 분산")
        await page.locator("#rail [data-step=strategy]").click()
        await page.locator("[data-route-back]").click()
        await expect(page.locator("#researchOverview")).to_contain_text("가상 성장")
        await expect(page.locator("#workResult>details,[data-proof],[data-version]")).to_have_count(0)
        await page.locator("[data-revise]").click()
        await expect(self.editor.locator("[name=title]")).to_have_value("가상 성장")
        await self.editor.get_by_role("button", name="취소").click()
        await expect(page.locator("[data-tab=evaluation], [data-panel=evaluation]")).to_have_count(0)
        await page.locator("#rail [data-step=strategy]").click()
        await expect(page.locator("#workVersion")).to_have_value("1")
        await expect(page.locator(".desk-lead")).to_have_text("투자 대상 분산")
        await page.reload()
        await page.locator("[data-desk=develop]").click()
        await page.select_option("#workIdea", key)
        await expect(page.locator(".desk-lead")).to_have_text("보완한 가설")
        self.assertNotIn("가상 성장", await page.evaluate("JSON.stringify([localStorage, sessionStorage])"))

    async def test_library_lookups_do_not_offer_fund_management_actions(self):
        page = self.page
        before = self.desk.path.read_bytes()
        await expect(page.locator("[data-desk=manage]")).to_have_count(0)
        await page.locator("[data-desk=library]").click()
        await expect(page.locator("#tabs [aria-current]")).to_have_text("ETF 리서치")
        await page.locator("[data-tab=compare]").click()
        await expect(page.locator(".work-switch [data-widget]")).to_have_count(3)
        await expect(page.locator("#rail [data-go=compare]")).to_have_count(0)
        await expect(page.locator("#rail [data-step=launch]")).to_be_visible()
        for widget in ("market", "quality", "peers"):
            await page.locator(f"[data-widget={widget}]").click()
            await expect(self.report).to_be_visible()
            await expect(page.locator("#workFund,#workStage,[data-edit=decision_form]")).to_have_count(0)
        await page.locator("[data-tab=knowledge]").click()
        await expect(self.report).to_contain_text("비교 연구 메모")
        await expect(self.report).not_to_contain_text("출시 상품 판단")
        await page.locator("[data-tab=etf]").click()
        await expect(page.locator(".ticker")).to_contain_text(self.tickers[0])
        self.assertEqual(before, self.desk.path.read_bytes())

    async def test_workflow_shortcuts_and_library_preserve_selections(self):
        self.timing_fixture()
        page = self.page
        await expect(page.locator("#globalNav [aria-current]")).to_have_text("신상품 개발")
        await expect(page.locator("#rail [aria-current]")).to_have_text("아이디어 발굴")
        await expect(page.locator("#tabs button")).to_have_text(
            ["아이디어 발굴", "시장 지형도", "종목 발굴 · SVD", "전략 연구", "출시 타이밍"])
        steps = page.locator("#rail [data-step]")
        labels = ["아이디어 발굴", "시장 지형도", "종목 발굴", "전략 연구", "출시 판단", "종합 전망", "타이밍 분석", "ETF 리서치", "연구 기록"]
        await expect(steps).to_have_text(labels)
        await expect(page.locator("#tabs")).to_be_hidden()
        await page.locator("#rail [data-step=analysis]").click()
        await expect(page.locator(".odds-panel")).to_have_count(3)
        await expect(page.locator("#rail [aria-current]")).to_have_text("타이밍 분석")
        await page.locator("#rail [data-step=outlook]").click()
        await expect(page.locator(".timing-grid")).to_be_visible()
        await expect(page.locator(".work-head h1")).to_have_text("종합 전망")
        await page.locator("#menu").click()
        await expect(page.locator("#tabs")).to_be_visible()
        await page.locator("#timingTabs [data-timing-page=analysis]").click()
        await expect(page.locator(".odds-panel")).to_have_count(3)
        await page.locator("#menu").click()
        await expect(page.locator("#rail [aria-current]")).to_have_text("타이밍 분석")
        await page.locator("#rail [data-step=knowledge]").click()
        await expect(steps).to_have_text(labels)
        await expect(page.locator("#rail [aria-current]")).to_have_text("연구 기록")
        await page.locator("#rail [data-step=etf]").click()
        await expect(page.locator("#globalNav [aria-current]")).to_have_text("연구 자료")
        await expect(steps).to_have_text(labels)
        await expect(page.locator("#rail [aria-current]")).to_have_text("ETF 리서치")
        await page.locator("#fundTabs [data-go=favorites]").click()
        await expect(page.locator("#content")).to_contain_text("관심 ETF 없음")
        await page.locator("#fundTabs [data-go=list]").click()
        await page.locator("[data-fund]").nth(1).click()
        await page.locator("#fundTabs [data-go=basket]").click()
        await page.locator("[data-desk=develop]").click()
        await expect(page.locator(".odds-panel")).to_have_count(3)
        await page.locator("[data-desk=library]").click()
        await expect(page.locator("#fundTabs [aria-current]")).to_have_text("설정 바스켓")
        await expect(page.locator(".ticker")).to_have_text(self.tickers[1])
        await page.locator(".brand").click()
        await expect(page.locator("#rail [aria-current]")).to_have_text("아이디어 발굴")
        self.assertFalse(self.desk.idea_path.exists())

    async def test_example_mobile_and_cross_tab_filters(self):
        page = self.page
        await page.set_viewport_size({"width": 390, "height": 844})
        await page.locator("[data-desk=library]").click()
        await page.locator("#fundTabs [data-go=hypothesis]").click()
        await page.locator("[data-desk=proposal]").click()
        await expect(self.editor.locator("[name=title]")).to_have_value("가설 예시")
        await expect(self.editor.locator("[name=reference]")).to_have_value("모의 경쟁 상품")
        await expect(self.editor.locator("[name=brand]")).to_have_value(self.desk.catalog[self.tickers[0]]["name"])
        await self.editor.get_by_role("button", name="취소").click()
        self.assertFalse(self.desk.idea_path.exists())
        await page.locator("[data-desk=library]").click()
        await page.locator("[data-tab=knowledge]").click()
        await expect(self.report).to_be_visible()
        await page.locator("[name=query]").fill("메모")
        await page.locator("#workFilters button[type=submit]").click()
        await expect(page.locator("[name=query]")).to_have_value("메모")
        await expect(self.report).to_be_visible()
        await page.locator("[data-tab=compare]").click()
        await page.locator("[data-widget=quality]").click()
        await expect(self.report).to_be_visible()
        self.assertTrue(await page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        await page.locator("#theme").click()
        await expect(self.report.locator(".tf")).to_have_class("tf light")
        self.assertFalse(self.desk.idea_path.exists())

    async def test_candidate_preview_card_and_version_navigation(self):
        page = self.page
        await page.locator("[data-desk=develop]").click()
        await page.locator("[data-mode=cards]").click()
        await page.locator(".candidate-cards button").filter(has_text="가설 예시").click()
        await expect(page.locator(".preview-card")).to_contain_text("가설 예시")
        await page.locator("[data-draft]").click()
        await expect(self.editor.locator("[name=reference]")).to_have_value("모의 경쟁 상품")
        self.assertFalse(self.desk.idea_path.exists())
        await self.editor.locator("[type=submit]").click()
        await expect(page.locator(".desk-lead")).to_have_text("모의 분산")
        await page.locator("[data-revise]").click()
        await self.editor.locator("[name=investor_value]").fill("분산 재검토")
        await self.editor.locator("[type=submit]").click()
        await expect(page.locator(".desk-lead")).to_have_text("분산 재검토")
        await page.select_option("#workVersion", "1")
        await expect(page.locator(".desk-lead")).to_have_text("모의 분산")
        await expect(page.locator("#workVersion")).to_have_value("1")
        await page.locator("[data-idea-list]").click()
        await expect(page.locator("[data-mode=cards]")).to_have_attribute("aria-pressed", "true")
        await page.locator("[data-register=missing]").click()
        await page.locator("#ideaRegister [data-pick-idea]").first.click()
        await expect(page.locator(".desk-lead")).to_have_text("분산 재검토")

    async def test_workspace_candidates_keep_three_references_in_both_layouts_and_discovery(self):
        self.discovery_fixture()
        page = self.page
        handle = explorer_workspace.ExplorerWorkspace(self.desk).handle
        handle(dict(op="submit", widget="inbox", form="idea_form", params={}, confirm=True,
                    values=dict(title="별도 가설", investor_value="순서 확인")))
        before = self.desk.idea_path.read_bytes()
        stocks = [dict(symbol=s, name="가상 제조사 "+str(i), role="공정 "+str(i), url="https://example.org/"+s)
                  for i, s in enumerate(("AVGO", "NVDA", "MRVL"))]
        local = dict(key="local-manufacturing", title="제조 설비", investor_value="공정 분산", next_check="수주 확인",
                     stocks=stocks, checked="2025-05-15")
        sample = dict(key="ace-469150", title="기존 가설", brand="모의 상품",
                      stocks=[dict(s, symbol=c, name="가상 부품사 "+str(i))
                              for i, (s, c) in enumerate(zip(stocks, ("PANW", "NET", "CSCO")))])
        domestic = dict(local, key="local-kr", title="국내 설비",
                        stocks=[dict(s, symbol=f"{i:06}", market="KR") for i, s in enumerate(stocks, 1)])
        selection = json.dumps([local, sample, domestic])
        (self.desk.team_home / "idea-candidates.json").write_text(selection, encoding="utf-8")
        await page.reload()
        rows = page.locator("[data-candidate-row]")
        await expect(rows.locator("strong")).to_have_text(["제조 설비", "기존 가설", "국내 설비"])
        await expect(rows.locator(".stock-line span")).to_have_count(9)
        await expect(page.locator(".idea-resume")).to_have_count(0)
        await rows.nth(2).locator("button").click()
        await expect(page.locator(".stock-references")).to_contain_text("000001")
        await expect(page.locator("[data-build-source]")).to_be_visible()
        await expect(page.locator("[name=idea_seeds]")).to_have_value("000001, 000002, 000003")
        await expect(page.locator("[data-draft]")).to_be_visible()
        await page.locator("[data-idea-list]").click()
        await page.locator("#ideaSearch").fill("가상부품사")
        await expect(rows).to_have_count(1)
        await page.locator("[data-mode=cards]").click()
        await page.locator(".candidate-cards button").click()
        await expect(page.locator("[name=idea_seeds]")).to_have_value("PANW, NET, CSCO")
        await expect(page.locator(".stock-references a")).to_have_count(3)
        await page.locator("[data-idea-list]").click()
        await page.locator("#ideaSearch").fill("mrvl")
        await page.locator(".candidate-cards button").click()
        await page.locator("[data-draft]").click()
        await expect(self.editor.locator("[name=assets]")).to_have_value(
            "가상 제조사 0 (AVGO), 가상 제조사 1 (NVDA), 가상 제조사 2 (MRVL)")
        await self.editor.get_by_role("button", name="취소").click()
        await page.locator("[data-build-source]").click()
        await expect(page.locator("#seedForm [name=title]")).to_have_value("제조 설비")
        await expect(page.locator("#seedForm [name=seeds]")).to_have_value("AVGO, NVDA, MRVL")
        await expect(page.locator(".chosen-row")).to_have_count(3)
        self.assertEqual(before, self.desk.idea_path.read_bytes())

    async def test_korean_candidate_switches_to_earlier_shared_calendar_and_replays_in_won(self):
        days = self.timing_fixture()["dates"]
        import numpy as np
        from tuna_farm import theme_asia, theme_korea
        symbols = ["005930", "000660", "042700", "000010"]
        stocks = [dict(symbol=s, name="가상 "+s, original=s, listing_id=i, mic="XKRX", isin=f"KR7{s}000")
                  for i, s in enumerate(symbols)]
        prices = 100 * np.exp(np.random.default_rng(5).normal(0, .01, (7, len(days))).cumsum(axis=1))
        pairs = {d: tuple(prices[4:6, i]) for i, d in enumerate(days[:-1])}

        def quotes(_path, _stamp, dates):
            indices = [days.index(d) for d in dates]
            return len(stocks), stocks, prices[:4, indices], prices[-1, indices]

        self.enterContext(patch.object(theme_korea, "source", return_value=(self.desk.team_home, 1, "1"*64)))
        self.enterContext(patch.object(timing_data, "_stamp", return_value=1))
        self.enterContext(patch.object(theme_korea, "calendar", return_value=days))
        self.enterContext(patch.object(theme_korea, "quotes", side_effect=quotes))
        self.enterContext(patch.object(theme_asia, "read", return_value=("2"*64, pairs)))
        local = dict(key="local-kr", title="국내 설비", investor_value="공정 분산", next_check="수주 확인",
                     stocks=[dict(s, role="부품", url="https://example.org/") for s in stocks[:3]])
        path = self.desk.team_home / "idea-candidates.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps([local]), encoding="utf-8")
        page = self.page
        await page.reload()
        await page.locator("[data-candidate-row] button").click()
        await page.locator("[data-build-source]").click()
        await expect(page.locator(".screen-stats")).to_contain_text("KRW")
        await expect(page.locator("#seedForm [name=as_of]")).to_have_value(days[-1])
        await page.locator(".theme-draft [type=submit]").click()
        await expect(page.locator(".strategy-page")).to_contain_text("KODEX 200")
        await expect(page.locator(".strategy-page [data-timing-idea]")).to_have_count(0)
        await page.locator("#rail [data-step=inbox]").click()
        await page.locator("[name=idea_seeds]").fill("2330.TW, 005930, 0981.HK")
        await page.locator("#rail [data-step=discovery]").click()
        await expect(page.locator(".screen-stats")).to_contain_text("대만·홍콩")
        await expect(page.locator("#seedForm [name=as_of]")).to_have_value(days[-2])
        await expect(page.locator(".chosen-row")).to_have_count(3)
        await page.locator(".theme-draft [type=submit]").click()
        await expect(page.locator(".strategy-basis")).to_contain_text("공통 거래일")
        await expect(page.locator(".strategy-page")).not_to_contain_text("SPY")

    async def test_demo_candidates_are_listed_before_saved_ideas_without_writes(self):
        page = self.page
        handle = explorer_workspace.ExplorerWorkspace(self.desk).handle
        handle(dict(op="submit", widget="inbox", form="idea_form", params={}, confirm=True,
                    values=dict(title="별도 가설", investor_value="분산 검토")))
        before = self.desk.idea_path.read_bytes()
        await page.locator("[data-desk=develop]").click()
        rows = page.locator("[data-candidate-row]")
        await expect(rows.nth(0)).to_contain_text("반도체 설계")
        await expect(rows.nth(1)).to_contain_text("사이버 보안")
        await expect(rows.nth(2)).to_contain_text("가설 예시")
        await expect(page.locator(".idea-resume")).to_contain_text("별도 가설")
        await expect(page.locator(".preview-card")).to_have_count(0)
        await rows.nth(1).locator("button").first.click()
        await expect(page.locator(".preview-card")).to_contain_text("양자내성암호")
        await expect(page.locator(".idea-design [data-build-source]")).to_be_visible()
        await page.locator("[data-idea-list]").click()
        await rows.nth(0).locator("button").first.click()
        await expect(page.locator(".preview-card")).to_contain_text("반도체 설계")
        await expect(page.locator("[data-scope=kind]")).to_have_count(0)
        self.assertEqual(before, self.desk.idea_path.read_bytes())

    async def test_inbox_search_detail_and_browser_history_keep_selection_local(self):
        self.discovery_fixture()
        page = self.page
        await page.locator("[data-desk=develop]").click()
        search = page.locator("#ideaSearch")
        await search.fill("아직없는테마")
        await expect(page.locator("[data-clear-search]")).to_be_visible()
        await page.locator("[data-clear-search]").click()
        await search.fill("브로드컴")
        await expect(page.locator(".candidate-name")).to_have_count(1)
        await search.fill("avgo")
        await page.locator("[data-scope=layout][data-mode=cards]").click()
        cards = page.locator(".candidate-cards button")
        await expect(cards).to_have_count(1)
        await cards.first.click()
        await expect(page.locator(".preview-card")).to_contain_text("반도체 설계")
        await page.locator("[name=idea_extras]").fill("ALAB")
        await page.locator("[data-desk=library]").click()
        await expect(page.locator("#fundTabs")).to_be_visible()
        await page.go_back()
        await expect(page.locator("[name=idea_extras]")).to_have_value("ALAB")
        await page.locator("[data-build-source]").click()
        await expect(page.locator(".chosen-row")).to_have_count(4)
        await page.locator("#seedShare").fill("72")
        await expect(page.locator(".basket-count")).to_contain_text("72.0%")
        await page.locator("[data-desk=library]").click()
        await expect(page.locator("#fundTabs")).to_be_visible()
        await page.go_back()
        await expect(page.locator("#seedShare")).to_have_value("72")
        await page.go_back()
        await expect(page.locator("[name=idea_extras]")).to_have_value("ALAB")
        await expect(page.locator("[name=idea_pct]")).to_have_value("72")
        await page.go_back()
        await expect(search).to_have_value("avgo")
        await expect(cards).to_have_count(1)
        await page.go_forward()
        await expect(page.locator(".preview-card")).to_contain_text("반도체 설계")
        await page.locator("[data-idea-list]").click()
        await expect(search).to_have_value("avgo")
        await search.fill("NET")
        await cards.filter(has_text="사이버 보안").first.click()
        await expect(page.locator("[name=idea_seeds]")).to_have_value("PANW, NET, CSCO")
        await expect(page.locator("[name=idea_extras]")).to_have_value("")
        state = await page.evaluate("JSON.stringify([history.state,location.href,localStorage,sessionStorage])")
        for private in ("반도체 설계", "사이버 보안", "AVGO", "avgo", "ALAB"):
            self.assertNotIn(private, state)
        self.assertFalse(self.desk.idea_path.exists())

    async def test_inbox_groups_only_matching_source_versions_and_returns_to_same_row(self):
        page = self.page
        sources = [dict(kind="theme", title=f"모의 조사 {n:02}", idea_id=f"idea-{n}",
                        ref=f"source-{n}", code=f"T{n:02}") for n in range(1, 31)]
        same = dict(sources[-1], ref="dated", observation="시점별 분석", summary="모의 근거")
        older = dict(same, ref="", code="T31", title="이전 조사")

        def project(desk, slug, params):
            if params.get("idea_id"):
                return dict(sources=sources[-1:], themes=[same], selected=None, ideas=[])
            return dict(sources=sources, themes=[same, older], selected=None, ideas=[])

        with patch.object(explorer_workspace.explorer_ideas, "project", side_effect=project):
            await page.locator("[data-desk=develop]").click()
            names = page.locator(".candidate-name")
            row = names.filter(has_text="모의 조사 30")
            await expect(row).to_have_count(1)
            await expect(names.filter(has_text="이전 조사")).to_have_count(1)
            await row.scroll_into_view_if_needed()
            offset = await page.evaluate("scrollY")
            self.assertGreater(offset, 0)
            await row.click()
            await expect(page.locator(".preview-card")).to_contain_text("모의 근거")
            await expect(page.locator("[data-build-source]")).to_be_visible()
            await page.locator("[data-case]").click()
            await expect(page.locator(".preview-card")).to_contain_text("시점별 분석")
            await page.locator("[data-idea-list]").click()
            await expect(row).to_be_in_viewport()
            self.assertAlmostEqual(await page.evaluate("scrollY"), offset, delta=1)
            self.assertFalse(self.desk.idea_path.exists())

    async def test_placed_views_and_search_preset_without_implicit_writes(self):
        page = self.page
        await page.set_viewport_size({"width": 390, "height": 844})
        self.timing_fixture()
        screens = {
            "develop": ["inbox", "atlas", "discovery", "strategy", "timing"],
            "library": ["etf", "compare", "knowledge", "filings", "venture"],
        }
        tested=set()
        for mode, expected in screens.items():
            await page.locator(f"[data-desk={mode}]").click()
            await expect(page.locator("#tabs [data-tab]")).to_have_count(len(expected))
            self.assertEqual(await page.locator("#tabs [data-tab]").evaluate_all(
                "buttons=>buttons.map(b=>b.dataset.tab)"),expected)
            for tab in expected:
                await page.locator(f"[data-tab={tab}]").click()
                if tab=="timing":
                    await expect(page.locator("#timingTabs [aria-current]")).to_have_text("출시 판단")
                    await page.locator("#timingTabs [data-timing-page=outlook]").click()
                    await expect(page.locator(".timing-grid")).to_be_visible()
                    await page.locator("#timingTabs [data-timing-page=launch]").click()
                    await expect(page.locator("#timingTabs [aria-current]")).to_have_text("출시 판단")
                    self.assertTrue(await page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                    continue
                if tab=="etf":
                    await expect(page.locator("#fundTabs [aria-current]")).to_have_text("ETF 개요")
                    self.assertTrue(await page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                    continue
                if tab=="atlas":
                    await expect(page.locator("#workResult")).to_have_attribute("aria-label", "시장 지형도")
                    continue
                if tab=="discovery":
                    await expect(page.locator("#seedForm")).to_be_visible()
                    continue
                choices=await page.locator(".work-switch [data-widget]").evaluate_all(
                    "buttons=>buttons.map(b=>b.dataset.widget)")
                for widget in choices or [tab]:
                    tested.add(widget)
                    if choices:
                        await page.locator(f"[data-widget={widget}]").click()
                    if widget in ("inbox", "strategy"):
                        await page.locator("#workResult>details>summary").click()
                    await expect(self.report).to_be_visible()
                    await expect(page.locator("#researchOverview")).not_to_contain_text("요약 표시 보류")
                    self.assertTrue(await page.evaluate("document.documentElement.scrollWidth <= innerWidth"),
                                    widget)
            if mode!="library":
                continue
            await page.locator("[data-tab=filings]").click()
            await page.locator("[data-preset=revenue]").click()
            await expect(page.locator("[name=filing_text]")).to_have_value("클라우드")
            await expect(page.locator("[name=filing_metric]")).to_have_value("revenue")
            await expect(page.locator(".pending")).to_contain_text("적용 전")
            await page.locator("[data-clear]").click()
            await expect(page.locator("[name=filing_text]")).to_have_value("")
        self.assertTrue({"market","quality","peers","knowledge","venture"} <= tested)
        self.assertFalse({"history","decision","report","funds"}.intersection(tested))
        self.assertFalse(self.desk.idea_path.exists())
