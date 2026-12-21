"""Korean desk review. Display the reconciled outputs without changing their basis."""

import re
from html import escape

_PHASE = {"monitor": "모니터링", "forecast": "발표 전 예상", "announcement": "발표 직후",
          "implementation": "리밸런싱 시점", "post": "사후 평가"}


def _text(value):
    plain = " ".join(str(value).split())
    return re.sub(r"([\\`*_~\[\]()!|#$])", r"\\\1", escape(plain, quote=False))


def _n(value, unit="", *, signed=False):
    if value is None:
        return "—"
    number = value * 100 if unit in ("%", "%p") else value
    if 0 < abs(number) < .005:
        return f"{number:{'+' if signed else ''}.3g}{unit}"
    return f"{number:{'+' if signed else ''},.2f}{unit}"


def _amount(value, *, signed=False):
    if value is not None and value == int(value):
        return f"{int(value):{'+' if signed else ''},}"
    return _n(value, signed=signed)


def _table(lines, headings, rows):
    lines.extend(["", "| " + " | ".join(headings) + " |", "|---" * len(headings) + "|"])
    lines.extend("| " + " | ".join(cells) + " |" for cells in rows)


def _fund(context):
    strategy = "액티브" if context.get("strategy") == "active" else "패시브"
    name = _text(context["fund_id"])
    if context.get("fund_name"):
        name = f"{_text(context['fund_name'])} ({name})"
    return f"{strategy} · {name}"


def _portfolio(lines, portfolio):
    active = portfolio["strategy"] == "active"
    label = "비교지수" if active else "추종지수"
    s = portfolio["summary"]
    lines.extend(["", "## 포트폴리오 구성", "",
                  f"관측 {_text(portfolio['observed_at'])} · 근거 {_text(portfolio['source_ref'])}", "",
                  (f"현금 제외 보유 종목은 {s['holding_count']}개입니다. 현금 비중은 펀드 "
                  f"{_n(s['cash_weight'], '%')}, {label} {_n(s['benchmark_cash_weight'], '%')}입니다. "
                  f"현금을 포함한 종목별 비중 차이의 절댓값 합계 절반(액티브 셰어)은 "
                  f"**{_n(s['active_share'], '%')}**, 중복 비중은 **{_n(s['overlap'], '%')}**입니다.")])
    if s["top_issuer_id"] is not None:
        lines.extend(["", (f"최대 비중 발행사는 {_text(s['top_issuer_id'])}이며 "
                      f"펀드 비중은 {_n(s['top_issuer_weight'], '%')}입니다.")])
    columns = ["펀드", label, "펀드−지수"]

    def weights(row):
        return [_n(row["fund_weight"], "%"), _n(row["benchmark_weight"], "%"),
                _n(row["active_weight"], "%p", signed=True)]

    _table(lines, ["업종", *columns], (
        [_text(r["sector"]), *weights(r)] for r in portfolio["sectors"]
    ))
    headings = ["종목", "식별자", "업종", *columns]
    show_rationale = active and s["target_turnover"] is None
    if show_rationale:
        headings.append("매니저 판단 근거")
    _table(lines, headings, (
        [_text(r["name"]), _text(r["security_id"]), _text(r["sector"]), *weights(r)]
        + ([_text(r.get("rationale", "")) or "—"] if show_rationale else []) for r in portfolio["rows"]
    ))


def _proposal(lines, portfolio):
    lines.extend(["", "### 매니저 목표 비중 제안", "",
                  ("현재 펀드에서 제안 비중으로 조정할 때의 예상 편도 회전율은 "
                  f"**{_n(portfolio['summary']['target_turnover'], '%')}**입니다. "
                  "현금을 포함하며 실제 주문이나 체결 내역은 반영하지 않았습니다.")])
    _table(lines, ["종목", "현재 펀드", "매니저 제안", "제안−현재", "판단 근거"], (
        [_text(r["security_id"]), _n(r["fund_weight"], "%"), _n(r["target_weight"], "%"),
         _n(r["target_gap"], "%p", signed=True), _text(r.get("rationale", "")) or "—"]
        for r in portfolio["rows"]
    ))


