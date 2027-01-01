"""Script-free fund views. Keep account snapshots, issuer baskets and NAVs distinct."""
from datetime import timedelta, timezone

from .analysis import instant
from .display_names import display_name
from .history_render import (
    _details,
    _e,
    _line,
    _metrics,
    _n,
    _page,
    _section,
    _table,
    _tag,
)

_HOLD = '<span class="hold">미확인</span>'
_KST = timezone(timedelta(hours=9))
_MARKET_CHECKS = (("missing_nav", "NAV 누락"), ("mismatches", "종가 불일치"),
                  ("unconfirmed_closes", "종가 미확인"), ("off_calendar", "거래일 확인 필요"))
_NAV_STYLE = """<style>
.tf .nav-series{display:grid;grid-template-columns:auto minmax(0,1fr);gap:6px 10px;align-items:stretch}
.tf .nav-series .chart{min-width:0;height:clamp(136px,16vw,250px);overflow:visible}
.tf .nav-series .chart>*{vector-effect:non-scaling-stroke}
.tf .nav-series .values{display:flex;flex-direction:column;justify-content:space-between;align-items:flex-end}
.tf .nav-series .dates{grid-column:2;position:relative;height:1.6em}
.tf .nav-series .dates span{position:absolute;white-space:nowrap;transform:translateX(-50%)}
.tf .nav-series .dates span:first-child{transform:none}
.tf .nav-series .dates span:last-child:not(:only-child){transform:translateX(-100%)}
@media(max-width:675px){.tf .nav-series .dates span:not(:first-child,:last-child){display:none}}
</style>"""
_ISSUES = {
    "Official cash balance missing, including any confirmed zero.": "공식 현금 잔고가 없습니다. 잔고가 0원인 경우에도 확인이 필요합니다.",
    "Unreconciled fund value. Do not assign the residual to cash.": "장부 합계와 순자산이 달라 남은 금액을 현금으로 볼 수 없습니다.",
    "Official holdings and net assets missing.": "공식 보유 내역과 순자산이 없습니다.",
    "Incomplete benchmark coverage or missing explicit benchmark cash.": "지수 구성 내역이나 현금 비중이 누락됐습니다.",
    "Effective benchmark weights missing.": "기준일에 유효한 지수 비중이 없습니다.",
    "Unmatched securities require explicit verified zeros on both sides.": "한쪽에만 있는 종목은 다른 쪽 비중이 0%인지 확인해야 합니다.",
    "Some passive differences have no documented sampling explanation.": "일부 비중 차이는 표본 추출 근거가 없습니다.",
    "Price returns exclude reinvestment of documented distributions.": "가격 수익률에는 분배금 재투자가 반영되지 않습니다.",
    "Annualized risk requires at least two aligned intervals.": "연율 위험을 계산하려면 같은 기간의 수익률이 두 구간 이상 필요합니다.",
    "Aligned NAV and benchmark returns missing.": "같은 기간의 NAV와 지수 수익률이 없습니다.",
    "Attribution needs aligned starting weights and compatible security returns.": "기여도 분석에는 같은 기간의 기초 비중과 종목별 수익률이 필요합니다.",
    "Incomplete KRX sessions in the comparison period": "비교 기간의 한국 거래일 자료가 불완전합니다.",
    "Reported and modeled returns differ. Residual causes require independent evidence.": "실제 수익률과 추정치가 다릅니다. 잔차의 원인을 따로 확인하세요.",
}


def _stamp(value):
    return instant(value).astimezone(_KST).strftime("%Y-%m-%d %H:%M:%S KST")


def _issue(text):
    suffix = ": active position or proposed change lacks a rationale"
    if text.endswith(suffix):
        return _e(text.removesuffix(suffix)) + " · 비중 차이나 변경안의 근거가 없습니다."
    return _e(_ISSUES.get(text, text))


def _preview(labels, rows, *, limit=5):
    """Keep the ordering and every row accessible without a long first screen."""
    rows = list(rows)
    out = _table(labels, rows[:limit])
    if len(rows) > limit:
        out += _details(f"나머지 {len(rows) - limit:,}개 항목", _table(labels, rows[limit:]))
    return out


def _pct(value):
    return _HOLD if value is None else f"{100 * value:,.2f}%"


def _bp(value):
    return "—" if value is None else f"{value:+,.2f} bp"


