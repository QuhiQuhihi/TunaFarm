"""Optional, read-only FINOS widgets. Registration does not place them on a dashboard."""
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from . import fund_render, history_render, widget_feed_status, widget_theme_evidence


@dataclass(frozen=True)
class View:
    name: str
    category: str
    description: str
    fields: tuple[str, ...]
    render: Callable


def _fund(view, desk, params):
    # Use the same registered snapshot as the desk, even after a newer import.
    source = "positions" if view in ("basket", "holdings") else view
    selected = {**params, "fund_id": params.get("fund_id") or next(iter(desk.catalog))}
    data = desk._data("funds", {**selected, "view": source})
    return fund_render.render(view, data, selected)


_FUND = ("fund_id", "run_id")
VIEWS = {
    "fund_status": View("상품 현황", "상품 분석", "등록한 ETF의 공시 기준일과 종가, NAV, 자료 누락을 비교합니다.",
                        _FUND, partial(_fund, "summary")),
    "creation_basket": View("공시 설정 바스켓", "상품 분석", "공시 비중과 설정 단위당 수량을 확인합니다. 실제 보유 내역과 구분합니다.",
                            _FUND, partial(_fund, "basket")),
    "holdings_gap": View("보유·현금·지수 대조", "상품 분석", "기준일 장부와 지수 비중을 대조하고 미확인 항목을 표시합니다.",
                         _FUND, partial(_fund, "holdings")),
    "nav_performance": View("NAV와 성과", "상품 분석", "NAV와 지수의 수익률 차이, 시장 종가와 NAV의 괴리를 구분합니다.",
                            (*_FUND, "window", "page"), partial(_fund, "nav")),
    "theme_evidence": View("테마 조사 근거", "발굴·제안", "선택한 테마 또는 제안 버전의 조사 출처와 미확인 자료를 확인합니다.",
                           ("idea_id", "version"), widget_theme_evidence.render),
    "feed_status": View("수집·보관 현황", "공통 조사", "현재 수집본과 마지막 보관 점검의 버전, 시각, 확인할 사항을 대조합니다.",
                        (), widget_feed_status.render),
}


def render(desk, slug, params, definition):
    # Use the very same parameter set FINOS received, including the restriction
    # on selecting historical public releases from a private holdings desk.
    allowed = {"theme", *(p["paramName"] for p in definition["params"])}
    if (params.keys() - allowed or params.get("theme", "") not in ("", "dark", "light")
            or any(not isinstance(v, str) for v in params.values())):
        return history_render._page('<div class="notice alert" role="alert">조회 보류 · 이 위젯의 선택 항목을 확인하세요.</div>',
                                    params.get("theme"))
    return VIEWS[slug].render(desk, params)