def _etf(lines, etf):
    lines.extend(["", "## ETF 거래 여건과 자금 흐름", "",
                  f"근거 {_text(etf['source_ref'])} · 자료 유효 기간 {_n(etf['max_age_hours'], '시간')}"])
    if not etf["rows"]:
        lines.extend(["", "분석 기준 시각까지 확인된 ETF 자료가 없습니다."])
        return
    lines.extend(["", ("괴리율은 시장가격과 좌당 NAV의 차이를 NAV로 나눈 값입니다. "
                  "양수는 할증, 음수는 할인을 뜻합니다. 호가 스프레드는 매수·매도 호가 중간값 기준입니다.")])
    _table(lines, ["관측 시각", "좌당 NAV", "시장가격", "괴리율", "호가 스프레드", "일 거래대금"], (
        [_text(r["observed_at"]), _amount(r["nav_per_share"]), _amount(r["market_price"]),
         _n(r["premium_bps"], " bp", signed=True), _n(r["spread_bps"], " bp"), _amount(r["daily_value"])]
        for r in etf["rows"]
    ))
    lines.extend(["", ("연속한 두 관측 시점 간 상장 좌수 변화에 기말 좌당 NAV를 곱해 순유입액을 추정합니다. "
                  "분할 등으로 좌수 기준이 달라졌는지 확인하세요. 실제 설정·환매액은 별도 대사가 필요합니다. "
                  "좌당 NAV 변동 효과에는 분배락이 포함될 수 있습니다.")])
    _table(lines, ["관측 시각", "상장 좌수", "순자산", "좌수 변화", "추정 순유입", "좌당 NAV 변동 효과", "잔차"], (
        [_text(r["observed_at"]), _amount(r["shares_outstanding"]), _amount(r["net_assets"]),
         *(_amount(r[k], signed=True) for k in ("shares_change", "estimated_flow", "nav_effect", "aum_residual"))]
        for r in etf["rows"]
    ))


def _attribution(lines, attribution, active):
    s = attribution["summary"]
    label = "초과수익률" if active else "추적 차이"
    lines.extend(["", f"## 단일 기간 {label} 기여도", "",
                  (f"{_text(attribution['start_at'])} → {_text(attribution['end_at'])} · "
                  f"{_text(attribution['basis'])} · 근거 {_text(attribution['source_ref'])}"), "",
                  (f"NAV 수익률 {_n(s['nav_return'], '%')} · 지수 수익률 {_n(s['benchmark_return'], '%')} · "
                  f"**{label}(NAV−지수) {_n(s['excess_bps'], ' bp', signed=True)}**"), "",
                  (f"기초 비중 차이로 설명되는 기여도는 {_n(s['explained_bps'], ' bp', signed=True)}, "
                  f"잔차는 {_n(s['residual_bps'], ' bp', signed=True)}입니다."), "",
                  (f"자료가 있는 기초 비중은 현금을 포함해 펀드 {_n(s['fund_coverage'], '%')}, "
                  f"지수 {_n(s['benchmark_coverage'], '%')}입니다. 종목별 기여도는 "
                  "펀드와 지수의 기초 비중 차이에 해당 종목의 총수익률을 곱해 계산합니다.")])
    _table(lines, ["업종", "기여도"], (
        [_text(r["sector"]), _n(r["active_contribution_bps"], " bp", signed=True)] for r in attribution["sectors"]
    ))
    _table(lines, ["종목", "식별자", "펀드 기초 비중", "지수 기초 비중", "총수익률", "기여도"], (
        [_text(r["name"]), _text(r["security_id"]), _n(r["fund_weight"], "%"), _n(r["benchmark_weight"], "%"),
         _n(r["total_return"], "%", signed=True), _n(r["active_contribution_bps"], " bp", signed=True)]
        for r in attribution["rows"]
    ))
    lines.extend(["", (f"공식 수익률에서 기초 비중으로 계산한 수익률을 뺀 값은 펀드 "
                  f"{_n(s['fund_residual_bps'], ' bp', signed=True)}, 지수 "
                  f"{_n(s['benchmark_residual_bps'], ' bp', signed=True)}입니다. "
                  "두 값의 차이가 잔차입니다. 원인은 별도 근거가 필요합니다.")])


