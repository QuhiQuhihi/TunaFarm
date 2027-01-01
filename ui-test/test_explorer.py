"""Exercise the offline ETF export and local workflows with synthetic Chrome fixtures."""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.async_api import async_playwright, expect

from tuna_farm import (
    explorer,
    explorer_data,
    explorer_server,
    explorer_workspace,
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
        await expect(page.locator("#tabs [aria-current]")).to_have_text("설정 바스켓")
        await expect(page.locator("#stockTable")).to_contain_text("S1010")
        await page.locator("[data-desk=manage]").click()
        await expect(page.locator("#content")).to_contain_text("Tuna Farm Explorer.cmd")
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
        await page.locator("#tabs").get_by_role("button", name="ETF 비교").click()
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
        await page.locator("#tabs [data-go=basket]").click()
        for selector in (".map .tile", "#stockTable button.security"):
            await page.locator(selector).first.click()
            panel = page.get_by_role("dialog")
            await expect(panel).to_contain_text("기업 101-0")
            await expect(panel).to_contain_text("50.00%")
            await page.keyboard.press("Escape")
        self.assertTrue(await page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


class WorkspaceTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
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

    async def test_save_revise_and_read_original_idea_without_leaving_page(self):
        page = self.page
        await page.locator("[data-desk=develop]").click()
        await expect(self.report).to_be_visible()
        await page.locator("[data-edit=idea_form]").click()
        await self.editor.locator("[name=title]").fill("가상 성장")
        await self.editor.locator("[type=submit]").click()
        await expect(self.editor.locator("[role=alert]")).to_contain_text("투자자")
        self.assertFalse(self.desk.idea_path.exists())
        await self.editor.locator("[name=investor_value]").fill("투자 대상 분산")
        await self.editor.locator("[type=submit]").click()
        await expect(page.locator(".receipt")).to_contain_text("1차")
        await expect(self.report).to_contain_text("투자 대상 분산")
        key = await page.locator("#workIdea").input_value()
        self.assertTrue(key.startswith("idea-"))
        await page.locator("[data-revise]").click()
        await expect(self.editor.locator("[name=title]")).to_have_value("가상 성장")
        await self.editor.locator("[name=title]").fill("두 번째 이름")
        await self.editor.locator("[name=investor_value]").fill("보완한 가설")
        await self.editor.locator("[type=submit]").click()
        await expect(page.locator(".receipt")).to_contain_text("2차")
        await expect(page.locator("#workIdea")).to_have_value(key)
        await expect(self.report).to_contain_text("보완한 가설")
        await page.select_option("#workVersion", "1")
        await expect(self.report).to_contain_text("투자 대상 분산")
        await page.locator("[data-tab=inbox]").click()
        await expect(self.report).to_contain_text("가상 성장")
        await page.locator("[data-revise]").click()
        await expect(self.editor.locator("[name=title]")).to_have_value("가상 성장")
        await self.editor.get_by_role("button", name="취소").click()
        await page.locator("[data-tab=verdict]").click()
        await expect(self.report).to_be_visible()
        await page.locator("[name=experiment_id]").fill("미적용")
        await page.locator("[data-edit=verdict_form]").click()
        await expect(self.editor).not_to_be_visible()
        await page.locator("[data-clear]").click()
        await expect(self.report).to_be_visible()
        await page.locator("[data-edit=verdict_form]").click()
        await expect(self.editor).to_contain_text("가상 성장 1차")
        await self.editor.locator("select[name=verdict]").select_option("hold")
        await self.editor.locator("[name=rationale]").fill("자료 부족")
        await self.editor.locator("[name=next_check]").fill("공시 확인")
        await self.editor.locator("[type=submit]").click()
        await expect(page.locator(".receipt")).to_be_visible()
        await expect(self.report).to_contain_text("자료 부족")
        await page.reload()
        await page.locator("[data-desk=develop]").click()
        await page.select_option("#workIdea", key)
        await expect(self.report).to_contain_text("보완한 가설")
        self.assertNotIn("가상 성장", await page.evaluate("JSON.stringify([localStorage, sessionStorage])"))

    async def test_fund_stage_report_and_decision_share_one_selection(self):
        page = self.page
        await page.locator("[data-desk=manage]").click()
        await expect(self.report).to_be_visible()
        await expect(page.locator("#workFund")).to_have_value(self.tickers[0])
        await page.select_option("#workFund", self.tickers[1])
        await page.locator("[data-tab=evidence]").click()
        await page.select_option("#workStage", "forecast")
        await page.locator("[data-tab=report]").click()
        run = self.desk.catalog[self.tickers[1]]["runs"]["forecast"]
        await expect(self.report).to_contain_text(run)
        await expect(page.locator("#workStage")).to_have_value("forecast")
        await expect(page.locator(".work-date")).to_contain_text("KST")
        await page.locator("[data-edit=report_form]").click()
        await expect(self.editor).to_contain_text(run)
        await self.editor.locator("[type=submit]").click()
        await expect(page.locator(".receipt")).to_contain_text("1차")
        await expect(self.report).to_contain_text("1차 보고서 ID")
        await page.locator("[data-widget=decision]").click()
        await expect(self.report).to_be_visible()
        await page.locator("[data-edit=decision_form]").click()
        await expect(self.editor).to_contain_text(run)
        for key in ("choice", "finding", "hypothesis", "counterargument", "next_check"):
            await self.editor.locator(f"[name={key}]").fill("모의 판단 " + key)
        await self.editor.locator("[type=submit]").click()
        await expect(page.locator(".receipt")).to_contain_text("d-")
        await expect(self.report).to_contain_text("모의 판단 choice")
        await page.locator("[data-widget=followup]").click()
        await expect(self.report).to_contain_text("모의 판단 choice")
        await page.locator("[data-edit=review_form]").click()
        await expect(self.editor).not_to_be_visible()
        await expect(page.locator("#notice")).to_contain_text("다른 작성자")
        await page.locator("[data-edit=outcome_form]").click()
        choices = self.editor.locator("select[name=target_id]")
        await expect(choices).to_contain_text("모의 판단 choice")
        await choices.select_option(index=1)
        await self.editor.locator("[name=comment]").fill("다음 검토에 반영")
        await self.editor.locator("[type=submit]").click()
        await expect(self.report).to_contain_text("다음 검토에 반영")
        await page.locator("#globalNav [data-go=overview]").click()
        await expect(page.locator(".ticker")).to_contain_text(self.tickers[1])

    async def test_example_mobile_and_cross_tab_filters(self):
        page = self.page
        await page.set_viewport_size({"width": 390, "height": 844})
        await page.locator("#tabs [data-go=hypothesis]").click()
        await page.locator("[data-desk=proposal]").click()
        await expect(self.editor.locator("[name=title]")).to_have_value("가설 예시")
        await expect(self.editor.locator("[name=reference]")).to_have_value("모의 경쟁 상품")
        await expect(self.editor.locator("[name=brand]")).to_have_value(self.desk.catalog[self.tickers[0]]["name"])
        await self.editor.get_by_role("button", name="취소").click()
        self.assertFalse(self.desk.idea_path.exists())
        await page.locator("[data-tab=knowledge]").click()
        await expect(self.report).to_be_visible()
        await page.locator("[name=query]").fill("메모")
        await page.locator("#workFilters button[type=submit]").click()
        await expect(page.locator("[name=query]")).to_have_value("메모")
        await expect(self.report).to_be_visible()
        await page.locator("[data-desk=manage]").click()
        await page.locator("[data-tab=report]").click()
        await expect(self.report).to_be_visible()
        self.assertTrue(await page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        await page.locator("#theme").click()
        await expect(self.report.locator(".tf")).to_have_class("tf light")
        self.assertFalse(self.desk.idea_path.exists())

    async def test_candidate_preview_card_and_version_navigation(self):
        page = self.page
        await page.locator("[data-desk=develop]").click()
        await expect(page.locator(".preview-card")).to_contain_text("가설 예시")
        await page.locator("[data-mode=cards]").click()
        await expect(page.locator(".candidate-cards")).to_contain_text("가설 예시")
        await page.locator("[data-draft]").click()
        await expect(self.editor.locator("[name=reference]")).to_have_value("모의 경쟁 상품")
        self.assertFalse(self.desk.idea_path.exists())
        await self.editor.locator("[type=submit]").click()
        await expect(page.locator(".desk-lead")).to_have_text("모의 분산")
        await page.locator("[data-revise]").click()
        await self.editor.locator("[name=investor_value]").fill("분산 재검토")
        await self.editor.locator("[type=submit]").click()
        await expect(page.locator(".desk-lead")).to_have_text("분산 재검토")
        await page.locator("[data-version='1']").click()
        await expect(page.locator(".desk-lead")).to_have_text("모의 분산")
        await expect(page.locator("#workVersion")).to_have_value("1")
        await page.locator("[data-tab=inbox]").click()
        await expect(page.locator(".desk-lead")).to_have_text("모의 분산")
        await page.select_option("#workIdea", "")
        await page.locator("[data-register=missing]").click()
        await page.locator("#ideaRegister [data-pick-idea]").first.click()
        await expect(page.locator(".desk-lead")).to_have_text("분산 재검토")

    async def test_management_chart_and_table_follow_fund_selection(self):
        page = self.page
        await page.locator("[data-desk=manage]").click()
        await page.locator("[data-scope=period]").first.click()
        await page.locator("#plot").press("End")
        day = await page.locator("#summary span").first.inner_text()
        await page.locator("[data-mode=rows]").click()
        await expect(page.locator(".trend-table tbody td").first).to_have_text(day)
        await page.locator("[data-team-order=name]").click()
        await expect(page.locator("[data-team-order=name]")).to_have_text("관리 ETF ↓")
        await page.locator("#teamSearch").fill(self.tickers[1])
        await page.locator("[data-team-order=pending]").click()
        await expect(page.locator("[data-team-fund]:visible")).to_have_count(1)
        await page.locator("[data-team-fund]:visible").click()
        await expect(page.locator("#workFund")).to_have_value(self.tickers[1])
        await expect(page.locator("#plot")).to_be_visible()
        await page.locator("[data-review=pending]").click()
        await expect(page.locator("#reviewLog [data-mode=pending]")).to_have_attribute("aria-pressed", "true")
        await page.locator("[data-wide]").click()
        await expect(page.locator("body")).to_have_class("proof-wide")
        await page.keyboard.press("Escape")
        await expect(page.locator("body")).not_to_have_class("proof-wide")
        await page.locator("[data-issuer]").first.click()
        await expect(page.locator("#tabs [aria-current]")).to_have_text("종목 이슈")
        await expect(page.locator(".issuer-picks [aria-pressed=true]")).to_have_count(1)

    async def test_placed_views_and_search_preset_without_implicit_writes(self):
        page = self.page
        await page.set_viewport_size({"width": 390, "height": 844})
        tabs = explorer_workspace.ExplorerWorkspace(self.desk).tabs
        for mode in ("develop", "manage"):
            await page.locator(f"[data-desk={mode}]").click()
            for tab in tabs:
                if tab["manage"] != (mode == "manage"):
                    continue
                await page.locator(f"[data-tab={tab['id']}]").click()
                for widget in tab["widgets"]:
                    if len(tab["widgets"]) > 1:
                        await page.locator(f"[data-widget={widget['id']}]").click()
                    await expect(self.report).to_be_visible()
                    await expect(page.locator("#researchOverview")).not_to_contain_text("요약 표시 보류")
                    self.assertTrue(await page.evaluate("document.documentElement.scrollWidth <= innerWidth"),
                                    widget["id"])
            await page.locator("[data-preset=revenue]").click()
            await expect(page.locator("[name=filing_text]")).to_have_value("클라우드")
            await expect(page.locator("[name=filing_metric]")).to_have_value("revenue")
            await expect(page.locator(".pending")).to_contain_text("적용 전")
            await page.locator("[data-clear]").click()
            await expect(page.locator("[name=filing_text]")).to_have_value("")
        self.assertFalse(self.desk.idea_path.exists())
