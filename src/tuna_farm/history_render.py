"""Script-free FINOS market pages. All inputs are the same projections returned to OpenBB."""
from datetime import UTC, datetime
from html import escape
from pathlib import Path

from .analysis import instant

_WEB = Path(__file__).with_name("web")
_CSS = (_WEB / "history.css").read_text(encoding="utf-8")
_WIDGET_CSS = _CSS + "\n" + (_WEB / "finos.css").read_text(encoding="utf-8")
_LABELS = {"ok": "정상", "review": "확인 필요", "unresolved": "판단 보류", "usable": "사용 가능",
           "reference": "거래량 0", "missing": "누락", "disputed": "확인 보류"}
_ISSUES = {"gap": "거래일 누락", "unpriced": "시세 없는 상장 구간", "adjustment": "수정 자료 불일치",
           "etf_cash": "ETF 분배금 충돌", "stock_cash": "주식 배당금 충돌"}
_FILTERS = {"attention": "확인 필요 + 판단 보류", "zero": "거래량 0 포함", "high": "평균 대비 높은 순",
            "low": "평균 대비 낮은 순", "all": "전체", **_LABELS}
_REASON = {
    "split history incomplete": "분할 내역 미확인",
    "cash history incomplete": "현금 지급 내역 미확인",
    "zero volume, reference price only": "거래량 0 · 참고가",
    "split in window, volume units require reconciliation": "기간 중 분할 · 수량 단위 확인",
    "insufficient calendar sessions": "거래일 부족",
    "zero prior median volume": "직전 거래량 중앙값 0",
    "zero prior mean volume": "직전 거래량 평균 0",
    "missing session observation": "거래일 시세 누락",
    "missing, inconsistent or flagged OHLC range": "시가·고가·저가·종가 확인",
    "conflicting cash components, aggregate withheld": "현금 지급액 충돌 · 합계 보류",
    "listing identity unresolved": "종목 식별 보류",
    "outside listing period": "상장 구간 밖의 거래일",
    "unknown listing": "등록되지 않은 종목",
    "ambiguous listing period": "상장 구간 중복",
    "outside ETF and equity listing scope": "주식·ETF 조회 범위 밖",
    "missing or invalid adjusted close": "수정종가 미확인",
    "identity discrepancy": "종목 식별 불일치",
    "adjustment factor missing or unreconciled": "수정계수 미확인",
}


def _e(value):
    return escape(str(value)) if value is not None else "—"


def _n(v, digits=4):
    if v is None:
        return "—"
    if isinstance(v, int):
        return f"{v:,}"
    return f"{v:,.{digits}f}".rstrip("0").rstrip(".")


def _ratio(v):
    if v is not None and 0 < v < .005:
        return "&lt;0.01×"
    return "—" if v is None else f"{v:,.2f}×"


def _tag(status):
    return f'<span class="tag {_e(status)}">{_e(_LABELS.get(status, status))}</span>'


def _reasons(row):
    def label(issue):
        if issue.startswith("only ") and issue.endswith(" prior volume observations usable"):
            return f'직전 거래량 {row["valid_prior_sessions"]}/{row["lookback"]}일 확인'
        return _e(_REASON.get(issue, issue))

    return " · ".join(label(x) for x in row.get("issues", []))


def _agent_notice(enabled):
    if not enabled:
        return ""
    from .agent_guardrails import NOTICE

    return f'<p class="caption"><b>Agent</b> · {_e(NOTICE)}</p>'


def _page(content, theme, *, standalone=False):
    # FINOS supplies the mode, but its styles cannot cross the widget's iframe.
    mode = " light" if theme == "light" else ""
    styles = _CSS if standalone else _WIDGET_CSS
    return ('<!doctype html><html lang="ko"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1"><title>Tuna Farm Research</title></head>'
            f'<body><style>{styles}</style><main class="tf{mode}">{content}</main></body></html>')


def error_page(exc, theme):
    msg = ("시세 검증 ID와 현지 거래일(YYYY-MM-DD)을 확인하세요." if isinstance(exc, ValueError)
           else "원본 시세와 검증 기록을 확인하세요. 파일이 바뀌었다면 다시 검증하세요.")
    return _page('<h1>조회 보류</h1><div class="notice alert" role="alert">' + msg +
                 '</div><p class="caption">상장 ID 또는 <code>005930.XKRX</code>처럼 거래소를 붙인 종목코드로 검색하세요.</p>', theme)


