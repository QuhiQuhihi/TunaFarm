"""OpenBB Workspace definitions and flat projections of already calculated runs.

Contracts: https://docs.openbb.co/workspace/developers/json-specs/widgets-json-reference
and https://docs.openbb.co/workspace/developers/json-specs/apps-json-reference
"""

from .analysis import instant


def _text(field, label, width=145):
    return {"field": field, "headerName": label, "width": width,
            "cellDataType": "text", "chartDataType": "category", "formatterFn": "none"}


def _number(field, label, width=125):
    return {"field": field, "headerName": label, "width": width, "align": "right",
            "cellDataType": "number", "chartDataType": "series", "decimalPlaces": 3}


# Positions use the 40-column Workspace grid. Field names encode the display
# units so that charts and tables receive exactly the same numerical values.
_TABS = {
    "portfolio": ("포트폴리오", {"summary": (0, 0, 22, 14), "sectors": (22, 0, 18, 14),
                           "holdings": (0, 14, 40, 14)}),
    "returns": ("성과와 ETF 거래", {"performance": (0, 0, 20, 14), "attribution": (20, 0, 20, 14),
                              "etf": (0, 14, 40, 14)}),
    "rebalance": ("리밸런싱", {"rebalance": (0, 0, 40, 12), "market": (0, 12, 40, 12),
                          "execution": (0, 24, 40, 6)}),
    "journal": ("분석 기록", {"journal": (0, 0, 40, 24)}),
}
_WEIGHTS = [_number("fund_pct", "펀드 (%)"), _number("benchmark_pct", "비교지수 (%)"),
            _number("active_pp", "펀드−지수 (%p)", 150)]
_VINTAGES = {"prior_drifted": "변경 전", "forecast": "예상", "announced": "발표",
             "corrected": "정정", "effective": "효력 발생"}
