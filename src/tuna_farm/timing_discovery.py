"""Local stock screen and explicitly saved themes pinned to a market snapshot."""
from bisect import bisect_right
from datetime import date

from . import development_workspace, periods, theme_markets


def _name(row, coverage):
    name = coverage["name_kr"] or row["name"]
    return name.removesuffix(f'({row["symbol"]})').strip() or name


def _selection(desk, as_of, snapshot, window, *, seeds=None):
    windows = periods.THEME_WINDOWS if seeds is not None else periods.SVD_WINDOWS
    if (not development_workspace._team(desk) or type(window) is not int or window not in windows
            or not isinstance(as_of, str) or date.fromisoformat(as_of).isoformat() != as_of):
        raise ValueError("종목 분석 조건을 확인하세요.")
    region = theme_markets.for_seeds(seeds) if seeds is not None else "us"
    panel = theme_markets.panel(region)
    end = bisect_right(panel["dates"], as_of)
    if panel["snapshot"] != snapshot:
        raise ValueError("시세가 변경되었습니다. 다시 조회하세요.")
    if not end or panel["dates"][end-1] != as_of:
        raise ValueError("선택한 기준일의 공통 종가를 확인하세요.")
    return panel, end


def context(desk, row, seeds=None):
    """Load dates only when entering the builder. Keep external page IDs off the wire."""
    from . import explorer_ideas
    demos = explorer_ideas.demo_choices(desk)
    basket = (row or {}).get("basket") or {}
    region = theme_markets.for_seeds(basket.get("seeds", []) if seeds is None else seeds)
    panel = theme_markets.panel(region)
    selected = None
    if row:
        selected = dict(title=row["title"], version=row["version"],
                        investor_value=row.get("investor_value", ""),
                        symbols=[m["symbol"] for m in basket.get("members", [])],
                        seeds=basket.get("seeds", []), window=basket.get("window", 252),
                        as_of=basket.get("as_of", ""), method=basket.get("method", ""),
                        weighting=basket.get("weighting", "equal" if basket else "optimized"),
                        seed_pct=basket.get("seed_pct", 60))
        if "atlas_origin" in basket:
            from . import explorer_atlas
            origin = selected["atlas_origin"] = basket["atlas_origin"]
            # A missing map must not prevent an existing basket from reopening.
            if panel["snapshot"] == basket["snapshot"]:
                try:
                    known, members = explorer_atlas.observation(origin["snapshot_id"], panel["snapshot"])
                except ValueError:
                    pass
                else:
                    if known == origin:
                        selected["atlas_members"] = members
    return dict(snapshot=panel["snapshot"], latest=panel["dates"][-1], first=panel["dates"][0],
                demos=demos, selected=selected, **theme_markets.describe(region))


def _analysis(desk, p):
    from . import theme_neighbors
    panel, _ = _selection(desk, p.get("as_of"), p.get("snapshot"), p.get("window"), seeds=p.get("seeds", []))
    return theme_neighbors.analyze(panel, p["as_of"], p["window"], p.get("seeds"),
                                   p.get("symbols"), p.get("query", ""), seed_pct=p.get("seed_pct", 60))


def neighbors(desk, request):
    """Enrich the local screen only after computing stock-level rankings."""
    result = _analysis(desk, request)
    if result["market"] == "us":
        from . import stock_profiles
        for key in ("rows", "matches"):
            for r in result[key]:
                r["industry"] = stock_profiles.describe(r["symbol"], r["isin"], request["as_of"])
    return result