def _amount(value):
    return _HOLD if value is None else _n(value)


def _strategy(f):
    return ('<strong class="blue">패시브</strong>' if f["strategy"] == "passive"
            else '<strong class="accent">액티브</strong>')


def _name(f):
    return f'<b>{_e(f["fund_name"])}</b><small>{_e(f["fund_id"])}　·　{_strategy(f)}</small>'


def _security_label(row):
    sid, raw = row.get("security_id"), row.get("name")
    name = display_name(raw, sid)
    detail = [v for v in (sid, raw) if v and v != name]
    return _e(name) + (" <small>" + "　·　".join(map(_e, detail)) + "</small>" if detail else "")


def _head(d, title, subtitle):
    text = "공개 자료" if d["scope"] == "public" else "운용 자료 대조"
    out = (f'<header class="titleline"><div><div class="kicker">ACE　·　KRX</div>'
           f'<h1>{title}</h1><small>{subtitle}</small></div><aside>'
           f'<b class="warn">검토 대기</b>　{text}'
           f'<small>조회 기준　{_stamp(d["as_of"])}</small></aside></header>')
    if d["stale"] or d["history_stale"]:
        out += '<div class="notice alert">최근 펀드 또는 시세 갱신 실패 · 이전 검증 자료를 표시합니다.</div>'
    if d["pinned"]:
        out += '<div class="notice">저장된 이전 실행을 조회하고 있습니다.</div>'
    return out


def _summary(d, selected=None):
    funds = sorted(d["funds"], key=lambda f: f["fund_id"] != selected)
    dates = sorted({f["snapshot_date"] for f in funds})
    date = _e(dates[0]) if len(dates) == 1 else f"{_e(dates[0])} – {_e(dates[-1])}"
    out = _head(d, "ACE ETF 상품 분석", f"공시 기준일 {date}　·　한국 거래일 (KST)　·　KRW")
    if selected and funds[0]["fund_id"] != selected:
        out += '<div class="notice alert">이 공시에는 선택한 ETF가 없습니다. 공시 실행 ID를 확인하세요.</div>'
    verified = sum(f["market_check"]["matched"] for f in funds)
    n = sum(f["nav_count"] for f in funds)
    gaps = sum(len(f["market_check"]["missing_nav"]) for f in funds)
    count = sum(f["strategy"] == "active" for f in funds)
    pending = sum(f["status"] == "unresolved" for f in funds)
    out += _metrics(
        ("분석 대상 ETF", _n(len(funds)), f"패시브 {len(funds)-count}개 · 액티브 {count}개", ""),
        ("NAV 관측", _n(n), f"거래일 중 {gaps}건 누락", "blue"),
        ("종가 일치", f"{verified:,} / {n:,}", "운용사 공시와 시세 대조", "accent" if verified == n else "warn"),
        ("지수 비교 보류", _n(pending), "보유 비중 또는 성과 미확인" if pending else "보유 비중과 성과 대조 완료",
         "warn" if pending else ""),
    )
    out += _section("ETF별 종가와 NAV", "괴리율(bp) = (종가 ÷ NAV − 1) × 10,000")
    rows = []
    for f in funds:
        name = _name(f)
        if f["fund_id"] == selected:
            name = '<span class="tag blue">선택</span>　' + name
        check = f["market_check"]
        errors = [f"{label} {len(check[key])}건" for key, label in _MARKET_CHECKS if check[key]]
        if errors:
            name += '<small><span class="warn">' + " · ".join(errors) + '</span></small>'
        if len(dates) > 1:
            name += f'<small>{_e(f["snapshot_date"])}</small>'
        rows.append((name, _n(f["latest"]["nav"]), _n(f["latest"]["verified_close"]),
                     _bp(f["latest"]["premium_bps"]), _n(f["nav_count"]), _tag(f["status"])))
    out += _table(("ETF", "NAV (원)", "종가 (원)", "괴리율", "NAV 관측", "지수 비교"), rows)
    if any(f["snapshot_date"] != f["market_check"]["through"] for f in funds):
        through = _e(funds[0]["market_check"]["through"])
        out += f'<p class="caption">한국 시세 DB 최종일 {through} · 각 펀드의 공시 기준일에 맞춰 종가를 대조했습니다.</p>'
    coverage = _table(("ETF", "보유 내역 (행)", "회계 현금 (원)", "지수 비중 (행)", "성과 대조", "기여도", "설정 바스켓"),
                  ((_name(f), _amount(f["holdings_count"]), _amount(f["cash"]), _amount(f["benchmark_count"]),
                    "대조" if f["tracking"] else "보류", "대조" if f["attribution"] else "보류",
                    f'{f["basket_count"]}행') for f in funds))
    out += _details("지수 비교에 필요한 자료", '<p class="caption">설정 바스켓은 실제 보유 내역과 다를 수 있습니다.</p>' + coverage)
    statements = _table(("ETF", "결산일", "증권 (원)", "현금 및 예치금 (원)", "순자산 (원)", "투자설명서"),
                  ((_name(f), _e(s["date"]), _n(s["securities"]), _n(s["cash_and_deposits"]),
                    _n(s["net_assets"]), f'{_e(s["document_date"])} · p.{s["page"]}')
                   for f in funds if (s := f["statement"])))
    if any(f["statement"] for f in funds):
        out += _details("펀드별 결산 재무제표", '<p class="caption">결산일의 현금 및 예치금에는 증거금이 포함될 수 있습니다.</p>' + statements)
    return out