_COLUMNS = {
    "summary": ("운용 점검", "분석 기준 시각, 핵심 지표와 검토할 예외입니다. 실행 ID와 근거 ID를 메모에 사용합니다.", [
        _text("metric", "점검 항목", 175), _text("value", "결과", 200), _text("detail", "해석 및 기준", 350),
        _text("run_id", "실행 ID", 190), _text("source_refs", "근거 ID", 240),
        _text("as_of", "분석 기준 시각", 245), _text("fund_id", "펀드 ID"),
    ]),
    "sectors": ("업종별 비중", "현금을 포함한 펀드와 비교지수의 업종별 비중을 비교합니다.", [
        _text("sector", "업종"), *_WEIGHTS,
    ]),
    "holdings": ("종목과 현금", "패시브의 추종 편차와 액티브의 비중 차이를 확인합니다. 목표는 매니저의 제안입니다.", [
        _text("name", "종목명", 165), _text("security_id", "종목 ID", 110), _text("sector", "업종"),
        *_WEIGHTS, _number("target_pct", "목표 (%)"), _number("gap_pp", "목표−현재 (%p)", 155),
        _text("rationale", "매니저 근거", 390), _text("issuer_id", "발행사 ID"),
    ]),
    "performance": ("누적수익률 (%)", "공통 시작점을 0%로 두고 동일한 구간의 수익률을 각각 복리로 누적합니다.", [
        _text("at", "평가 시각", 245), _number("fund_pct", "NAV (%)"), _number("benchmark_pct", "비교지수 (%)"),
    ]),
    "attribution": ("성과 기여도", "기초 비중 차이에 종목별 총수익률을 곱합니다. 마지막 행은 미설명 잔차입니다.", [
        _text("name", "종목명", 160), _number("contribution_bps", "기여도 (bp)"), _text("sector", "업종"),
        _number("fund_pct", "기초 펀드 (%)", 140), _number("benchmark_pct", "기초 지수 (%)", 140),
        _number("return_pct", "총수익률 (%)"), _text("security_id", "종목 ID"),
    ]),
    "etf": ("ETF 거래와 자금 흐름", "괴리율은 NAV 대비 시장가격입니다. 추정 순유입은 좌수 변동에 기말 NAV를 곱한 값입니다.", [
        _text("observed_at", "관측 시각", 240), _number("market_price", "시장가격"), _number("nav_per_share", "좌당 NAV"),
        _number("premium_bps", "괴리율 (bp)"), _number("spread_bps", "스프레드 (bp)", 140),
        _text("currency", "통화", 85), _number("daily_value", "거래대금", 160), _number("net_assets", "순자산", 175),
        _number("estimated_flow", "추정 순유입", 160), _number("nav_effect", "NAV 변동 효과", 160),
        _number("aum_residual", "잔차"), _number("shares_outstanding", "발행 좌수", 155),
    ]),
    "rebalance": ("지수 변경과 매니저 제안", "지수 변경 전후 비중과 매니저의 현재 대비 제안 비중은 구분해 표시합니다.", [
        _text("security_id", "종목 ID"), _text("basis", "비교 기준"), _number("change_pp", "변화 (%p)"),
        _number("target_pct", "비교 비중 (%)", 145),
        *(_number(key + "_pct", label + " (%)") for key, label in _VINTAGES.items()),
    ]),
    "market": ("기초자산 시장 여건", "같은 매매금액과 참여율로 비교합니다. 스트레스는 일 거래대금이 절반인 상황입니다.", [
        _text("security_id", "종목 ID"), _number("price_pct", "가격 변화 (%)", 140),
        _number("spread_change_bps", "스프레드 변화 (bp)", 165), _number("volatility_pp", "변동성 변화 (%p)", 165),
        _number("daily_pct", "거래대금 변화 (%)", 170), _number("auction_pct", "동시호가 대금 변화 (%)", 195),
        _number("before_days", "기준 일수"), _number("current_days", "현재 일수"),
        _number("stress_days", "스트레스 일수", 145), _number("participation_pct", "참여율 (%)"),
    ]),
    "execution": ("체결분 비용 대사", "체결된 수량의 예상 비용과 실현 비용만 비교합니다. 양수는 비용 초과입니다.", [
        _text("status", "체결 자료"), _text("benchmark", "기준가", 175), _number("coverage_pct", "체결 비율 (%)", 140),
        _text("currency", "통화", 80), _number("matched_estimated_cost", "체결분 예상", 145),
        _number("realized_cost", "실현 비용", 145), _number("cost_variance_nav_bps", "실현−예상 (NAV bp)", 190),
        _number("slippage", "가격 차이 비용", 145), _number("fees", "수수료"), _number("reconciliation_residual", "잔차"),
    ]),
    "journal": ("매니저 분석 기록", "선택한 ETF의 실행별 관찰과 가설, 다른 설명, 후속 검토를 비교합니다.", [
        _text("recorded_at", "기록 시각", 240), _text("owner", "담당자", 130), _text("origin", "작성 주체", 130),
        _text("finding", "관찰", 310), _text("hypothesis", "가설", 310), _text("counterargument", "다른 설명", 310),
        _text("next_check", "다음 확인 사항", 280), _text("review", "검토", 220), _text("as_of", "분석 기준 시각", 240),
        _text("source_refs", "근거 ID", 260), _text("trading_r1", "Trading-R1 근거", 210),
        _text("run_id", "실행 ID", 195), _text("case_id", "사례 ID", 195),
        _text("fund_id", "펀드 ID", 160), _text("id", "기록 ID", 215),
    ]),
}
WIDGET_IDS = tuple(_COLUMNS)
_CHARTS = {"sectors": ("groupedBar", "sector"), "performance": ("line", "at")}
_STRATEGY = {"active": "액티브", "passive": "패시브"}


def _key(item):
    result = item["result"]
    return instant(result["context"]["as_of"]), result["run_id"]


def select_item(items, fund_id, run_id=None):
    """Select a whole run, never filling absent sections from an earlier one."""
    if run_id is not None:
        item = items.get(run_id)
        if not item or item["result"]["context"]["fund_id"] != fund_id:
            raise ValueError("unknown run for selected fund")
        return item
    matches = (i for i in items.values() if i["result"]["context"]["fund_id"] == fund_id)
    latest = max(matches, key=_key, default=None)
    if latest is None:
        raise ValueError("unknown fund_id")
    return latest


def _selector(items):
    latest = {}
    for item in items.values():
        fund = item["result"]["context"]["fund_id"]
        if fund not in latest or _key(item) > _key(latest[fund]):
            latest[fund] = item
    if not latest:
        raise ValueError("load at least one ETF run")
    options = []
    for fund, item in latest.items():
        ctx = item["result"]["context"]
        name = ctx.get("fund_name", fund)
        options.append({"label": f"{name} · {_STRATEGY[ctx['strategy']]}",
                        "value": fund, "extraInfo": {"description": fund}})
    return {"paramName": "fund_id", "type": "text", "label": "ETF", "value": next(iter(latest)),
            "description": "펀드별 최신 분석 기준 시각", "options": options}