def _header(d, label, title, subtitle):
    updated = instant(d["updated_utc"]).astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
    out = (f'<header class="titleline"><div><div class="kicker">{label}</div>'
           f'<h1>{title}</h1><div class="muted">{subtitle}</div></div>'
           f'<aside><b>{_tag(d["status"])}</b> · <span class="muted">과거 자료</span>'
           f'<small>원본 갱신 {updated}</small></aside></header>')
    for message in d["warnings"]:
        note = "이전 검증 자료를 선택했습니다."
        if message.startswith("latest audit ") and " failed," in message:
            failed = message.removeprefix("latest audit ").partition(" failed,")[0]
            note = f'최근 갱신 실패 · 이전 검증 자료를 표시합니다. <small>실패한 검증 ID {_e(failed)}</small>'
        out += f'<div class="notice alert">{note}</div>'
    return out


def _metrics(*cells):
    return '<section class="metrics">' + "".join(
        f'<div class="metric"><small>{title}</small><strong class="{color}">{value}</strong><small>{hint}</small></div>'
        for title, value, hint, color in cells
    ) + '</section>'


def _section(title, note=""):
    return f'<div class="section-head"><h2>{title}</h2><small>{note}</small></div>'


def _table(labels, rows, *, prose=()):
    """Allow narrative columns to wrap without splitting amounts or dates."""
    def column(index):
        return ' class="narrative"' if index in prose else ""

    head = "".join(f'<th scope="col"{column(i)}>{label}</th>' for i, label in enumerate(labels))
    body = "".join("<tr>" + "".join(f"<td{column(i)}>{v}</td>" for i, v in enumerate(row)) + "</tr>" for row in rows)
    if not body:
        return '<div class="empty">조건에 해당하는 기록이 없습니다. 조회 기준과 검색어를 확인하세요.</div>'
    return (f'<div class="scroll" tabindex="0"><table><thead><tr>{head}</tr></thead>'
            f'<tbody>{body}</tbody></table></div>')


def _pages(d):
    return f'{d["filtered_count"]:,}건 · {d["page"]:,} / {d["pages"]:,}페이지'


def _label(r):
    name = r.get("display_name") or r.get("name") or r.get("identifier")
    raw = r.get("name")
    code = _e(r.get("identifier")) + "　·　" if name != r.get("identifier") else ""
    return (f'<b class="name" style="display:inline-block;vertical-align:middle" title="{_e(raw or name)}">{_e(name)}</b>'
            f'<small class="mono muted">{code}상장 ID {_e(r.get("listing_id"))}</small>')


def _details(label, content, *, expanded=False):
    state = " open" if expanded else ""
    return f'<details class="evidence"{state}><summary>{label}</summary>{content}</details>'


def _line(label, value):
    return f'<div class="rule"><span>{label}</span><b>{value}</b></div>'


