"""Read-only FINOS rebalancing application with selectable stage and stress scenario."""

import sqlite3

from .history_finos import _field
from .rebalance_store import Registry

APP = "Tuna Farm Rebalance"
STAGES = {"forecast": "01 · 발표 전 예상", "announcement": "02 · 발표 대조",
          "implementation": "03 · 비중 가설 검토", "post": "04 · 사후 평가", "monitor": "수시 · 매니저 제안"}
_VIEWS = {
    "evidence": ("공시 대조", "공시 전후의 설정 바스켓, 종가와 NAV를 비교합니다."),
    "weights": ("비중 가설 검토", "검토 단계별로 펀드와 지수의 비중 차이, 운용역 제안을 확인합니다."),
    "trading": ("거래 · 성과", "참여율별 거래 소요일, 체결 비용과 NAV 성과를 구분합니다."),
}
_HTML, _JSON = "/finos/rebalance/", "/tuna-farm/rebalance/"


def definitions(store):
    funds = [(k, f'{store.evidence(k)["fund_name"]} · {k}') for k in store.tickers]
    modes = {store.first_stage(k) for k in store.tickers}
    stages = [(k, v) for k, v in STAGES.items() if ("monitor" if k == "monitor" else "forecast") in modes]
    default = store.first_stage(funds[0][0])
    widgets, tabs = {}, {}
    for slug, (name, description) in _VIEWS.items():
        wid = "tuna_farm_rebalance_" + slug
        params = [_field("fund_id", "ACE ETF", funds[0][0], funds)]
        if slug != "evidence":
            params.append(_field("stage", "검토 단계", default, stages))
        if slug == "trading":
            params.append(_field("participation", "참여율 가정", "base", [
                ("base", "등록한 참여율"), ("5", "참여율 5%"), ("10", "참여율 10%"), ("20", "참여율 20%")],
                description="참여율은 거래 소요일 추정에만 적용합니다."))
        widgets[wid] = {"name": name, "description": "조회 전용 · " + description, "category": APP, "subCategory": name,
                        "type": "html", "endpoint": _HTML[1:] + slug, "params": params,
                        "gridData": {"w": 40, "h": 30}, "source": ["Tuna Farm"],
                        "exportable": False, "disableRetrievalForCopilot": True}
        defaults = {p["paramName"]: p["value"] for p in params}
        tabs[slug] = {"id": slug, "name": name, "layout": [
            {"i": wid, "x": 0, "y": 0, "w": 40, "h": 30, "state": {"params": defaults}}]}
    groups = [{"type": "param", "name": name, "paramName": field, "defaultValue": default, "widgetIds": ids}
              for name, field, default, ids in (("ACE", "fund_id", funds[0][0], list(widgets)),
                                                ("Stage", "stage", default, list(widgets)[1:]))]
    return widgets, [{"name": APP, "description": "조회 전용 · ACE ETF 리밸런싱 검토", "img": "", "allowCustomization": True,
                      "tabs": tabs, "groups": groups, "prompts": []}]


def _scenario(market, rate):
    """Reprice capacity only. Both snapshots use identical notionals and participation."""
    def days(snap, amount):
        if snap is not None and snap["daily_value"] > 0:
            return abs(amount) / (rate * snap["daily_value"])
        return None

    rows = [{"security_id": r["security_id"], "baseline": days(r["baseline"], r["trade_value"]),
             "current": days(r["current"], r["trade_value"])} for r in market["rows"]]
    longest = max((r["current"] for r in rows if r["current"] is not None), default=None)
    return {"rate": rate, "rows": rows, "longest": longest, "stress": longest * 2 if longest is not None else None}


def with_participation(view, setting):
    """Keep all trade amounts and fills fixed when varying the volume assumption."""
    setting = setting or "base"
    if setting not in ("base", "5", "10", "20"):
        raise ValueError("Unknown participation assumption")
    market = view["result"].get("market")
    if not market:
        return view
    rate = market["participation_rate"] if setting == "base" else int(setting) / 100
    return {**view, "scenario": _scenario(market, rate)}


VIEW_ROUTES = frozenset({_JSON + "evidence", _JSON + "stage",
                         *(_HTML + slug for slug in _VIEWS)})


def read_view(route, params, store):
    if route not in VIEW_ROUTES:
        raise LookupError
    slug = route.rsplit("/", 1)[-1]
    html = route.startswith(_HTML)
    allowed = {"theme", "fund_id"}
    if slug != "evidence":
        allowed.add("stage")
    if slug == "trading":
        allowed.add("participation")
    if params.keys() - allowed:
        raise ValueError("Unexpected rebalance parameter")
    try:
        ticker = params.get("fund_id") or store.tickers[0]
        if slug == "evidence":
            data = store.evidence(ticker)
        else:
            data = store.stage(ticker, params.get("stage") or store.first_stage(ticker))
            if slug == "trading":
                data = with_participation(data, params.get("participation"))
        if html:
            from .rebalance_render import render
            return render(slug, data, params.get("theme"))
        return data
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, ArithmeticError) as exc:
        if not html:
            raise ValueError("Check the selected fund, stage and registry") from exc
        from .history_render import _page
        return _page('<div class="notice alert">조회 보류 · 등록된 단계와 펀드, 원본 검증 결과를 확인하세요.</div>',
                     params.get("theme"))


class RebalanceConnector:
    demo = False
    read_routes = VIEW_ROUTES | {"/", "/widgets.json", "/apps.json", "/agents.json"}

    def __init__(self, home, *, public_only=False):
        self.store = Registry(home, public_only=public_only)
        widgets, apps = definitions(self.store)
        self.discovery = {
            "/": {"name": APP, "demo": False, "finos": True, "data_kind": self.store.scope},
            "/widgets.json": widgets, "/apps.json": apps, "/agents.json": {},
        }

    def get(self, route, params):
        if route in self.discovery:
            return self.discovery[route]
        return read_view(route, params, self.store)