def _index(lines, index, active):
    versions = {"prior_drifted": "변경 전", "forecast": "예상", "announced": "발표",
                "corrected": "정정", "effective": "효력 발생"}
    actions = {"addition": "편입", "deletion": "편출", "reweight": "비중 조정", "unchanged": "유지"}
    keys = [key for key in versions if key in index["sources"]]
    lines.extend(["", "### 비교지수 변경" if active else "### 추종지수 변경", "",
                  (f"{_text(index['valuation_basis'])} · 변경 전과 {versions[index['target']]} 시점의 "
                  f"비중을 비교한 편도 회전율 **{_n(index['one_way_turnover'], '%')}**")])
    _table(lines, ["종목", "구분", *(versions[key] for key in keys), "변동폭"], (
        [_text(r["security_id"]), actions[r["action"]], *(_n(r["weights"][k], "%") for k in keys),
         _n(r["change"], "%p", signed=True)] for r in index["rows"]
    ))


def _market(lines, market):
    s = market["summary"]
    lines.extend(["", "### 시장 상황 변화", "",
                  f"{_text(market['baseline_at'])} → {_text(market['current_at'])}", "",
                  (f"두 시점 모두 관측한 종목의 비중은 바스켓 기준 **{_n(s['covered_weight'], '%')}**, "
                  f"예상 매수·매도 금액 합계 기준 **{_n(s['trade_coverage'], '%')}**입니다. "
                  f"해당 종목의 비중으로 가중한 가격수익률은 {_n(s['weighted_price_return'], '%', signed=True)}, "
                  f"호가 스프레드 변화는 {_n(s['weighted_spread_change_bps'], ' bp', signed=True)}입니다."), "",
                  (f"거래 참여율 {_n(market['participation_rate'], '%')} 가정 시 추정 가능한 종목의 최장 소요 기간은 "
                  f"현재 **{_n(s['max_days_to_trade'], '거래일')}**, 일 거래대금이 절반으로 줄면 "
                  f"**{_n(s['stress_max_days_to_trade'], '거래일')}**입니다. "
                  f"소요 기간을 추정할 수 있는 금액은 총예상 매매대금의 {_n(s['days_trade_coverage'], '%')}입니다."), "",
                  (f"양 시점에 같은 바스켓을 적용한 비교입니다. 바스켓 확정 시각은 {_text(market['basket_available_at'])}입니다. "
                  "예상 매매액은 매수를 양수, 매도를 음수로 표시합니다.")])
    _table(lines, ["종목", "예상 매매액", "가격수익률", "일 거래대금 변화", "스프레드 변화",
                   "변동성 변화", "종가 동시호가 거래대금 변화", "기준 일수", "현재 일수"], (
        [_text(r["security_id"]), _amount(r["trade_value"], signed=True),
         *(_n(r[k], unit, signed=True) for k, unit in (
             ("price_return", "%"), ("daily_value_change", "%"), ("spread_change_bps", " bp"),
             ("volatility_change", "%p"), ("auction_value_change", "%"))),
         *(_n((r[k] or {}).get("days_to_trade")) for k in ("baseline", "current"))]
        for r in market["rows"]
    ))