def _quality(d):
    counts, logs = d["issue_counts"], d["source_validation"]
    cov = d["coverage"]
    priced, total = (sum(r[k] for r in cov) for k in ("priced_listings", "listings"))
    pairs = sum(r["incomplete_adjustment_pairs"] for r in cov)
    age = max(0, int((datetime.now(UTC) - instant(d["updated_utc"])).total_seconds() // 3600))
    out = _header(d, "데이터 품질", "시세 검증 결과",
                  f'한국 {_e(d["through"]["KR"])} · 미국 {_e(d["through"]["US"])} · 갱신 후 {age:,}시간')
    out += _metrics(
        ("일별 시세", _n(d["daily_price_count"]), "한국 · 미국 전체 자산 유형", ""),
        ("시세가 있는 상장 구간", f"{100*priced/total:.2f}%" if total else "—", f"{priced:,} / {total:,}개 구간", "accent"),
        ("구간 내 누락", _n(counts["gap"]), "첫 시세와 마지막 시세 사이", "warn"),
        ("현금 지급액 충돌", _n(counts["etf_cash"] + counts["stock_cash"]),
         f'ETF {counts["etf_cash"]:,}건 · 주식 {counts["stock_cash"]:,}건', "hold"),
    )
    markets = '<div class="duo"><section class="panel"><h2>시장별 수록 범위</h2>'
    for market in d["markets"]:
        country = market["country"]
        portion = market["prices"] / d["daily_price_count"] if d["daily_price_count"] else None
        color = "accent" if country == "KR" else "blue"
        markets += (f'<div class="rule"><span><b class="{color}">{country}</b>　{_e(market["first_date"])} – '
                    f'{_e(market["last_date"])}</span><b>{market["prices"]:,}건</b></div>')
        if portion is not None:
            markets += (f'<div class="bar"><i class="{color}" style="width:{portion*100:.3f}%"></i></div>'
                        f'<small>전체 시세의 {portion:.1%} · </small>')
        markets += f'<small>{market["sessions"]:,}거래일 · 마지막 거래일 {market["final_session_quotes"]:,}건</small>'
    markets += '</section><section class="panel"><h2>원본 대조</h2>'
    markets += _line("SQLite 무결성 · 외래 키 오류", f'{d["checks"]["integrity_check"]}건 · {d["checks"]["foreign_key_check"]}건')
    markets += _line("제공처 검증", f'{logs["passed"]} / {logs["current"]} 통과')
    markets += _line("시세 없는 구간 · 중복 식별자", f'{counts["unpriced"]:,}개 · {d["overlapping_identifiers"]:,}개')
    markets += _line("수정 자료 불일치 · 수정종가 누락", f'{pairs:,}건 · {d["flags"]["4"]:,}건')
    markets += '</section></div>'
    out += _details("시장별 수록 범위와 검증 내역", markets + _table(
        ("시장 · 유형", "시세 보유 / 상장", "일별 시세", "누락", "거래량 0", "거래량 미상", "OHLC 경고", "식별 경고"),
        ([f'{_e(c["country"])} · {_e(c["asset_type"])}', f'{c["priced_listings"]:,} / {c["listings"]:,}',
          *(_n(c[k]) for k in ("prices", "missing_internal_sessions", "zero_volume", "missing_volume",
                                "ohlc_warnings", "identity_warnings"))] for c in cov))
        + '<p class="caption">경고가 한 행에 겹칠 수 있습니다. 제공처의 다른 버전 기록 '
        + f'{logs["other_releases"]}건은 제외했습니다.</p>'
        + '<div class="detail">' + "<br>".join(_e(t) for t in d["audit_warnings"]) + '</div>')
    issue = d["issue"]
    out += _section(_ISSUES[issue], _pages(d))
    advice = {
        "gap": "시세 누락과 휴장일을 구분하려면 해당 날짜의 거래소 기록이 필요합니다.",
        "unpriced": "시세가 없는 구간은 수익률 비교가 어렵습니다. 원본의 상장 기간과 종목 식별자를 확인하세요.",
        "etf_cash": "분배금 공지와 지급 통화를 대조할 때까지 합계를 보류합니다.",
        "stock_cash": "배당 공지와 항목별 금액이 일치할 때만 배당 합계를 수익률 분석에 쓸 수 있습니다.",
        "adjustment": "종목과 수정계수를 확인하기 전까지 수정 가격을 비교에서 제외합니다.",
    }
    out += f'<p class="caption">{advice[issue]}</p>'
    extras = {
        "gap": ("누락 거래일", "수록 건수", "상장 구간"),
        "unpriced": ("상장 구간", "종목 식별"),
        "adjustment": ("수정 불일치", "수록 건수", "종목 식별"),
        "etf_cash": ("분배락일", "지급 통화", "항목 수", "합계"),
        "stock_cash": ("배당락일", "지급 통화", "항목 수", "합계"),
    }
    rows = []
    for r in d["rows"]:
        interval = f'{_e(r.get("range_start"))} – {_e(r.get("range_end"))}'
        if issue == "gap":
            values = (_e(r["date"]), _n(r["price_count"]), interval)
        elif issue == "unpriced":
            values = (interval, _e(r["identity"]))
        elif issue == "adjustment":
            values = (_n(r["incomplete_adjustment_pairs"]), _n(r["price_count"]), _e(r["identity"]))
        else:
            values = (_e(r["date"]), _e(r["currency"]), _n(r["components"]), '<span class="hold">보류</span>')
        rows.append((_label(r), _e(r["country"]), _e(r["asset_type"]), *values))
    return out + _table(("종목 · 상장 ID", "시장", "유형", *extras[issue]), rows)


def _trace(row, sources):
    history = row["trace"]
    if not history:
        return _label(row) + '<span class="hold">근거 보류</span>'
    strip, cells = [], []
    for index, v in enumerate(history):
        day, status = _e(v["trade_date"]), _e(v["status"])
        source = _e(sources.get(str(v["source_id"])))
        details = (f'{day} · {_LABELS[status]} · 원본 {_n(v["volume"])} · 출처 {source}'
                   f' · 플래그 {_n(v["flags"])}')
        if index >= len(history) - row["lookback"]:
            strip.append(f'<span class="{status}" title="{details}"></span>')
        cells.append(f'<div title="{details}" class="{status}">{day[5:]} · {_LABELS[status]}'
                     f'<b>{_n(v["volume"])} / S{_n(v["source_id"])}</b></div>')
    return (f'<details><summary>{_label(row)}<span class="strip">{"".join(strip)}</span></summary>'
            '<div class="detail">관측 수량 / 출처 ID · 보류 수량은 비교에서 제외</div>'
            f'<div class="trace">{"".join(cells)}</div></details>')


def _comparison_note(r):
    if r["status"] == "ok":
        return "거래량 비교 가능"
    if r.get("split_dates"):
        return "분할 전후 수량 단위 확인 필요"
    if r.get("zero_volume_days") and r["status"] == "review":
        return "거래량이 0인 날은 거래소 기록과 대조 필요"
    return "원본 시세 확인 필요"


def _market(d):
    counts, total = d["counts"], d["total"]
    market = "한국" if d["market"] == "KR" else "미국"
    out = _header(d, "ETF 시장", f"{market} ETF 거래량 비교",
                  f'{_e(d["as_of_date"])} 현지 거래일 · 단위 좌')
    out += _metrics(
        ("전체 ETF 구간", _n(total), f'정상 {counts["ok"]:,}개', ""),
        ("비교 가능", _n(d["comparable_count"]), f'확인 필요 {counts["review"]:,}개 포함', "accent"),
        ("판단 보류", _n(counts["unresolved"]), "평균 또는 중앙값 비교 보류", "hold"),
        ("기준일 거래량 0", _n(d["zero_today_count"]), f'최근 20일 중 2회 이상 {d["recurring_zero_count"]:,}개', "warn"),
    )
    out += _section(_FILTERS[d["filter"]] + (f'　·　{_e(d["search"])}' if d["search"] else ""), _pages(d))
    out += ('<div class="legend">최근 20거래일'
            + "".join(_tag(s) for s in ("usable", "reference", "missing", "disputed")) + '</div>')
    rows = []
    for r in d["rows"]:
        valid, zeros = r.get("valid_sessions", 0), r.get("zero_volume_days")
        zero_cell = ('—' if not valid else '<span class="rail"><i class="warn" '
                     f'style="width:{100*zeros/d["lookback"]:.1f}%"></i></span>{zeros}')
        reason = _reasons(r)
        cells = (_trace(r, d["sources"]), _tag(r["status"]), _n(r["current_volume"]),
                 f'{valid} / {d["lookback"]}', zero_cell, _ratio(r["vs_prior_mean"]), _ratio(r["vs_prior_median"]),
                 f'<div class="left wrap">{reason or "—"}</div>')
        rows.append(cells)
    out += '<p class="caption">종목을 펼치면 일별 거래량과 출처가 보입니다. 비율은 기준일 직전 20거래일과 비교합니다.</p>'
    out += _table(("종목 · 상장 ID", "상태", "기준일 거래량", "유효 일수", "거래량 0인 날", "평균 대비", "중앙값 대비", "확인 사항"), rows)
    return out + (f'<p class="caption">기준일을 포함한 20거래일 중 거래량이 0인 날이 있었던 구간은 {d["zero_count"]:,}개입니다. '
                  '전체 ETF 대상이며 거래량만으로 자금 유출입이나 체결 비용을 알 수 없습니다.</p>')


def _chart(observations):
    """A common session axis with separate raw-close and unadjusted volume scales."""
    def close(row):
        return row["close"] if row["volume_usable"] else None

    prices = [v for r in observations if (v := close(r)) is not None]
    if not prices:
        return '<div class="empty">기간 중 확인된 종가가 없습니다.</div>'
    maximum = max((r["volume"] for r in observations if r["volume_usable"]), default=0)
    lo, hi = min(prices), max(prices)
    padding = (hi - lo) * .08 or abs(hi) * .01 or .01
    lo, hi = lo - padding, hi + padding
    dx = 884 / len(observations)
    # Keep the axis text at normal reading size when FINOS narrows the widget.
    axis = "".join(f'<span style="top:{y}px">{_n(value, 3)}</span>'
                   for y, value in ((17, hi), (73, (hi + lo) / 2), (129, lo), (161, maximum), (222, 0)))
    svg = [(f'<div class="quotes"><small class="axis">{axis}</small>'
            '<svg class="chart" viewBox="91 0 884 230" preserveAspectRatio="none" role="img" '
            'aria-label="현지 거래일별 수정 전 종가와 거래량">')]
    for i in range(3):
        y = 17 + i * 56
        svg.append(f'<line class="grid" x1="91" y1="{y}" x2="975" y2="{y}"/>')
    svg.append('<line class="grid" x1="91" y1="222" x2="975" y2="222"/>')
    prev = None
    for i, r in enumerate(observations):
        x, price = 91 + dx * (i + .5), close(r)
        v, day = r["volume"] if r["volume_usable"] else None, _e(r["trade_date"])
        svg.append(f'<g><title>{day} · 종가 {_n(price)} · 거래량 {_n(v)} · {_LABELS[r["status"]]}</title>')
        if price is not None:
            y = 17 + 112 * (hi - price) / (hi - lo)
            if prev:
                svg.append(f'<line class="price" x1="{prev[0]:.2f}" y1="{prev[1]:.2f}" x2="{x:.2f}" y2="{y:.2f}"/>')
            style = "mark" if v == 0 else "point"
            svg.append(f'<path class="{style}" d="M{x:.2f} {y:.2f}h0"/>')
            prev = (x, y)
        else:
            prev = None
        if v:
            bar = max(.8, 61 * v / maximum)
            svg.append(f'<rect class="volume" x="{x-dx*.29:.2f}" y="{222-bar:.2f}" '
                       f'width="{dx*.58:.2f}" height="{bar:.2f}" rx="1.5"/>')
        else:
            style = "mark" if v == 0 else "gap"
            svg.append(f'<rect class="{style}" x="{x-5:.2f}" y="218" width="10" height="4"/>')
        svg.append('</g>')
    marks = sorted({0, (len(observations)-1)//2, len(observations)-1})
    dates = "".join(f'<span>{_e(observations[i]["trade_date"][5:])}</span>' for i in marks)
    return "".join(svg) + f'</svg><small class="dates">{dates}</small></div>'


def _events(r):
    rows = []
    for split in r["splits"]:
        rows.append((_e(split["ex_date"]), "분할", "신규 / 기존",
                     f'{_n(split["numerator"])} / {_n(split["denominator"])}', _ratio(split["split_ratio"])))
    for event in r["cash_events"]:
        total = '<span class="hold">금액 충돌 · 보류</span>' if event["conflicting_amounts"] else _n(event["cash_per_share"], 8)
        rows.append((_e(event["ex_date"]), "현금 지급", _e(event["currency"]), total, "—"))
    if rows:
        return _table(("권리락일", "유형", "단위", "주당·좌당 금액 / 분할 비율", "배수"), sorted(rows, reverse=True))
    return '<p class="caption">이 기간에 수록된 분할·현금 지급 기록이 없습니다. 자료가 불완전하면 발생 여부를 알 수 없습니다.</p>'


def _security(d):
    r = d["item"]
    date = _e(d["as_of_date"])
    identifier = r.get("identifier") or d["listing"]
    title = r.get("display_name") or r.get("name") or identifier
    lid = _e(r.get("listing_id"))
    details = [f"상장 ID {lid}", date]
    if title != identifier:
        details.insert(0, _e(identifier))
    out = _header(d, "종목 상세", _e(title), " · ".join(details))
    if not r["observations"]:
        candidates = ", ".join(_e(v) for v in r.get("candidate_ids", []))
        out += f'<div class="notice alert">{_reasons(r)}</div>'
        if candidates:
            out += f'<p class="caption">관련 상장 ID　{candidates}</p>'
        return out + '<p class="caption">거래소 식별자, 상장 구간과 거래일을 확인하세요. 종목이 확인될 때까지 비교를 보류합니다.</p>'
    obs = r["observations"]
    last = obs[-1]
    unit = "좌" if r["asset_type"] == "ETF" else "주"
    coverage = (f'최근 {r["lookback"]}일 모두 확인' if r["valid_sessions"] == r["lookback"] else
                f'최근 {r["lookback"]}일 중 {r["valid_sessions"]}일 확인')
    if r["zero_volume_days"]:
        coverage += f' · 거래량 0인 날 {_n(r["zero_volume_days"])}일'
    out += _metrics(
        (f'수정 전 종가 · {_e(r["currency"])}', _n(last["close"] if last["volume_usable"] else None),
         _tag(last["status"]), "blue"),
        (f'기준일 거래량 · {unit}', _n(r["current_volume"]), coverage, ""),
        ("직전 20일 평균 대비", _ratio(r["vs_prior_mean"]), f'평균 {_n(r["prior_mean"])}{unit}', "accent"),
        ("직전 20일 중앙값 대비", _ratio(r["vs_prior_median"]), f'중앙값 {_n(r["prior_median"])}{unit}', "accent"),
    )
    reasons = _reasons(r)
    if reasons:
        out += f'<div class="notice alert">{reasons}　·　{_comparison_note(r)}</div>'
    last_trade = r["last_positive_date"]
    hint = f'최근 20일 중 거래량이 0보다 큰 마지막 날 {_e(last_trade)}' if last_trade and last_trade != d["as_of_date"] else ""
    out += _section(f'{_e(obs[0]["trade_date"])} – {date} · {len(obs)}거래일', hint)
    out += '<div class="panel"><div class="legend"><b class="blue">수정 전 종가</b><b class="accent">거래량</b>'
    if any(v["volume_usable"] and v["volume"] == 0 for v in obs):
        out += '<span class="warn">참고가 · 거래량 0</span>'
    if any(not v["volume_usable"] for v in obs):
        out += '<span class="hold">누락 · 보류</span>'
    out += '</div>' + _chart(obs) + '</div>'
    split_status = "분할 자료 확인" if r["split_covered"] else '<span class="warn">분할 내역 미확인</span>'
    out += _section("기업행동", split_status) + _events(r)
    rows = []
    for v in reversed(obs):
        source = d["sources"].get(str(v["source_id"]))
        source_ref = v.get("source_ref")
        flags = ", ".join(_e(reason) for bit, reason in d["flags"].items() if (v["flags"] or 0) & int(bit))
        rows.append((f'<span title="{_e(source_ref)}">{_e(v["trade_date"])}</span>', _tag(v["status"]),
                     *(_n(v[k]) for k in ("open", "high", "low", "close", "volume")),
                     _n(v["adjusted_close"]) if v["adjusted_close_usable"] else "—",
                     f'<span title="{flags}">{_n(v["flags"])}</span>',
                     f'<details><summary>{_e(source)}</summary><div class="detail">{_e(source_ref)}<br>'
                     f'원본 수정종가 {_n(v["adjusted_close"], 8)} · 계수 {_n(v["adjustment_factor"], 8)}'
                     f'<br>{flags}<br>{_reasons(v)}</div></details>' if source else "—"))
    periods = (f'<p class="caption">직전 거래량 확인 {r["valid_prior_sessions"]} / {r["lookback"]}일 · '
               f'비교 기간 {_e(r["prior_start"])} – {_e(r["prior_end"])} · '
               f'상장 구간 {_e(r["range_start"])} – {_e(r["range_end"])} · 식별 {_e(r["identity"])}</p>')
    if r.get("name") and title != r["name"]:
        periods += f'<p class="caption">원명 {_e(r["name"])}</p>'
    prices = _table(("거래일", "상태", "시가", "고가", "저가", "종가", "거래량", "사용 가능 수정종가", "플래그", "출처"), rows)
    return out + _details("일별 시세와 근거", periods + prices +
                          '<p class="caption">출처를 펼치면 원본 키와 수정 내역이 보입니다. 수정 자료에 현금 지급액을 다시 더하지 않습니다.</p>')


def render(data, theme="dark"):
    content = {"quality": _quality, "market": _market, "security": _security}[data["slug"]](data)
    content += _details("자료 버전과 검증 시각",
                        _line("검증 ID", f'<code class="ref-id">{_e(data["audit_id"])}</code>')
                        + _line("자료 ID", _e(data["snapshot_id"])) + _line("최초 수집", _e(data["first_seen_at"]))
                        + _line("검증 완료", _e(data["checked_at"]))
                        + f'<p class="caption">SHA-256　<code>{_e(data["sha256"])}</code></p>')
    content += ('<footer class="foot"><span>수정된 과거 자료 · 당시 공개 여부 미확인</span>'
                f'<span>자료 검증　{_tag(data["audit_status"])}</span></footer>')
    return _page(content, theme)