def _source(d, *, include_review=True):
    check = d["market_check"]
    out = _line("시장 자료 ID", _e(check["market_snapshot_id"])) + _line("시세 검증 ID", _e(check["audit_id"]))
    out += _line("펀드 ISIN", _e(d["isin"])) + _line("운용사 코드", _e(d["issuer_fund_id"]))
    if d.get("document_date"):
        out += _line("환헤지 계획 없음 · 투자설명서", f'{_e(d["document_date"])} · p.{d["hedge_page"]}')
    out += _table(("자료", "수집 시각", "SHA-256 앞 16자"),
                  ((_e(s["role"]), _e(s["retrieved_at"]), _e(s["sha256"][:16])) for s in d["sources"]))
    if include_review and d["review"]["sources"]:
        out += _table(("항목", "참조", "버전", "효력", "입수"),
                      ((_e(s["role"]), _e(s["source_ref"]), _e(s["version"]), _e(s["effective_at"]),
                        _e(s["available_at"])) for s in d["review"]["sources"]))
    return _details("원본 자료와 수집 시각", out)


def _accounts(d):
    s = d["statement"]
    if not s:
        return '<div class="notice">이 실행에 대조 가능한 결산 재무제표가 없습니다.</div>'
    return (_section("결산 재무제표 · " + _e(s["date"]), f'투자설명서 {_e(s["document_date"])} · p.{s["page"]}　·　원')
            + '<div class="duo"><div class="panel">'
            + _line("증권", _n(s["securities"])) + _line("파생상품 장부금액", _n(s["derivatives"]))
            + _line("현금 및 예치금", _n(s["cash_and_deposits"])) + _line("기타 자산", _n(s["other_assets"]))
            + '</div><div class="panel">' + _line("자산총계", _n(s["total_assets"]))
            + _line("차감 부채", _n(s["liabilities"])) + _line("순자산", _n(s["net_assets"]))
            + _line("자산 − 부채 − 순자산", '<span class="accent">0원 · 일치</span>') + '</div></div>'
            + '<p class="caption">과거 결산 금액입니다. 현금 및 예치금에 증거금이 포함될 수 있습니다. '
              '파생상품 장부금액은 경제적 노출을 나타내지 않습니다.</p>')


def _exposures(pos):
    out = ""
    for group, key, title in (("sectors", "sector", "업종별 비중 · 현금 포함"),
                              ("issuers", "issuer_id", "발행사별 비중 · 현금 제외")):
        rows = sorted(pos[group], key=lambda x: -abs(x["active_weight"]))
        out += _details(title, _table(("구분", "펀드", "지수", "차이 (%p)"),
                         ((_e(r[key]), _pct(r["fund_weight"]), _pct(r["benchmark_weight"]),
                           f'{100*r["active_weight"]:+.3f}') for r in rows)))
    return out


def _fund_head(d):
    return _head(d, _e(d["fund_name"]), f'{_strategy(d)}　·　{_e(d["fund_id"])}　·　{_e(d["snapshot_date"])}　·　KRW')


