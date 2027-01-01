"""Korean review views. Retrospective disclosures never feed the simulated decisions."""

from .fund_render import _bp, _issue, _pct, _preview, _security_label, _stamp, _strategy
from .history_render import _details, _e, _line, _metrics, _n, _page, _section, _table
from .rebalance_finos import STAGES

_LABELS = {"prior_drifted": "변경 전", "forecast": "예상", "announced": "발표", "corrected": "정정", "effective": "효력"}
_STYLE = """<style>
.tf .story{margin:10px 0 0;max-width:86ch;line-height:1.7}
.tf .metric strong{font-size:clamp(19px,2vw,28px)}
.tf .notice b{color:var(--ink)}
.tf .source{padding-top:9px;color:var(--quiet);font-size:12px}
</style>"""
_WARNINGS = {
    "No opening account book. Index moves do not imply trades.": "기초 잔고가 없어 지수 변경에 따른 거래를 확인할 수 없습니다.",
    "No manager target. Proposed turnover is unknown.": "운용역의 목표 비중이 없어 제안 회전율을 계산할 수 없습니다.",
    "Retrospective sizing. Basket became available after the first quote cutoff.": "첫 호가 시점 이후에 확인한 거래 목록으로 소요일을 추정했습니다.",
    "Effective version unavailable. Only a provisional comparison is shown.": "효력 파일을 확인하지 못해 잠정 결과를 표시합니다.",
    "Execution incomplete. Withhold full-order conclusions.": "전체 주문의 체결 결과는 확인되지 않았습니다.",
    "Too few observations for annualized realized active risk.": "연율 액티브 위험을 계산하기에는 관측 기간이 짧습니다.",
    "Too few observations for annualized tracking error.": "연율 추적오차를 계산하기에는 관측 기간이 짧습니다.",
}


def _delta(x):
    if x is None:
        return '<span class="muted">미확인</span>'
    color = "blue" if x < 0 else "accent" if x > 0 else "muted"
    return f'<span class="{color}">{x*100:+.2f}%p</span>'


def _head(d, title):
    if "stage" not in d:
        stamp = "공개 자료 · 사후 관측"
        detail = "공시 기준일 " + _e(d["snapshot_date"])
    else:
        stamp = "모의 실습 · 일시와 종목, 비중, 거래, 성과는 가상" if d["data_kind"] == "synthetic" else "운용 자료 · 검토 대기"
        detail = "분석 기준 " + _stamp(d["result"]["context"]["as_of"])
    return (_STYLE + '<header class="titleline"><div><div class="kicker">리밸런싱　·　'
            + title + f'</div><h1>{_e(d["fund_name"])}</h1><small>{_e(d["fund_id"])}　·　{_strategy(d)}'
            + f'　·　{_e(d["benchmark_id"])}　·　KRW</small></div><aside><b class="warn">{stamp}</b>'
            + f'<small>{detail}</small></aside></header>')


def _window(w):
    first, last = w["before"], w["after"]
    paired = w["paired"]
    out = _section(_e(w["anchor"]) + "　" + _e(w["meaning"]),
                   _e(w["notice"]) + "　·　게시 " + _e(w["published"]))
    out += _metrics(
        ("설정 바스켓 항목", f'{first["count"]} → {last["count"]}', f'{_e(first["date"])} → {_e(last["date"])}', ""),
        ("공통 항목", _n(paired), "식별자 일치", "accent"),
        ("이전만 / 이후만", f'{first["count"]-paired} / {last["count"]-paired}', "비중 차이 계산에서 제외", "warn"),
        ("공통 항목 비중", _pct(w["paired_weight_after"]), "이전 " + _pct(w["paired_weight_before"]), "blue"))
    common = [r for r in w["rows"] if r["status"] == "paired"]
    only = [r for r in w["rows"] if r["status"] != "paired"]
    if common:
        out += _section("공통 항목의 비중 변화", "변화 폭이 큰 순 · 공시 비중 기준")
        out += _preview(("종목", "이전", "이후", "차이"),
                        ((_security_label(r), _pct(r["before"]["weight"]), _pct(r["after"]["weight"]),
                          _delta(r["delta"])) for r in sorted(common, key=lambda row: -abs(row["delta"]))), limit=3)
    if only:
        out += _details(f"한쪽에만 있는 항목 · {len(only):,}개", _table(
            ("종목", "이전", "이후"),
            ((_security_label(r), _pct((r["before"] or {}).get("weight")),
              _pct((r["after"] or {}).get("weight"))) for r in only)))
    out += _section("ETF 종가와 NAV", "한국 거래일 · 좌당 원화")
    out += _table(("거래일", "종가", "NAV", "괴리율", "공시 비중 합계"),
                  ((_e(r["date"]), _n(r["prices"]["verified_close"]), _n(r["prices"]["nav"]),
                    _bp(r["prices"]["premium_bps"]), _pct(r["weight"])) for r in (first, last)))
    meta = _line("발표 자료", _e(w["url"]))
    for r in (first, last):
        source = r["source"]
        meta += _line("수집 시각 · " + _e(r["date"]), _e(source["retrieved_at"]))
        meta += _line("SHA-256", _e(source["sha256"]))
    return out + _details("공시 원본과 수집 이력", meta)


