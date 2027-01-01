"""A separate, authenticated FINOS application for retrospective market data."""
import secrets
import sqlite3
from pathlib import Path

from .history_views import HistoryViews

APP = "Tuna Farm Markets"
_ROOT = {"name": APP, "demo": False, "finos": True, "data_kind": "historical"}
_VIEWS = {
    "quality": ("데이터 품질", "시세 누락과 수정 자료, 분배금·배당금의 불일치를 확인합니다."),
    "market": ("ETF 거래량", "한국·미국 ETF의 기준일 거래량을 직전 20거래일의 평균·중앙값과 비교합니다."),
    "security": ("종목 상세", "종목별 시세와 거래량, 분할·분배금·배당 내역을 확인합니다."),
}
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


def definitions():
    params = view_params()
    widgets, tabs = {}, {}
    for slug, (name, description) in _VIEWS.items():
        wid = "tuna_farm_history_" + slug
        fields = [*params[slug], _field("audit_id", "검증 ID · 선택",
                                        description="비우면 최근 검증을 통과한 시세 자료를 표시합니다.")]
        widgets[wid] = {
            "name": name, "description": "조회 전용 · " + description, "category": APP, "subCategory": name,
            "type": "html", "endpoint": _HTML[1:] + slug, "source": ["Tuna Farm"],
            "gridData": {"w": 40, "h": 28}, "params": fields,
            "exportable": False, "disableRetrievalForCopilot": True,
        }
        defaults = {f["paramName"]: f["value"] for f in fields if f["value"]}
        tabs[slug] = {"id": slug, "name": name, "layout": [
            {"i": wid, "x": 0, "y": 0, "w": 40, "h": 28, "state": {"params": defaults}},
        ]}
    return widgets, [{"name": APP, "description": "조회 전용 · 한국·미국 시세 검증과 ETF 거래량 점검",
                      "img": "", "allowCustomization": True, "tabs": tabs, "groups": [], "prompts": []}]


VIEW_ROUTES = frozenset(prefix + slug for prefix in (_HTML, _JSON) for slug in _VIEWS)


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


class HistoryConnector:
    demo = False
    data_kind = "historical"
    read_routes = VIEW_ROUTES | {"/", "/widgets.json", "/apps.json", "/agents.json"}

    def __init__(self, home):
        self.views = HistoryViews(home)
        widgets, apps = definitions()
        self.discovery = {"/": _ROOT, "/widgets.json": widgets, "/apps.json": apps, "/agents.json": {}}

    def get(self, route, params):
        if route in self.discovery:
            return self.discovery[route]
        return read_view(route, params, self.views)


def local_key(home):
    """Use a dedicated read-only credential, separate from all desk manager keys."""
    path = Path(home) / "finos-reader.key"
    try:
        with path.open("x", encoding="ascii") as f:
            f.write(secrets.token_urlsafe(36))
    except FileExistsError:
        pass
    key = path.read_text(encoding="ascii").strip()
    if len(key) < 32 or not key.isprintable() or any(x.isspace() for x in key):
        raise ValueError("Invalid local history key. Restore the private credential.")
    return key
