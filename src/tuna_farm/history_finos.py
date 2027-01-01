"""Market selectors and read-only price history views for the research desk."""

import sqlite3

_HTML, _JSON = "/finos/history/", "/tuna-farm/history/"


def _field(key, title, default="", options=(), *, description=None):
    field = {"paramName": key, "type": "text", "label": title, "description": description or title, "value": default}
    if options:
        field["options"] = [{"label": label, "value": value} for value, label in options]
    return field


def view_params():
    page = _field("page", "페이지", "1")
    date = _field("date", "거래일 · 선택",
                  description="현지 거래일을 YYYY-MM-DD로 입력하세요. 비우면 마지막 거래일을 표시합니다.")
    return {
        "quality": [_field("issue", "확인 항목", "gap", [
            ("gap", "거래일 누락"), ("unpriced", "시세 없는 상장 구간"), ("adjustment", "수정 자료 불일치"),
            ("etf_cash", "ETF 분배금 충돌"), ("stock_cash", "주식 배당금 충돌"),
        ]), page],
        "market": [_field("market", "시장", "KR", [("KR", "한국"), ("US", "미국")]),
                   _field("filter", "조회 기준", "attention", [
                       ("attention", "확인 필요 + 판단 보류"), ("zero", "거래량 0인 날 있음"),
                       ("high", "평균 대비 거래량 높은 순"), ("low", "평균 대비 거래량 낮은 순"),
                       ("unresolved", "판단 보류만"), ("review", "확인 필요만"), ("ok", "정상만"), ("all", "전체"),
                   ], description="거래량이 0인 날은 기준일을 포함한 20거래일에서 찾습니다."),
                   _field("search", "종목 검색"), date, page],
        "security": [_field("listing", "상장 ID 또는 종목코드.시장", "3011",
                            description="상장 ID나 005930.XKRX처럼 시장을 붙인 종목코드를 입력하세요."), date],
    }


VIEW_ROUTES = frozenset(prefix + slug for prefix in (_HTML, _JSON) for slug in ("quality", "market", "security"))


def read_view(route, params, views):
    if route not in VIEW_ROUTES:
        raise LookupError
    slug = route.rsplit("/", 1)[-1]
    html = route.startswith(_HTML)
    if html:
        from .history_render import error_page, render
    theme = "light" if params.get("theme") == "light" else "dark"
    try:
        data = views.get(slug, params)
    except (ValueError, OSError, sqlite3.Error) as exc:
        if not html:
            raise
        return error_page(exc, theme)
    return render(data, theme) if html else data
