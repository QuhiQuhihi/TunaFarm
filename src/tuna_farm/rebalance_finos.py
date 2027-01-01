"""Dated rebalance views and participation scenarios for the research desk."""

import sqlite3

STAGES = {"forecast": "01 · 발표 전 예상", "announcement": "02 · 발표 대조",
          "implementation": "03 · 비중 가설 검토", "post": "04 · 사후 평가", "monitor": "수시 · 매니저 제안"}
_HTML, _JSON = "/finos/rebalance/", "/tuna-farm/rebalance/"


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
                         *(_HTML + slug for slug in ("evidence", "weights", "trading"))})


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