NO_NOTICE = '<div class="notice">확인된 리밸런싱 공시가 없어 공시 전후 설정 바스켓 비교를 보류합니다.</div>'


def _evidence(d):
    out = _head(d, "공시 분석")
    caution = ("운용역의 목표 비중은 비교지수와 별도로 확인하세요."
               if d["strategy"] == "active" else "효력일의 지수 비중과 표본 추출 근거를 확인하세요.")
    if d["windows"]:
        out += ('<div class="notice">설정 바스켓만으로 실제 보유 내역과 지수 회전율, 체결을 알 수 없습니다. ' + caution + '</div>')
    else:
        out += NO_NOTICE
    out += _line("기초지수" if d["strategy"] == "passive" else "비교지수", _e(d["benchmark_name"]))
    for window in d["windows"]:
        out += _window(window)
    out += _details("ACE 공시와 시세 검증", _line("ACE 자료 기준 시각", _e(d["ace_as_of"]))
                    + _line("실행 ID", _e(d["run_id"])) + _line("시세 검증 ID", _e(d["market_audit"]))
                    + _line("분석 근거 SHA-256", _e(d["evidence_sha256"])))
    return out


def _stage_header(d):
    stage, result = d["stage"], d["result"]
    ctx = result["context"]
    out = _head(d, STAGES[stage])
    out += f'<p class="story"><b>{_e(d["question"])}</b></p>'
    out += f'<small>{_e(ctx["mandate"])}　·　{_e(ctx["hedge_policy"])}　·　{_e(d["horizon"])}</small>'
    if result["pending_checks"]:
        out += '<div class="notice alert"><b>추가 확인</b>　' + "　/　".join(map(_e, result["pending_checks"])) + "</div>"
    return out