def _execution(lines, execution):
    t = execution["totals"]
    coverage = "—" if t["coverage_pct"] is None else _n(t["coverage_pct"]) + "%"
    status = {"complete": "전량 체결", "partial": "미체결 잔량 존재",
              "unverified": "체결 자료 불완전", "no_orders": "주문 없음"}
    lines.extend(["", "### 체결 비용 평가", "",
                  (f"**{status[execution['status']]}** · 기준가 {_text(execution['benchmark'])} · "
                  f"주문 기준금액 대비 확인된 체결 비율 {coverage} · NAV {_amount(execution['nav'])}"), "",
                  (f"예상 비용률 확정 {_text(execution['estimate_frozen_at'])} · "
                  f"기준가 및 NAV 확인 {_text(execution['reference_available_at'])}")])
    if t["realized_cost"] is None:
        lines.extend(["", "확인된 체결이 없어 실현 비용 비교를 보류합니다."])
    else:
        lines.extend(["", (f"체결분의 예상 비용은 {_amount(t['matched_estimated_cost'])}, "
                      f"실현 비용은 {_amount(t['realized_cost'])}입니다. 차이는 **{_amount(t['cost_variance'], signed=True)}** "
                      f"(NAV 대비 {_n(t['cost_variance_nav_bps'], ' bp', signed=True)})입니다. "
                      f"양수는 비용 초과를 뜻합니다. 대사 잔차는 {_n(t['reconciliation_residual'])}입니다.")])
    if execution["orders"]:
        _table(lines, ["주문", "종목", "방향", "체결 수량", "미체결 수량", "체결분 예상 비용",
                       "가격 차이 비용", "수수료", "실현 비용", "실현−예상"], (
            [_text(r["order_id"]), _text(r["security_id"]), "매수" if r["side"] == "buy" else "매도",
             *(_amount(r[k]) for k in ("filled_quantity", "unfilled_quantity", "matched_estimated_cost",
                                       "slippage", "fees", "realized_cost")), _amount(r["cost_variance"], signed=True)]
            for r in execution["orders"]
        ))


def _tracking(lines, t, active):
    difference = "초과수익률" if active else "추적 차이"
    risk = "실현 액티브 위험" if active else "추적오차"
    lines.extend(["", "## 비교지수 대비 성과" if active else "## 벤치마크 추적", "",
                  (f"{_text(t['start_at'])} → {_text(t['end_at'])} · {_text(t['basis'])} · "
                  f"{_text(t['frequency'])} {t['count']}개 구간 · 연 {t['periods_per_year']}회 기준 · "
                  f"근거 {_text(t['source_ref'])}"), "",
                  (f"누적수익률은 NAV 기준 {_n(t['nav_return'], '%')}, 지수 기준 {_n(t['index_return'], '%')}입니다. "
                  f"**{difference}(NAV−지수) {_n(t['difference_bps'], ' bp', signed=True)}**")])
    if t["annual_error_bps"] is not None:
        lines.extend(["", (f"**{risk} {_n(t['annual_error_bps'], ' bp')}** · "
                      "각 구간의 펀드와 지수 수익률 차이에 대한 표본 표준편차를 연율화했습니다.")])
    else:
        lines.extend(["", f"{risk} 계산에는 관측 구간이 두 개 이상 필요합니다."])


def _highlights(result):
    active = result["context"].get("strategy") == "active"
    difference = "초과수익률 " if active else "추적 차이 "
    if "tracking" in result:
        t = result["tracking"]
        yield difference + _n(t["difference_bps"], " bp", signed=True)
        if t["annual_error_bps"] is not None:
            yield ("실현 액티브 위험 " if active else "추적오차 ") + _n(t["annual_error_bps"], " bp")
    if "attribution" in result:
        a = result["attribution"]["summary"]
        if "tracking" not in result:
            yield difference + _n(a["excess_bps"], " bp", signed=True)
        yield "단일 기간 기여도 잔차 " + _n(a["residual_bps"], " bp", signed=True)
    if "portfolio" in result:
        p = result["portfolio"]["summary"]
        yield "액티브 셰어 " + _n(p["active_share"], "%")
        if p["target_turnover"] is not None:
            yield "매니저 제안 편도 회전율 " + _n(p["target_turnover"], "%")
    if "etf" in result and result["etf"]["rows"]:
        last = result["etf"]["rows"][-1]
        if last["premium_bps"] is not None:
            yield "마지막 관측 괴리율 " + _n(last["premium_bps"], " bp", signed=True)
    if "index" in result:
        yield ("비교지수" if active else "추종지수") + " 편도 회전율 " + _n(result["index"]["one_way_turnover"], "%")
    if "market" in result:
        s = result["market"]["summary"]
        if s["max_days_to_trade"] is not None:
            yield "관측 종목 최장 소요 기간 " + _n(s["max_days_to_trade"], "거래일")
    if "execution" in result:
        variance = result["execution"]["totals"]["cost_variance_nav_bps"]
        if variance is not None:
            yield "체결분 실현−예상 비용 " + _n(variance, " bp (NAV)", signed=True)


