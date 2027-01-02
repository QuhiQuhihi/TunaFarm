"""Smoke-test the assembled local atlas in headless Chrome, without saved state."""

import re
from threading import Thread

from playwright.sync_api import expect, sync_playwright

if __package__:
    from . import serve
else:
    import serve


def zoom_and_search(page):
    title = page.locator("#ma-map-title")
    expect(title).to_contain_text("대분류")
    for level in ("기본 테마", "세부 테마", "구성 종목 12개"):
        page.locator('[data-zoom="1"]').click()
        expect(title).to_contain_text(level)
    page.locator('[data-zoom="0"]').click()
    expect(title).to_contain_text("대분류")
    search = page.locator("#ma-search")
    for query in ("VRT", "버티브", "데이터센터 전력 인프라", "TH-1248", "CL-2101", "20250630-CL2101-V1"):
        search.fill(query)
        expect(page.locator("#ma-results")).to_contain_text("데이터센터 전력 인프라")
    search.press("Enter")
    expect(page.locator("#ma-date")).to_contain_text("2025.06.30")
    expect(page.locator("#ma-panel")).not_to_contain_text("두 분기 지속")
    page.reload()


def check_filters(page):
    filters = page.locator("#ma-filters")
    page.locator("[data-period=m]").click()
    for key in ("more", "less", "flat"):
        filters.locator(f"[data-filter={key}]").click()
        expect(page.locator("#ma-panel")).to_contain_text("전월 최대 중첩군")
    page.locator("[data-period=q]").click()
    expect(filters.locator("[data-filter=more]")).to_have_count(0)
    for key in ("birth", "merge", "ind", "stay"):
        button = filters.locator(f"[data-filter={key}]")
        button.click()
        expect(button).to_have_attribute("aria-pressed", "true")
        expect(page.locator("#ma-panel h2")).to_contain_text(button.locator("small").inner_text() + "개")


def power_journey(page):
    panel = page.locator("#ma-panel")
    date = page.locator("#ma-date")
    date.click()
    page.locator('#ma-dates [data-date="15"]').click()
    expect(date).to_contain_text("2025.06.30")
    page.locator("[data-filter=split]").click()
    page.locator("#ma-marks [data-mark]").filter(has_text="데이터센터 전력 인프라").click()
    expect(panel.locator("[data-share]")).to_contain_text("CL-2101")
    expect(panel.locator(".facts b").first).to_have_text("10개")
    future = re.compile(r"독립 후보|두 분기 지속|25\.(09|12)|0\.(440|346)")
    expect(panel).not_to_contain_text(future)
    panel.locator("[data-tab=tests]").click()
    expect(panel).to_contain_text("다음 분기까지 확인")
    expect(panel).not_to_contain_text(future)
    panel.locator("[data-compare]").click()
    modal = page.locator("#ma-modal")
    expect(modal.locator('[data-case="2101"] .chip')).to_have_text("분화")
    expect(modal.locator('[data-case="2390"]')).to_have_count(0)
    modal.locator("[data-dismiss]").click()
    next_date = page.locator('[data-step="1"]')
    next_date.click()
    expect(date).to_contain_text("2025.09.30")
    expect(panel.locator(".facts b").first).to_have_text("15개")
    expect(panel.locator(".chip")).to_contain_text("독립 후보")
    for metric, expected in (("후속 내부 상관", "0.440"), ("인접 군집과 교차상관", "0.346")):
        expect(panel.locator(".row").filter(has_text=metric)).to_contain_text(expected)
    expect(panel).not_to_contain_text("두 분기 지속")
    next_date.click()
    expect(date).to_contain_text("2025.12.31")
    expect(panel.locator(".facts b").first).to_have_text("12개")
    expect(panel.locator(".chip")).to_have_text("두 분기 지속")
    expect(panel).to_contain_text("연속 유지")
    page.locator("#ma-modes [data-mode=flow]").click()
    flow = page.locator("#ma-flow")
    expect(flow.locator("svg.flowchart").first).to_be_visible()
    expect(flow).to_contain_text("유지 10개")
    expect(flow).to_contain_text("유입 2개")
    expect(flow).to_contain_text("이탈 5개")
    flow.locator("[data-mode=map]").click()