def _weights(d):
    res = d["result"]
    idx, book = res.get("index"), res.get("portfolio")
    active = d["strategy"] == "active"
    summary = book["summary"] if book else {}
    out = _stage_header(d)
    gap = (idx or {}).get("forecast_distance")
    metrics = []
    if idx:
        metrics.append(("지수 편도 회전율", _pct(idx["one_way_turnover"]),
                        "변경 전 → " + _LABELS[idx["target"]], "blue"))
    if gap is not None:
        metrics.append(("예상과의 차이", _pct(gap), "비중 차이 절댓값 합의 절반", ""))
    if book:
        metrics.append(("기초 액티브 셰어", _pct(summary["active_share"]), "지수 대비 · 현금 포함", "accent"))
        if active:
            metrics.append(("제안 회전율", _pct(summary["target_turnover"]), "기초 비중 → 운용역 목표", ""))
        else:
            count = len(res["unexplained_drift"])
            metrics.append(("근거가 없는 차이", _n(count), "항목 수 · 현금 포함", "warn" if count else ""))
    if metrics:
        out += _metrics(*metrics)
    name = _name_lookup(res)
    if idx:
        versions = [k for k in _LABELS if k in idx["sources"]]
        labels = {"addition": "편입", "deletion": "편출", "reweight": "비중 변경", "unchanged": "유지"}
        title = "지수 비중 변화 · " + _LABELS[idx["target"]]
        changes = _table(("종목", *(_LABELS[k] for k in versions), "차이", "구분"),
                         ((name(row), *(_pct(row["weights"][k]) for k in versions),
                           _delta(row["change"]), labels[row["action"]]) for row in idx["rows"]))
        if d["stage"] in ("implementation", "post"):
            out += _details(title, '<p class="caption">' + _e(idx["valuation_basis"]) + "</p>" + changes)
        else:
            out += _section(title, _e(idx["valuation_basis"])) + changes
    if book:
        title = "운용역의 목표와 기초 비중" if active else "기초 비중과 표본 추출 근거"
        extra = ("목표", "목표 − 펀드") if active else ()
        comparison = _table(("종목", "기초 펀드", "변경 전 지수" if idx else "비교지수", "펀드 − 지수", *extra, "근거"),
                            ((name(row), _pct(row["fund_weight"]), _pct(row["benchmark_weight"]),
                              _delta(row["active_weight"]),
                              *((_pct(row.get("target_weight")), _delta(row["target_gap"])) if active else ()),
                              _e(row.get("rationale"))) for row in book["rows"]))
        if idx:
            out += _details(title + " · " + _stamp(book["observed_at"]), comparison)
        else:
            out += _section(title, _stamp(book["observed_at"])) + comparison
    return out


def _name_lookup(result):
    """Use the contemporaneous book for names, with an escaped identifier otherwise."""
    names = {r["security_id"]: _security_label(r) for r in result.get("portfolio", {}).get("rows", [])}
    return lambda row: names.get(row["security_id"], _e(row["security_id"]))


def _days(value):
    return "—" if value is None else f"{value:,.2f}일"