def screen(desk, as_of, snapshot, window, query=""):
    from . import timing_coverage, timing_stocks, timing_svd
    panel, stop = _selection(desk, as_of, snapshot, window)
    if type(query) is not str or len(query) > 96:
        raise ValueError("미국 종목명 또는 티커를 확인하세요.")
    days = panel["dates"][:stop]
    prices = {k: v[:stop] for k, v in panel["prices"].items()}
    scores = timing_svd.market_scores(days, prices, window)
    # Resolve a short watch list against the same dated scan. Never append a proposal on lookup.
    terms = list(dict.fromkeys(t.strip() for t in query.split(",") if t.strip()))
    if len(terms) > 6:
        raise ValueError("검색은 한 번에 6종목까지 가능합니다.")
    stocks = timing_stocks.analyze(days, scores, window, terms[0] if terms else "", snapshot=snapshot, limit=100)
    matches = [stocks["lookup"]] if stocks["lookup"] else []
    for term in terms[1:]:
        found = timing_stocks.analyze(days, scores, window, term, snapshot=snapshot, limit=1)
        if found["lookup"]:
            matches.append(found["lookup"])
        else:
            stocks["issues"].append(f"{term} · 종목 미확인")
    matches = list({m["isin"]: m for m in matches}.values())
    rows = stocks["rows"] + matches
    coverage = timing_coverage.analyze([r["isin"] for r in rows], as_of)
    hits = coverage.pop("stocks")
    for r in rows:
        r["basket"] = hits[r["isin"]]
        r["name"] = _name(r, r["basket"])
    return {**stocks, "coverage": coverage, "matches": matches}


def save(desk, owner, request):
    from . import timing_coverage, timing_stocks, workflow_research
    if request.get("confirm") is not True:
        raise ValueError("테마 바스켓 저장을 확인하세요.")
    p = request.get("values")
    fields = {"as_of", "snapshot", "window", "symbols", "title", "investor_value", "idea_id", "version"}
    stock_pc1 = type(p) is dict and "seeds" in p
    if stock_pc1:
        fields |= {"seeds", "source_ref"}
        if "atlas_snapshot_id" in p:
            fields.add("atlas_snapshot_id")
            if (not isinstance(p["atlas_snapshot_id"], str) or not 1 <= len(p["atlas_snapshot_id"]) <= 64
                    or p.get("idea_id") or p.get("version") or p.get("source_ref")):
                raise ValueError("시장 지형도에서 선택한 관측은 새 바스켓에만 연결할 수 있습니다.")
        if "weighting" in p or "seed_pct" in p:
            fields |= {"weighting", "seed_pct"}
            if p.get("weighting") not in ("optimized", "equal"):
                raise ValueError("비중 방식을 확인하세요.")
    if (type(p) is not dict or set(p) != fields
            or not all(type(p[k]) is str for k in ("title", "investor_value", "idea_id", "version"))
            or type(p["symbols"]) is not list or not 1 <= len(p["symbols"]) <= 30
            or not all(type(s) is str and 1 <= len(s) <= 32 for s in p["symbols"])
            or not isinstance(p.get("source_ref", ""), str)
            or bool(p["idea_id"]) != bool(p["version"] or p.get("source_ref"))):
        raise ValueError("저장할 테마와 종목 선택을 확인하세요.")
    # Recompute all observations, including the target and the final TE, at explicit save.
    extra = {}
    if stock_pc1:
        result = _analysis(desk, p)
        members = result["members"]
        # Legacy clients without a mode still select equal weights. All newly
        # computed TE values and allocations share the quarterly convention.
        mode = p.get("weighting", "equal")
        extra = dict(method="stock_pc1_quarterly", seeds=[r["symbol"] for r in result["seeds"]],
                     weighting=mode, seed_pct=result["seed_pct"],
                     weights=result["weights"] if mode == "optimized" else [1 / len(members)] * len(members),
                     equal_te=result["tracking_error"], optimized_te=result["optimized_te"],
                     **{k: result[k] for k in ("start", "market_corr", "eligible")})
        extra["tracking_error"] = extra[mode + "_te"]
    else:
        panel, end = _selection(desk, p["as_of"], p["snapshot"], p["window"])
        members = timing_stocks.resolve(panel["dates"][:end], p["symbols"], snapshot=panel["snapshot"])
    if not stock_pc1:
        names = timing_coverage.analyze([m["isin"] for m in members], p["as_of"])["stocks"]
    basket = dict(as_of=p["as_of"], snapshot=p["snapshot"], window=p["window"], **extra,
                  members=[dict(name=m["name"] if stock_pc1 else _name(m, names[m["isin"]]),
                                **{k: m[k] for k in ("symbol", "isin", "listing_id", "mic")})
                           for m in members])
    return workflow_research.save_basket(desk, owner, basket, p["title"], p["investor_value"],
                                         idea_id=p["idea_id"], version=p["version"],
                                         source_ref=p.get("source_ref", ""),
                                         atlas_snapshot_id=p.get("atlas_snapshot_id", ""))