def basket(page):
    page.locator("[data-basket]").click()
    modal = page.locator("#ma-modal")
    for days in (252, 40, 120, 504):
        button = modal.locator(f'[data-window="{days}"]')
        if days != 252:
            button.click()
        expect(button).to_have_attribute("aria-pressed", "true")
        expect(modal).to_contain_text(f"{days}거래일")
        candidate = modal.locator("[data-candidate]").first
        candidate.click()
        expect(candidate).to_have_attribute("aria-pressed", "true")
        expect(modal.locator(".callout")).to_contain_text("연환산 추적오차")
    modal.locator("[data-dismiss]").click()


def cases(page):
    modal = page.locator("#ma-modal")
    compare = page.locator("#ma-panel [data-compare]")
    for track, title, counts in (
        (2101, "데이터센터 전력 인프라", "10 → 15 → 12"),
        (1035, "반도체 제조·검사장비", "18 → 20 → 24"),
        (1734, "금·은 광산", "18 → 21 → 21"),
        (2700, "전력망·산업시설 건설", "14 → 10 → 14"),
    ):
        if track == 2700:
            page.locator('#ma-time [aria-label="2026.06.30"]').click()
        compare.click()
        case = modal.locator(f':scope > [data-case="{track}"]')
        expect(case).to_contain_text(counts)
        expect(case.locator(".chip")).to_have_text("두 분기 지속")
        case.click()
        expect(page.locator("#ma-flow h2")).to_have_text(title)
        expect(page.locator("#ma-panel [data-share]")).to_contain_text(f"CL-{track}")
        expect(page.locator("#ma-flow svg.flowchart").first).to_be_visible()
    for track, day, state, outcome in (
        (2051, "2025.12.31", "추가 재편", "추가 분화"),
        (2390, "2026.03.31", "계승 중단", "동일성 상실"),
    ):
        page.locator(f'#ma-time [aria-label="{day}"]').click()
        compare.click()
        case = modal.locator(f':scope > [data-case="{track}"]')
        expect(case.locator(".chip")).to_have_text(state)
        case.click()
        expect(modal).to_contain_text(outcome)
        expect(modal.locator("[data-go].row").first).to_be_visible()
        modal.locator("[data-dismiss]").click()


def mobile(page):
    page.set_viewport_size({"width": 390, "height": 844})
    page.reload()
    expect(page.locator("#ma-marks [data-mark]").first).to_be_visible()
    for selector in (None, "#ma-modes [data-mode=flow]", "#ma-panel [data-basket]"):
        if selector:
            page.locator(selector).click()
        overflow = page.evaluate("""() => Array.from(document.querySelectorAll(
            'html,body,#tuna-atlas,#ma-field,#ma-flow,#ma-panel,#ma-modal,.candidate'))
            .filter(el => el.clientWidth && (el.scrollWidth > el.clientWidth || el.scrollWidth > innerWidth))
            .map(el => [el.id || el.className || el.tagName, el.clientWidth, el.scrollWidth])""")
        if overflow:
            raise AssertionError(f"Mobile overflow after {selector or 'load'}: {overflow}")


def main():
    errors = []
    with serve.make_server(port=0) as server, sync_playwright() as playwright:
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            with playwright.chromium.launch(channel="chrome", chromium_sandbox=True) as browser:
                page = browser.new_page(viewport={"width": 1440, "height": 960}, reduced_motion="reduce")
                page.set_default_timeout(7000)

                def restrict(route):
                    request = route.request
                    if request.url != server.url or request.method != "GET":
                        errors.append(f"Unexpected request {request.method} {request.url}")
                        route.abort()
                    else:
                        route.continue_()

                page.context.route("**/*", restrict)
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
                page.goto(server.url)
                for check in (zoom_and_search, check_filters, power_journey, basket, cases, mobile):
                    check(page)
                    if errors:
                        raise AssertionError(errors)
                    print(f"{check.__name__} OK", flush=True)
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