def widgets(items):
    """Relative routes work on any approved backend host or port."""
    selector = _selector(items)
    definitions = {}
    for category, layout in _TABS.values():
        for slug, (_, _, width, height) in layout.items():
            name, description, columns = _COLUMNS[slug]
            table = {"columnsDefs": [dict(col) for col in columns], "enableCharts": slug != "journal"}
            if slug in _CHARTS:
                chart, field = _CHARTS[slug]
                table["chartView"] = {"enabled": True, "chartType": chart,
                                      "cellRangeCols": {chart: [field, "fund_pct", "benchmark_pct"]}}
            definitions["tuna_farm_" + slug] = {
                "name": name, "description": description, "category": "Tuna Farm ETF", "subCategory": category,
                "endpoint": "tuna-farm/" + slug, "type": "table", "gridData": {"w": width, "h": height},
                "params": [dict(selector)], "data": {"table": table}, "source": ["Tuna Farm"],
                "exportable": False, "disableRetrievalForCopilot": True,
            }
    journal = definitions["tuna_farm_journal"]
    journal["params"].append({"paramName": "owner", "type": "text", "label": "담당자",
                              "description": "비워 두면 모든 담당자의 기록을 표시합니다."})
    # Long notes remain plain text. Workspace shows overflow on hover.
    for column in journal["data"]["table"]["columnsDefs"]:
        if column["field"] in ("finding", "hypothesis", "counterargument", "next_check", "review"):
            column["headerTooltip"] = "긴 내용은 해당 셀에 마우스를 올려 확인하세요."
    return definitions


def apps(items):
    default = _selector(items)["value"]
    tabs = {}
    for key, (name, layout) in _TABS.items():
        tabs[key] = {"id": key, "name": name, "layout": [
            {"i": "tuna_farm_" + slug, "x": x, "y": y, "w": width, "h": height,
             "state": {"params": {"fund_id": default}}}
            for slug, (x, y, width, height) in layout.items()
        ]}
    return [{"name": "Tuna Farm ETF", "description": "패시브·액티브 ETF의 포트폴리오, 성과, 거래와 리밸런싱을 검토합니다.",
             "img": "", "allowCustomization": True, "tabs": tabs, "prompts": [],
             "groups": [{"name": "Group 1", "type": "param", "paramName": "fund_id",
                         "defaultValue": default, "widgetIds": ["tuna_farm_" + key for key in WIDGET_IDS]}]}]


def _pct(value):
    return None if value is None else value * 100


def _summary(result):
    ctx = result["context"]
    active = ctx["strategy"] == "active"
    kind = {"synthetic": "합성 예시", "historical": "과거 자료", "live": "운용 자료"}[ctx["data_kind"]]
    phase = {"monitor": "일상 점검", "forecast": "발표 전 예상", "announcement": "발표",
             "implementation": "실행", "post": "사후 평가"}[ctx["phase"]]
    rows = []

    def add(metric, value, detail="", ref=None):
        rows.append({"metric": metric, "value": value, "detail": detail, "run_id": result["run_id"],
                     "source_refs": ref or ctx["input_ref"], "as_of": ctx["as_of"], "fund_id": ctx["fund_id"]})

    def figure(metric, value, unit, detail="", ref=None):
        if value is not None:
            add(metric, f"{value:,.3f} {unit}", detail, ref)

    add("검토 대기 · " + kind, ctx.get("fund_name", ctx["fund_id"]),
        f"{_STRATEGY[ctx['strategy']]} · {phase} · {ctx['currency']} · {ctx['benchmark_id']}")
    for section, reason in result["checks_failed"].items():
        add("판단 보류", section, reason)
    if t := result.get("tracking"):
        figure("초과수익률" if active else "추적 차이", t["difference_bps"], "bp",
               f"{t['start_at']} → {t['end_at']}", t["source_ref"])
        figure("연율 액티브 위험" if active else "연율 추적오차", t["annual_error_bps"], "bp",
               f"{t['frequency']} · {t['count']}개 구간 · {t['basis']}", t["source_ref"])
    if p := result.get("portfolio"):
        s = p["summary"]
        for metric, field in (("액티브 셰어", "active_share"), ("지수 중복 비중", "overlap"),
                              ("현금", "cash_weight"), ("매니저 제안 회전율", "target_turnover")):
            figure(metric, _pct(s[field]), "%", p["observed_at"], p["source_ref"])
        figure("최대 발행사 비중", _pct(s["top_issuer_weight"]), "%", s["top_issuer_id"], p["source_ref"])
    if index := result.get("index"):
        target = index["target"]
        figure("지수 편도 회전율", _pct(index["one_way_turnover"]), "%",
               _VINTAGES[target] + " 기준", index["sources"][target]["ref"])
    if market := result.get("market"):
        s = market["summary"]
        figure("관측 종목 최장 일수", s["max_days_to_trade"], "일", market["current_at"])
        figure("일수 산출 가능 비율", _pct(s["days_trade_coverage"]), "%", "예상 총매매대금 기준")
    if execution := result.get("execution"):
        figure("체결분 비용 차이", execution["totals"]["cost_variance_nav_bps"], "bp",
               "실현−예상 · NAV 기준")
    for warning in result["warnings"]:
        if warning == "Reported and modeled returns differ. Residual causes require independent evidence.":
            warning = "실제 상대수익률과 기여도 합계가 다릅니다. 잔차의 원인을 별도 자료로 확인하세요."
        add("검토 필요", "주의", warning)
    return rows