def render(result: dict) -> str:
    """Render a draft from analyze(), including independently successful sections."""
    c = result["context"]
    active = c.get("strategy") == "active"
    benchmark = "비교지수" if active else "추종지수"
    timing = f"분석 기준 {_text(c['as_of'])}"
    if c.get("announcement_at"):
        timing += f" · 발표 {_text(c['announcement_at'])}"
    if c.get("effective_at"):
        timing += f" · 효력 발생 {_text(c['effective_at'])}"
    kind = {"synthetic": "합성 예시", "historical": "과거 자료", "live": "운용 자료"}[c["data_kind"]]
    lines = [
        f"# ETF 운용 분석 · {_fund(c)} · {_PHASE[c['phase']]}", "",
        f"**연구 초안 · 담당자 검토 대기 · {kind}**", "",
        " · ".join(_highlights(result)) or "표시할 계산 요약이 없습니다.", "",
        timing, "",
        (f"{benchmark} {_text(c['benchmark_id'])} · 운용 목적 {_text(c['mandate'])} · "
        f"통화 {_text(c['currency'])} · 환헤지 {_text(c['hedge_policy'])}"), "",
        f"작성 {_text(c['owner'])} · 검토 {_text(c['reviewer'])}", "",
    ]
    if result["checks_failed"] or result["warnings"]:
        lines.extend(["**해당 항목 판단 보류.** 검토자는 아래 예외의 영향과 누락 자료를 확인해 주세요.", ""])
        lines.extend(f"- 검증 실패 · {_text(k)} · {_text(v)}" for k, v in result["checks_failed"].items())
        lines.extend(f"- 주의 · {_text(w)}" for w in result["warnings"])
    else:
        lines.append("입력 형식 및 계산 검사를 통과했습니다. 원자료의 정확성과 한도 준수 여부는 별도 검토가 필요합니다.")
    lines.extend(["", "금액은 보고 통화 기준입니다. — 표시는 자료가 없거나 산출할 수 없는 값입니다."])
    if "portfolio" in result:
        _portfolio(lines, result["portfolio"])
    if "etf" in result:
        _etf(lines, result["etf"])
    if "tracking" in result:
        _tracking(lines, result["tracking"], active)
    if "attribution" in result:
        _attribution(lines, result["attribution"], active)
    has_proposal = "portfolio" in result and result["portfolio"]["summary"]["target_turnover"] is not None
    if has_proposal or {"index", "market", "execution"} & result.keys():
        lines.extend(["", "## 리밸런싱"])
        if has_proposal:
            _proposal(lines, result["portfolio"])
        if "index" in result:
            _index(lines, result["index"], active)
        if "market" in result:
            _market(lines, result["market"])
        if "execution" in result:
            _execution(lines, result["execution"])
    lines.extend(["", "---", "", (f"사례 {_text(result['case_id'])} · 실행 {_text(result['run_id'])} · "
                  f"버전 {_text(result['version'])} · 입력 {_text(c['input_ref'])}"), "",
                  "세부 수치와 근거는 `result.json`에서 확인할 수 있습니다.", ""])
    return "\n".join(lines)