def _trade(d, *, header=True):
    out = _stage_header(d) if header else ""
    result = d["result"]
    market, ex, track = (result.get(k) for k in ("market", "execution", "tracking"))
    name = _name_lookup(result)
    if not market:
        if header or d["stage"] in ("implementation", "post"):
            out += '<div class="notice">거래 여건을 비교하려면 같은 거래 목록에 대해 두 시점의 호가와 거래대금이 필요합니다.</div>'
    else:
        s, what = market["summary"], d["scenario"]
        out += _section("거래 소요일 추정", "참여율은 소요일 계산에만 적용합니다.")
        out += _metrics(
            ("거래금액 (원)", _n(s["gross_trade_value"]), "매수·매도 금액의 절댓값 합", ""),
            ("호가 대조 비중", _pct(s["trade_coverage"]), "소요일 산출 " + _pct(s["days_trade_coverage"]), "blue"),
            ("최장 소요일", _days(what["longest"]), "가정 참여율 " + _pct(what["rate"]), "accent"),
            ("거래대금 절반", _days(what["stress"]), "측정 가능 거래 중 최대", "warn"))
        detail = _section("거래금액 고정", _stamp(market["baseline_at"]) + " → " + _stamp(market["current_at"]))
        detail += _table(("종목", "매수 + / 매도 − (원)", "가격 변화", "스프레드 변화", "거래대금 변화", "변동성 차이",
                       "종가 경매대금 변화", "이전 소요일", "현재 소요일"),
                      ((name(r), f'{r["trade_value"]:+,.0f}', _pct(r["price_return"]), _bp(r["spread_change_bps"]),
                        _pct(r["daily_value_change"]), _delta(r["volatility_change"]), _pct(r["auction_value_change"]),
                        _days(t["baseline"]), _days(t["current"])) for r, t in zip(market["rows"], what["rows"], strict=True)))
        detail += ('<p class="caption">소요일 = 거래금액 절댓값 ÷ 일 거래대금 ÷ 참여율 · 등록 참여율 '
                   + _pct(market["participation_rate"]) + '</p>')
        detail += _details("두 시점의 호가와 거래대금", _table(
            ("종목", "관측 시각", "매수호가", "매도호가", "가격", "일 거래대금", "종가 경매대금", "연율 변동성", "자료"),
            ((name(r), _e(q["observed_at"]), _n(q["bid"]), _n(q["ask"]), _n(q["price"]),
              _n(q["daily_value"]), _n(q["auction_value"]), _pct(q["volatility"]), _e(q["source_ref"]))
             for r in market["rows"] for q in (r["baseline"], r["current"]) if q)))
        out += _details("종목별 거래 여건과 소요일", detail)
    if ex:
        plan = d["stage"] == "implementation"
        status = {"unverified": "체결 원장 미확인", "partial": "일부 체결", "complete": "전량 체결", "no_orders": "주문 없음"}
        out += _section("확정한 비용 가정" if plan else "체결 대조 · " + status[ex["status"]],
                        _e(ex["benchmark"]) + "　·　기준 순자산 " + _n(ex["nav"]) + "원")
        orders = _line("예상 비용 고정 시각 / 기준가 입수 시각", _e(ex["estimate_frozen_at"]) + " / " + _e(ex["reference_available_at"]))
        t = ex["totals"]
        out += _line("전체 거래 예상 비용", _n(t["estimated_cost"]) + "원　·　" + _bp(t["estimated_cost_nav_bps"]))
        orders += _table(("종목", "방향", "수량", "기준가", "예상 비용률 (bp)", "체결 수량", "잔량", "체결분 예상 (원)", "체결 비용 (원)"),
                      ((name(r), "매수" if r["side"] == "buy" else "매도", _n(r["quantity"]),
                        _n(r["reference_price"]), _n(r["estimated_cost_bps"]), _n(r["filled_quantity"]),
                        _n(r["unfilled_quantity"]), _n(r["matched_estimated_cost"]), _n(r["realized_cost"]))
                       for r in ex["orders"]))
        if not plan:
            out += _line("체결분 예상 비용 / 체결 비용", _bp(t["matched_estimated_cost_nav_bps"]) + " / " + _bp(t["realized_cost_nav_bps"]))
            orders += _section("체결 수량 기준 비용 분해", "양수는 비용 증가 · bp는 기준 순자산 대비")
            orders += _table(("가격 차이 (원)", "수수료 (원)", "비용 잔차 (원)", "체결 − 예상"),
                             [(_n(t["slippage"]), _n(t["fees"]), _n(t["reconciliation_residual"]),
                               _bp(t["cost_variance_nav_bps"]))])
            if not ex["fills_complete"]:
                out += '<div class="notice alert">체결 자료 불완전 · 확인된 체결분만 표시하며 잔량은 확정할 수 없습니다.</div>'
            elif ex["status"] == "partial":
                outstanding = [f'{name(r)} {_n(r["unfilled_quantity"])}주' for r in ex["orders"] if r["unfilled_quantity"]]
                out += '<div class="notice alert">미체결　' + " · ".join(outstanding) + '</div>'
        out += _details("종목별 예상 비용" if plan else "종목별 체결과 비용", orders)
    if (model := d["modeled_weights"]):
        label = "운용역 목표" if model["comparator"] == "manager" else "효력 지수"
        weights = '<p class="caption">기준가와 순자산을 고정한 추정치입니다. 가격 변동, 자금 유출입과 비용은 제외했습니다. 실제 잔고는 별도로 확인하세요.</p>'
        if not model["plan_in_range"] or model["fills_in_range"] is False:
            out += '<div class="notice alert">현금 또는 종목 비중이 0~100% 범위를 벗어나 해당 추정을 보류합니다. 운용지원팀이 자금과 결제를 확인하세요.</div>'
        weights += _table(("종목", "기초", "계획 반영", "체결 반영", label, "체결 반영 − " + label),
                      ((name(r), _pct(r["opening"]), _pct(r["planned"]), _pct(r["filled"]),
                        _pct(r["comparator"]), _delta(r["filled_minus_comparator"])) for r in model["rows"]))
        out += _details("기준가 고정 시 추정 비중과 " + label + " · 현금 포함", weights)
    if track:
        active = d["strategy"] == "active"
        out += _section("NAV와 지수 성과 · 원화 가격 기준", "일별 · 연 " + _n(track["periods_per_year"]) + "회")
        out += _line("분석 기간", _stamp(track["start_at"]) + " – " + _stamp(track["end_at"]))
        out += _metrics(("NAV 수익률", _pct(track["nav_return"]), "기간 누적", ""),
                        ("지수 수익률", _pct(track["index_return"]), _e(d["benchmark_id"]), "blue"),
                        ("초과수익률" if active else "추적 차이", _bp(track["difference_bps"]), "NAV − 지수", "accent"),
                        ("연율 액티브 위험" if active else "연율 추적오차", _bp(track["annual_error_bps"]),
                         _n(track["count"]) + "개 일별 구간", ""))
        out += '<p class="caption">체결 비용만으로 NAV 성과 차이를 설명할 수 없습니다. 현금, 평가 시차와 다른 비용을 별도 대조하세요.</p>'
        if (attr := result.get("attribution")):
            out += _line("기초 비중 기여도 / 잔차", _bp(attr["summary"]["explained_bps"]) + " / " + _bp(attr["summary"]["residual_bps"]))
        else:
            out += '<p class="caption">기여도 분석 보류 · 같은 기간의 기초 비중과 종목별 수익률이 필요합니다.</p>'
    return out