def _rebalance(result):
    for row in result.get("index", {}).get("rows", []):
        weights = row["weights"]
        key = result["index"]["target"]
        yield {"security_id": row["security_id"], "basis": "지수 · " + _VINTAGES[key],
               "change_pp": _pct(row["change"]), "target_pct": _pct(weights[key]),
               **{name + "_pct": _pct(weights.get(name)) for name in _VINTAGES}}
    for row in result.get("portfolio", {}).get("rows", []):
        if row.get("target_weight") is not None:
            yield {"security_id": row["security_id"], "basis": "매니저 제안",
                   "prior_drifted_pct": _pct(row["fund_weight"]), "target_pct": _pct(row["target_weight"]),
                   "change_pp": _pct(row["target_gap"])}


def _projection(result, widget):
    if widget == "summary":
        yield from _summary(result)
    elif widget in ("holdings", "sectors"):
        key = "rows" if widget == "holdings" else "sectors"
        for row in result.get("portfolio", {}).get(key, []):
            yield {**row, "fund_pct": _pct(row["fund_weight"]), "benchmark_pct": _pct(row["benchmark_weight"]),
                   "active_pp": _pct(row["active_weight"]), "target_pct": _pct(row.get("target_weight")),
                   "gap_pp": _pct(row.get("target_gap"))}
    elif widget == "performance":
        for row in result.get("tracking", {}).get("series", []):
            yield {"at": row["at"], "fund_pct": _pct(row["fund"]), "benchmark_pct": _pct(row["benchmark"])}
    elif widget == "attribution" and "attribution" in result:
        section = result["attribution"]
        for row in section["rows"]:
            yield {**row, "fund_pct": _pct(row["fund_weight"]), "benchmark_pct": _pct(row["benchmark_weight"]),
                   "return_pct": _pct(row["total_return"]), "contribution_bps": row["active_contribution_bps"]}
        yield {"name": "미설명 잔차", "contribution_bps": section["summary"]["residual_bps"]}
    elif widget == "etf":
        for row in reversed(result.get("etf", {}).get("rows", [])):
            yield {**row, "currency": result["context"]["currency"]}
    elif widget == "rebalance":
        yield from _rebalance(result)
    elif widget == "market" and "market" in result:
        section = result["market"]
        for row in section["rows"]:
            current = row["current"] or {}
            yield {"security_id": row["security_id"], "price_pct": _pct(row["price_return"]),
                   "spread_change_bps": row["spread_change_bps"], "volatility_pp": _pct(row["volatility_change"]),
                   "daily_pct": _pct(row["daily_value_change"]), "auction_pct": _pct(row["auction_value_change"]),
                   "before_days": (row["baseline"] or {}).get("days_to_trade"),
                   "current_days": current.get("days_to_trade"), "stress_days": current.get("stress_days_to_trade"),
                   "participation_pct": _pct(section["participation_rate"])}
    elif widget == "execution" and "execution" in result:
        section = result["execution"]
        status = {"complete": "전량 체결", "partial": "부분 체결", "unverified": "미확인", "no_orders": "주문 없음"}
        yield {**section["totals"], "status": status[section["status"]], "benchmark": section["benchmark"],
               "currency": section["currency"]}


def tables(items, widget, fund_id, run_id=None):
    """Return only declared fields. Journal history has a separate fund-wide handler."""
    if widget not in WIDGET_IDS or widget == "journal":
        raise ValueError("unknown analysis widget")
    result = select_item(items, fund_id, run_id)["result"]
    fields = [column["field"] for column in _COLUMNS[widget][2]]
    return [{key: row.get(key) for key in fields} for row in _projection(result, widget)]
