"""Serve immutable ACE monitor reports to FINOS and the optional OpenBB client."""

from .fund_monitor import read_run
from .history_finos import _field

APP = "Tuna Farm ACE"
_ROOT = {"name": APP, "demo": False, "finos": True, "data_kind": "historical"}
_HTML, _JSON = "/finos/funds/", "/tuna-farm/funds/"
_VIEWS = {
    "summary": ("상품 개요", "ACE ETF별 운용 방식, 공시 기준일과 누락 자료를 확인합니다."),
    "positions": ("보유 내역 · 지수", "설정 바스켓과 실제 보유 내역, 현금, 지수 비중을 구분합니다."),
    "nav": ("NAV · 성과", "기준가격과 시장가격을 대조하고 공시 수익률을 확인합니다."),
}


def definitions(data):
    options = [(ticker, fund["fund_name"] + " · " + ticker) for ticker, fund in data["funds"].items()]
    default = options[0][0]
    widgets, tabs, grouped = {}, {}, []
    for slug, (name, description) in _VIEWS.items():
        wid = "tuna_farm_funds_" + slug
        params, defaults = [], {}
        if slug != "summary":
            grouped.append(wid)
            params.append(_field("fund_id", "ACE ETF", default, options))
            defaults["fund_id"] = default
        if slug == "nav":
            params.extend([_field("window", "NAV 표시 기간", "60", [
                ("20", "최근 20건"), ("60", "최근 60건"), ("252", "최근 252건"), ("all", "전체"),
            ]), _field("page", "NAV 페이지", "1")])
        params.append(_field("run_id", "실행 ID · 선택", description="비우면 최근에 등록한 상품 자료를 표시합니다."))
        widgets[wid] = {
            "name": name, "description": "조회 전용 · " + description, "category": APP, "subCategory": name,
            "type": "html", "endpoint": _HTML[1:] + slug, "gridData": {"w": 40, "h": 28},
            "params": params, "source": ["Tuna Farm"], "exportable": False, "disableRetrievalForCopilot": True,
        }
        tabs[slug] = {"id": slug, "name": name, "layout": [
            {"i": wid, "x": 0, "y": 0, "w": 40, "h": 28, "state": {"params": defaults}},
        ]}
    groups = [{"name": "ACE", "type": "param", "paramName": "fund_id",
               "defaultValue": default, "widgetIds": grouped}]
    return widgets, [{"name": APP, "description": "조회 전용 · ACE ETF 상품 분석", "img": "",
                      "allowCustomization": True, "tabs": tabs, "groups": groups, "prompts": []}]


def _project(run, slug, fund_id):
    info = {k: run[k] for k in ("run_id", "as_of", "phase", "data_kind", "scope", "pinned", "stale",
                               "history_stale", "sha256", "retrospective_only")}
    if slug == "summary":
        funds = []
        for fund in run["funds"].values():
            review = fund["review"]
            row = {k: fund[k] for k in ("fund_id", "fund_name", "isin", "strategy", "benchmark_name", "benchmark_id",
                                        "snapshot_date", "status", "market_check", "statement", "currency")}
            funds.append({**row, "latest": fund["nav"][-1], "nav_count": len(fund["nav"]),
                          "basket_count": len(fund["basket"]), "holdings_count": len(review["holdings"]) or None,
                          "cash": review["cash"], "benchmark_count": len(review["benchmark"]) or None,
                          "tracking": review["tracking"] is not None, "attribution": review["attribution"] is not None,
                          "issues": review["issues"]})
        return {**info, "funds": funds}
    if fund_id not in run["funds"]:
        raise ValueError("Select a registered ACE fund ID.")
    fund = run["funds"][fund_id]
    base = {k: v for k, v in fund.items() if k not in ("nav", "basket", "review")}
    result = {**info, **base, "latest": fund["nav"][-1]}
    if slug == "nav":
        result["nav"] = fund["nav"]
        result["review"] = {k: fund["review"].get(k) for k in ("tracking", "attribution", "actions", "issues", "sources")}
    else:
        result.update(basket=fund["basket"], review=fund["review"])
    return result


VIEW_ROUTES = frozenset(prefix + slug for prefix in (_HTML, _JSON) for slug in _VIEWS)


def _read(home, run_id, *, public_only):
    data = read_run(home, run_id)
    if public_only and data["scope"] != "public":
        raise ValueError("Use a separate manager-key connection for account data.")
    return data


def read_view(route, params, home, default, *, public_only):
    if route not in VIEW_ROUTES:
        raise LookupError
    slug = route.rsplit("/", 1)[-1]
    html = route.startswith(_HTML)
    allowed = {"theme", "run_id"}
    if slug != "summary":
        allowed.add("fund_id")
    if html and slug == "nav":
        allowed.update({"window", "page"})
    if params.keys() - allowed:
        raise ValueError("Unexpected monitor parameter")
    try:
        run = _read(home, params.get("run_id"), public_only=public_only)
        data = _project(run, slug, params.get("fund_id") or default)
        if html:
            from .fund_render import render
            return render(slug, data, params)
        return data
    except (OSError, KeyError, TypeError, ValueError) as error:
        if not html:
            raise ValueError("Check the selected fund and verified run ID.") from error
        from .history_render import _page
        return _page('<div class="notice alert">조회 보류 · 실행 ID, 펀드, 페이지와 저장된 검증 파일을 확인하세요.</div>',
                     params.get("theme"))


class FundConnector:
    demo = False
    read_routes = VIEW_ROUTES | {"/", "/widgets.json", "/apps.json", "/agents.json"}

    def __init__(self, home, *, public_only=False):
        self.home, self.public_only = home, public_only
        data = _read(home, None, public_only=public_only)
        self.default = next(iter(data["funds"]))
        widgets, apps = definitions(data)
        self.discovery = {"/": _ROOT, "/widgets.json": widgets, "/apps.json": apps, "/agents.json": {}}

    def get(self, route, params):
        if route in self.discovery:
            return self.discovery[route]
        return read_view(route, params, self.home, self.default, public_only=self.public_only)