def _holdings(d, *, show_target_gap=False):
    rev = d["review"]
    passive = d["strategy"] == "passive"
    pos = rev["positions"]
    out = ""
    if rev["holdings"] or rev["benchmark"] or rev["cash"] is not None:
        held = sum(r["fund_weight"] > 0 for r in rev["holdings"]) if rev["holdings"] else None
        out += _metrics(
            ("보유 종목 수", _amount(held), "확인된 내역 · 현금 제외", ""),
            ("기준일 현금 (원)", _amount(rev["cash"]), "회계 잔고 기준", ""),
            ("지수 구성 항목 수", _amount(len(rev["benchmark"]) or None), "현금 포함", "blue"),
            ("액티브 셰어", _pct(pos["summary"]["active_share"] if pos else None), "현금 포함", "accent"),
        )
    out += _line("기초지수" if passive else "비교지수", _e(d["benchmark_name"]) + f'<br><small>{_e(d["benchmark_id"])}</small>')
    if rev["net_assets"] is not None:
        out += _line("같은 기준일의 순자산 / 상장 좌수", _n(rev["net_assets"]) + "원 / " + _n(rev["shares_outstanding"]) + "좌")
    if not pos:
        out += ('<div class="notice"><b>보유 비중 대조 보류</b>　같은 기준일의 보유 종목과 현금, 원화 기준 지수 비중을 확인해야 합니다.</div>')
    if pos:
        summary = pos["summary"]
        out += _line("미설명 차이 종목 수 · 현금 포함" if passive else "명시된 목표 대비 제안 회전율",
                     _n(len(rev["unexplained_drift_ids"])) if passive else _pct(summary["target_turnover"]))
        out += _line("최대 발행사 비중", f'{_e(summary["top_issuer_id"])} · {_pct(summary["top_issuer_weight"])}')
        rows = sorted(pos["rows"], key=lambda x: -abs(x["active_weight"]))
        show_target_gap = show_target_gap and not passive and any(r.get("target_gap") is not None for r in rows)
        extra = ("표본 추출 사유",) if passive else ("목표", "운용역 근거")
        if show_target_gap:
            extra = ("목표", "목표 − 현재 (%p)", "운용역 근거")

        def target_columns(row):
            if passive:
                return ()
            target = _pct(row.get("target_weight"))
            if not show_target_gap:
                return (target,)
            gap = row.get("target_gap")
            return target, _HOLD if gap is None else f"{100 * gap:+.3f}"

        out += _preview(("종목", "펀드", "지수", "차이 (%p)", *extra),
                        ((_security_label(r), _pct(r["fund_weight"]), _pct(r["benchmark_weight"]),
                          f'{100*r["active_weight"]:+.3f}', *target_columns(r),
                          _e(r.get("rationale"))) for r in rows))
        out += _exposures(pos)
    if not pos and (rev["holdings"] or rev["benchmark"]):
        out += _line("미확인 비중 · 펀드 / 지수", _pct(rev["missing_fund_weight"]) + " / " + _pct(rev["missing_benchmark_weight"]))
        weights = {r["security_id"]: r["benchmark_weight"] for r in rev["benchmark"]}
        fund = {r["security_id"]: r["fund_weight"] for r in rev["holdings"]}
        if rev["cash"] is not None and rev["net_assets"] is not None:
            fund["CASH"] = rev["cash"] / rev["net_assets"]
        holdings = {r["security_id"]: r for r in rev["holdings"]}
        out += _details("확인된 종목별 비중", _table(("종목", "펀드", "지수"),
                        ((_security_label(holdings.get(key, {"security_id": key})),
                          _pct(fund.get(key)), _pct(weights.get(key))) for key in sorted(fund.keys() | weights.keys()))))
    return out


def _basket(d):
    basket = sorted(d["basket"], key=lambda r: -r["weight"])
    out = _section("ACE 설정 바스켓", f'{len(basket):,}개 항목　·　공시 합계 {_pct(d["basket_weight_total"])}　·　1 CU = {d["creation_unit"]:,}좌')
    out += ('<p class="caption">설정 바스켓은 실제 보유 내역과 다를 수 있습니다. 공시 비중 합계나 원화현금 항목만으로 실제 현금 비중을 알 수 없습니다.</p>')
    out += _preview(("종목", "공시 비중", "CU당 수량", "평가금액 (원)"),
                    ((_security_label(r), _pct(r["weight"]), _n(r["quantity"]), _n(r["value"])) for r in basket))
    return out


