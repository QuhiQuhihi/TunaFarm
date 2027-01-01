"""Serve immutable ACE monitor reports to FINOS and the optional OpenBB client."""

from .fund_monitor import read_run

_HTML, _JSON = "/finos/funds/", "/tuna-farm/funds/"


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


VIEW_ROUTES = frozenset(prefix + slug for prefix in (_HTML, _JSON) for slug in ("summary", "positions", "nav"))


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
    """Read a registered fund snapshot directly for local validation."""

    def __init__(self, home, *, public_only=False):
        self.home, self.public_only = home, public_only
        data = _read(home, None, public_only=public_only)
        self.default = next(iter(data["funds"]))

    def get(self, route, params):
        return read_view(route, params, self.home, self.default, public_only=self.public_only)