def render_case(history, resources, reports):
    """Read notes in recording order without modifying the original run reports."""
    runs = [entry for entry in history if entry["kind"] == "run"]
    if not runs:
        raise ValueError("unknown ETF case")
    first = runs[0]
    context = reports[first["id"]]["context"]
    benchmark = "비교지수" if context.get("strategy") == "active" else "추종지수"
    fund = f"{_fund(context)} · {benchmark} {_text(first['benchmark_id'])} · {_text(first['currency'])}"
    if context.get("effective_at"):
        fund += f" · 효력 시각 {_text(context['effective_at'])}"
    resource_map = {item["id"]: item for item in resources}
    lines = [
        f"# ETF 운용 분석 사례 · {_text(first['case_id'])}", "",
        "**연구 초안 · 검토 이력 포함**", "",
        fund, "",
        "분석 기준 시각은 당시 이용 가능한 자료의 기준입니다. 메모와 검토에는 실제 기록 시각을 표시합니다.",
    ]
    if first["data_kind"] == "synthetic":
        lines.extend(["", "**합성 예시입니다. 실제 펀드의 성과나 매니저 의견이 아닙니다.**"])
    outcomes = {"checked": "검토 완료", "revise": "수정 필요",
                "unresolved": "판단 보류", "retired": "사용 종료"}
    for run in runs:
        report = reports[run["id"]]
        lines.extend(["", f"## {_text(run['id'])} · {_PHASE[run['phase']]}", "",
                      f"분석 기준 {_text(run['as_of'])} · 작성 {_text(run['owner'])} · 검토 담당 {_text(run['reviewer'])}", "",
                      " · ".join(_highlights(report)) or "표시할 계산 요약이 없습니다."])
        if run["failed_sections"] or run["warning_count"]:
            lines.extend(["", (f"**판단 보류** · 계산 실패 {len(run['failed_sections'])}건 · "
                          f"주의 {run['warning_count']}건 · 해당 실행의 검토서에서 확인하세요.")])
        for entry in history:
            if entry.get("run_id") != run["id"]:
                continue
            origin = {"human": "매니저", "openbb": "OpenBB 에이전트",
                      "trading_r1": "Trading-R1"}[entry["origin"]]
            lines.extend(["", f"### {origin} 메모 · {_text(entry['id'])}", "",
                          f"{_text(entry['owner'])} · 기록 {_text(entry['recorded_at'])}", ""])
            for label, key in (("관찰", "finding"), ("가설", "hypothesis"),
                               ("다른 설명", "counterargument"), ("다음 확인", "next_check")):
                lines.append(f"- **{label}** · {_text(entry[key])}")
            lines.append("- **근거** · " + ", ".join(map(_text, entry["source_refs"])))
            for key in entry.get("resource_ids", []):
                resource = resource_map[key]
                lines.append(f"- **활용 자료** · {_text(resource['title'])} · 버전 {_text(resource['version'])}"
                             f" · {_text(key)} · 담당 {_text(resource['owner'])}")
            if entry["origin"] == "openbb":
                lines.append(f"- **모델** · {_text(entry['model'])} · 프롬프트 {_text(entry['prompt_version'])}")
            if entry["origin"] == "trading_r1":
                lines.append(f"- **세션과 턴** · {_text(entry['r1_session'])} / {_text(entry['r1_turn'])}")
            if ref := entry.get("trading_r1"):
                lines.append(f"- **Trading-R1** · {_text(ref['session_id'])} / {_text(ref['id'])}")
    lines.extend(["", "## 독립 검토", ""])
    reviews = [entry for entry in history if entry["kind"] == "review"]
    if not reviews:
        lines.append("등록된 검토 의견이 없습니다.")
    for item in reviews:
        lines.extend([(f"**{outcomes[item['outcome']]}** · 대상 {_text(item['target_id'])} · "
                      f"{_text(item['owner'])} · 기록 {_text(item['recorded_at'])}"), "",
                      _text(item["comment"]), ""])
    return "\n".join(lines).rstrip() + "\n"