def _review(d):
    result = d["result"]
    out = ""
    if result["warnings"]:
        warnings = (_issue(_WARNINGS.get(msg, msg)) for msg in result["warnings"])
        out += _details(f'계산 시 주의할 점 · {len(result["warnings"])}건', "<br>".join(warnings))
    notes = ""
    for note in d["notes"]:
        notes += f'<div class="panel"><small>{_e(note["id"])}　·　{_e(note["owner"])}　·　{_e(note["run_id"])}</small>'
        for name, key in [("확인 사항", "finding"), ("가설", "hypothesis"), ("반론", "counterargument"), ("재검토 조건", "next_check")]:
            notes += f'<p class="story"><b>{name}</b>　{_e(note[key])}</p>'
        notes += '<div class="source">' + _e(" · ".join(note["source_refs"])) + '　·　기록 ' + _e(note["recorded_at"]) + '</div></div>'
    for item in d["reviews"]:
        notes += (f'<div class="notice">{_e(item["owner"])} · {_e(item["target_id"])} · {_e(item["outcome"])} · '
                  f'{_e(item["recorded_at"])}<br>{_e(item["comment"])}</div>')
    if notes:
        out += _details(f'운용 메모 {len(d["notes"])}건 · 독립 검토 {len(d["reviews"])}건', notes)
    ctx = result["context"]
    evidence = _line("사례 ID", _e(d["case_id"])) + _line("실행 ID", _e(d["run_id"]))
    evidence += _line("담당 / 검토", _e(ctx["owner"]) + " / " + _e(ctx["reviewer"]))
    if d["stage"] != "monitor":
        evidence += _line("발표 / 효력", _e(ctx["announcement_at"]) + " / " + _e(ctx["effective_at"]))
    if "tracking" in result:
        evidence += _line("성과 근거", _e(result["tracking"]["source_ref"]))
    evidence += _table(("단계", "실행 ID", "기준 시각", "비교 파일", "지수 회전율"),
                  ((STAGES[r["stage"]], _e(r["run_id"]), _e(r["as_of"]), _LABELS.get(r["index_target"], "—"),
                    _pct(r["turnover"])) for r in d["timeline"]))
    evidence += _line("입력", _e(ctx["input_ref"])) + _line("SHA-256", _e(result["input_sha256"]))
    if "index" in result:
        evidence += _table(("종류", "원본 버전", "최초 입수"), ((_LABELS[key], _e(r["ref"]), _e(r["available_at"]))
                                                   for key, r in result["index"]["sources"].items()))
    return out + _details("분석 기준 시각까지의 실행 이력과 근거", evidence)


def render(slug, data, theme):
    if slug == "evidence":
        out = _evidence(data)
    else:
        out = (_weights(data) if slug == "weights" else _trade(data)) + _review(data)
    out += '<footer class="foot"><span>검토 대기 · 주문 전송 및 승인 기능 없음</span></footer>'
    return _page(out, theme)