def _positions(d, *, header=True):
    out = (_fund_head(d) if header else "") + _holdings(d) + _basket(d)
    if d["statement"]:
        out += _details("결산 재무제표", _accounts(d))
    return out


def _series(rows):
    """Do not draw a line across a missing NAV date."""
    values = [r["nav"] for r in rows if r.get("nav") is not None]
    if not values:
        return '<div class="empty">해당 기간에 관측된 NAV가 없습니다.</div>'
    low, high = min(values), max(values)
    pad = (high - low) * .06 or high * .01
    low, high = low - pad, high + pad
    # Keep text outside the scalable drawing so axis labels stay legible in a narrow widget.
    width = 1000 / max(1, len(rows) - 1)
    points, dates = [], []
    axis = "".join(f"<span>{v:,.2f}</span>" for v in (high, (high + low) / 2, low))
    svg = [_NAV_STYLE, f'<div class="nav-series"><small class="values">{axis}</small>',
           '<svg class="chart" viewBox="0 0 1000 156" preserveAspectRatio="none" role="img" aria-label="좌당 기준가격 이력">']
    for n in range(3):
        y = 10 + n * 68
        svg.append(f'<line class="grid" x1="0" y1="{y}" x2="1000" y2="{y}"/>')
    marks = {0, len(rows) - 1, (len(rows) - 1) // 2}
    for i, row in enumerate(rows):
        x = i * width
        if row.get("nav") is None:
            svg.append(f'<line class="ref" x1="{x:.2f}" y1="10" x2="{x:.2f}" y2="146"/>')
            points.append(" ")
        else:
            y = 10 + 136 * (high - row["nav"]) / (high - low)
            cmd = "L" if points and points[-1] != " " else "M"
            points.append(f"{cmd}{x:.2f} {y:.2f}")
            if i == len(rows)-1 or len(rows) <= 20 or rows[i + 1].get("nav") is None:
                svg.append(f'<path class="price" d="M{x:.2f} {y:.2f}h0" stroke-linecap="round" style="stroke-width:6">'
                           f'<title>{_e(row["date"])} · {_n(row["nav"])}</title></path>')
        if i in marks:
            dates.append(f'<span style="left:{x / 10:.2f}%">{_e(row["date"])}</span>')
    svg.append(f'<path class="price" d="{"".join(points)}"/></svg><small class="dates">{"".join(dates)}</small></div>')
    return "".join(svg)


def nav_window(params):
    mode, page = params.get("window") or "60", params.get("page") or "1"
    if mode not in ("20", "60", "252", "all") or not page.isdecimal() or not 1 <= int(page) <= 100000:
        raise ValueError("invalid date window or page")
    return mode, int(page)


def _market_issues(check):
    items = []
    for key, label in _MARKET_CHECKS:
        dates = check[key]
        if dates:
            sample = ", ".join(dates[:3]) + (" 등" if len(dates) > 3 else "")
            items.append(f"{label} {len(dates):,}건 ({_e(sample)})")
    if not items:
        return ""
    return '<div class="notice alert">전체 기간　' + " · ".join(items) + "</div>"


def _reported_pct(value):
    return _HOLD if value is None else _n(value) + "%"


def _nav(d, params, *, header=True):
    mode, page = nav_window(params)
    latest, check = d["latest"], d["market_check"]
    tracking, attr = d["review"]["tracking"], d["review"]["attribution"]
    passive = d["strategy"] == "passive"
    out = _fund_head(d) if header else ""
    out += _metrics(
        ("좌당 NAV (원)", _n(latest["nav"]), f'{len(d["nav"]):,}건 · 운용사 기준가격', "blue"),
        ("시장 종가 (원)", _n(latest["verified_close"]), f'시세 DB 대조 일치 {check["matched"]:,}건', ""),
        ("종가 괴리율", _bp(latest["premium_bps"]), "(종가 ÷ NAV − 1) × 10,000", ""),
        ("추적 차이" if passive else "초과수익률",
         _bp(tracking["difference_bps"]) if tracking else "보류", "동일 기간 · 동일 통화 기준", "warn" if not tracking else "accent"),
    )
    series = sorted([*d["nav"], *({"date": day} for day in check["missing_nav"])], key=lambda row: row["date"])
    view = series if mode == "all" else series[-int(mode):]
    out += _section("좌당 기준가격 · 원", f'{_e(view[0]["date"])} – {_e(view[-1]["date"])}　·　{len(view):,}개 기준일')
    out += '<div class="panel">' + _series(view) + '</div>'
    out += _market_issues(check)
    if tracking:
        out += _section("NAV와 지수 수익률", f'원화 가격 기준 · 일별 · 연 {tracking["periods_per_year"]}회')
        out += _line("비교 기간", _stamp(tracking["start_at"]) + " – " + _stamp(tracking["end_at"]))
        out += _line("NAV / 지수", _pct(tracking["nav_return"]) + " / " + _pct(tracking["index_return"]))
        out += _line("연율 추적오차" if passive else "연율 액티브 위험", _bp(tracking["annual_error_bps"]))
    else:
        out += '<div class="notice"><b>성과 대조 보류</b>　같은 시각에 평가한 원화 지수와 NAV의 수익률 산출 기준을 확인해야 합니다.</div>'
    if attr:
        out += _line("기초 비중 기여도 / 잔차", _bp(attr["summary"]["explained_bps"]) + " / " + _bp(attr["summary"]["residual_bps"]))
        rows = sorted(attr["rows"], key=lambda x: -abs(x["active_contribution_bps"]))
        out += _details("종목별 기여도 · 기초 비중 기준", _table(
            ("종목", "펀드 기초", "지수 기초", "종목 수익률", "상대 기여도"),
            ((_security_label(r), _pct(r["fund_weight"]), _pct(r["benchmark_weight"]), _pct(r["total_return"]),
              _bp(r["active_contribution_bps"])) for r in rows)))
    out += _section("운용사 공시 누적 수익률", f'공시 차트 기준　{_e(d["chart_start"])} – {_e(d["snapshot_date"])}')
    out += _line("NAV", _reported_pct(latest.get("issuer_nav_pct")))
    out += _line(_e(d["benchmark_name"]), _reported_pct(latest.get("issuer_index_pct")))
    out += '<p class="caption">조회 기간을 바꿔도 공시 누적 수익률은 같습니다. 반올림한 공시 값으로 추적오차를 계산하지 않습니다.</p>'
    if d["distributions"]:
        out += _details(f'분배금 지급 기준일 · {len(d["distributions"])}건', _table(
            ("기준일 · 배당락일 별도 확인", "좌당 금액 (원)"), ((_e(r["date"]), _n(r["amount"])) for r in d["distributions"])))
    pages = (len(view) + 24) // 25
    page = min(page, pages)
    title = f"기준일별 내역 · {page} / {pages} 페이지 · 최신순"
    daily = _table(("기준일", "NAV (원)", "공시 시장가격 (원)", "종가 (원)", "괴리율", "공시 NAV 누적 (%)", "공시 지수 누적 (%)"),
                  ((_e(r["date"]), _n(r.get("nav")), _n(r.get("market_price")), _n(r.get("verified_close")),
                    _bp(r.get("premium_bps")), _n(r.get("issuer_nav_pct")), _n(r.get("issuer_index_pct")))
                   for r in view[::-1][(page - 1)*25:page*25]))
    out += _details(title, daily, expanded=page > 1)
    return out


def render(slug, data, params):
    if slug == "summary":
        out = _summary(data, params.get("fund_id"))
    elif slug == "basket":
        out = _fund_head(data) + _basket(data) + _source(data, include_review=False)
    else:
        if slug == "positions":
            out = _positions(data)
        elif slug == "holdings":
            out = _fund_head(data) + _holdings(data, show_target_gap=True)
        elif slug == "nav":
            out = _nav(data, params)
        else:
            raise ValueError("Unknown fund view")
        issues = data["review"]["issues"]
        if issues:
            out += _details("분석의 한계와 필요한 자료", "<br>".join(map(_issue, issues)))
        out += _source(data)
    out += _details("분석 기준과 실행 ID", _line("조회 기준", _e(data["as_of"]))
                    + _line("실행 ID", f'<code>{_e(data["run_id"])}</code>')
                    + _line("SHA-256", f'<code>{_e(data["sha256"])}</code>'))
    return _page(out, params.get("theme"))
