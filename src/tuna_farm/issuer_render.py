"""Script-free issuer and basket research using the existing FINOS comparison widget."""

from .history_render import _agent_notice, _details, _e, _page, _section, _table
from .issuer_research import fmt

_STYLE = """<style>
.issuers .section-head{margin:14px 0 6px}
.tf .issuers td,.tf .issuers th{padding:7px 5px}
.issuers td:first-child{white-space:normal;min-width:74px}
.issuers .stats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;margin:8px 0}
.issuers .stat{background:var(--hint);padding:8px;border-radius:5px}
.issuers .stat b{font-size:clamp(15px,3.3vw,21px);display:block;letter-spacing:-.25px}
.issuers a{color:var(--blue)}
.issuers .focus{border-left:3px solid var(--accent);margin:10px 0 6px;background:var(--panel);padding:10px}
.issuers .focus h2{font-size:18px}
.issuers .observation{display:inline-block}
.issuers .scope{margin-top:10px}
.issuers .p8bar{display:block;height:3px;background:var(--track);margin:5px 0 0}
.issuers .p8bar i{display:block;height:100%;background:currentColor}
@media(max-width:420px){.tf .issuers td,.tf .issuers th{padding:6px 3px}
.issuers .stat{padding:5px}.issuers .focus{padding:8px}}
@media(max-width:355px){.issuers .stats{grid-template-columns:1fr}
.issuers .stat{display:flex;align-items:center;justify-content:space-between;gap:6px}}
</style>"""


def _link(url, label):
    return f'<a href="{_e(url)}" target="_blank" rel="noopener noreferrer">{_e(label)} ↗</a>'


def _box(title, value, note, color=""):
    return (f'<div class="stat"><small>{_e(title)}</small><b class="{color}">{_e(value)}</b>'
            f'<small>{_e(note)}</small></div>')


def _multiple(row):
    v = row["estimate"]
    if v["eps"] is not None and v["eps"] <= 0:
        return "적자" if v["eps"] < 0 else "EPS 0"
    return fmt(v["per"], "배")


def _focus(data):
    row = data["focus"]
    if not row:
        return ('<div class="notice alert">종목을 하나로 특정할 수 없습니다. 아래 표에서 종목명이나 코드를 확인해 입력하세요.</div>')
    v = row["estimate"]
    title = f'<h2>{_e(row["name"])}</h2><small>{_e(row["code"])} · 공시 비중 {row["weight"]*100:.2f}%</small>'
    direction = v["direction"] if v["pct"] is None else fmt(v["pct"], "%", sign=True)
    note = f'분석 대상 중 {row["rank"]}위' if row["rank"] else "산출 보류"
    close = f'종가 {fmt(row["close"])} {row["currency"]}' if row["close"] else "종가 미확인"
    html = ('<div class="focus"><div class="flex">' + title + '</div><div class="stats">'
            + _box("EPS 추정치 변화", direction, v["period"] if v["eps"] is not None else "자료 미확인",
                   "accent" if v["prior"] is not None else "warn")
            + _box("예상 PER", _multiple(row), close)
            + _box("원화 변동성 기여", fmt(row["krw_contribution"], "%p", sign=True), note, "blue") + '</div>')
    if v["eps"] is not None:
        before = "" if v["prior"] is None else (
            f'<span class="observation">{_link(v["prior_url"], v["prior_date"])} {fmt(v["prior"])}</span> → ')
        html += (f'<p class="caption">EPS ({_e(row["currency"])})　{before}'
                 f'<span class="observation">{_link(v["url"], v["stamp"])} {fmt(v["eps"])}</span></p>')
    if v["reason"]:
        html += f'<p class="warn">{_e(v["reason"])}</p>'
    if row["issue"] and row["issue"] != "10거래일 관찰용 · 위험 산출 보류":
        html += f'<p class="warn">{_e(row["issue"])}</p>'
    return html + '</div>'


def _focus_details(row):
    v = row["estimate"]
    html = ""
    if v["eps"] is not None:
        html += (f'<p>{_e(v["source"])} · {_e(v["basis"])} · {_e(v["date_method"])} '
                 f'· 기준일과 {v["age"]}일 차이</p>')
        if v["per"] is not None:
            html += f'<p>종가가 같고 EPS가 10% 낮아지면 예상 PER은 <b>{fmt(v["per"]/.9, "배")}</b>입니다.</p>'
    if row["krw_share"] is not None:
        html += (f'<p>분석 범위 내 기여율 {fmt(row["krw_share"], "%")} · '
                 f'현지 통화 기준 연환산 변동성 {fmt(row["volatility"], "%")}</p>')
    return html


def _universe(data):
    ordered = sorted(data["rows"], key=lambda r: (r["rank"] or 10000, -r["weight"]))
    peak = max((abs(r["krw_contribution"] or 0) for r in ordered), default=0)
    rows = []
    for r in ordered:
        v = r["estimate"]
        name = f'<b>{_e(r["name"])}</b>'
        if r == data["focus"]:
            name = f'<span class="accent">{name}</span>'
        name += f'<small>{_e(r["code"])} · {r["weight"]*100:.2f}%</small>'
        eps = fmt(v["pct"], "%", sign=True) if v["pct"] is not None else (v["direction"] if v["prior"] is not None else "—")
        multiple = _multiple(r)
        if v["eps"] is not None:
            eps += f'<small>{_e(v["period"])}</small>'
        value = r["krw_contribution"]
        color = "blue" if value is None or value >= 0 else "warn"
        bar = "" if value is None or not peak else (
            f'<span class="p8bar {color}"><i style="width:{abs(value)/peak*100:.2f}%"></i></span>')
        contribution = fmt(value, "%p", sign=True) + bar
        if r["krw_share"] is not None:
            contribution += f'<small>{fmt(r["krw_share"], "%")}</small>'
        rows.append([name, eps, multiple, contribution])
    columns = ["종목 · 공시 비중", "EPS 변화", "예상 PER", "위험 기여<br>기여율"]
    if not data["focus"] or len(rows) <= 5:
        return _table(columns, rows)
    return _table(columns, rows[:5]) + _details(f'나머지 {len(rows) - 5}개 항목', _table(columns, rows[5:]))


def _method(data):
    group = data["combined"]
    method = '<p>공시 비중을 100%로 재조정하지 않았습니다.</p>'
    if group:
        method += (f'<p>{_e(group["start"])} ~ {_e(group["end"])} · 공통 수익률 {group["n"]}개 · '
                   f'변동성과 기여도 합계의 차이 {group["residual"]:.2g}%p</p>')
    if data["fx"]:
        method += ('<p>미국 수정종가에 같은 날짜의 원/달러 환율을 곱합니다. '
                   + _link("https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html",
                           "유럽중앙은행 기준환율") + '의 원/유로를 달러/유로로 나눕니다. 환헤지는 가정하지 않습니다. '
                   '한국·미국의 종가와 환율 시각이 다릅니다.</p>')
    method += ('<p>공통 거래일의 수정종가를 사용합니다. 휴장일은 채우지 않습니다. '
               '수익률의 표본 표준편차에 √252를 곱해 연환산합니다. 종목별 기여도는 종목과 바스켓 수익률의 공분산에 '
               '종목 비중을 곱하고 바스켓 표준편차로 나눈 뒤 연환산합니다. 기여도가 음수면 변동성을 낮춥니다. '
               '기여율은 기여도를 분석 대상의 연환산 변동성으로 나눈 값입니다.</p>'
               '<p>같은 출처의 같은 회계연도 EPS 추정치를 비교합니다. 시세 기간을 바꿔도 발표일은 같습니다. '
               '이전 EPS가 0 이하이거나 적자로 전환하면 변화율을 생략합니다. 예상 PER은 연간 추정 EPS가 양수일 때만 '
               '현지 종가를 추정 EPS로 나눠 계산합니다. 기업마다 회계연도와 조정 방식이 다를 수 있습니다.</p>')
    return method + (f'<small>{_link(data["url"], "ACE 공시")} · {_e(data["snapshot"])} · '
                     f'{_e(data["audit"])} · {_e(data["version"])}</small>')


def _coverage(data):
    group = data["combined"]
    n = len(data["rows"])
    cov = data["coverage"]
    rows = [[label, f'{item["count"]}/{n}', fmt(item["weight"]*100, "%"),
             fmt((data["total"]-item["weight"])*100, "%")] for label, item in (
                 ("EPS 추정치", cov["eps"]), ("EPS 변화", cov["change"]), ("예상 PER", cov["per"]),
                 ("원화 위험", group or {"count": 0, "weight": 0}))]
    html = _table(["항목", "산출 수", "분석 비중", "제외 비중"], rows)
    excluded = {}
    for row in data["rows"]:
        if row["issue"]:
            excluded.setdefault(row["issue"], []).append(f'{_e(row["name"])} {row["weight"]*100:.2f}%')
    for issue, names in excluded.items():
        if len(names) == n:
            html += f'<p>{_e(issue)} · 전체 {n}개 항목</p>'
        else:
            html += f'<p><b>{_e(issue)}</b> · {", ".join(names)}</p>'
    return html


def render(data, theme, *, agent=False):
    row = data["focus"]
    html = (_STYLE + '<div class="issuers"><header class="titleline"><div><div class="kicker">편입 종목 연구</div>'
            f'<h1>{_e(data["fund"])}</h1><small>{_e(data["ticker"])} · {_e(data["style"])}</small></div>'
            f'<small>{_e(data["day"])} · {data["window"]}거래일</small></header>{_agent_notice(agent)}' + _focus(data))
    if data["warnings"]:
        html += '<div class="notice alert">' + '<br>'.join(map(_e, data["warnings"])) + '</div>'
    group = data["combined"]
    if group:
        html += (f'<div class="flex scope"><b>원화 연환산 변동성 {group["volatility"]:.2f}%</b>'
                 f'<small>분석 비중 {group["weight"]*100:.2f}% / 공시 합계 {data["total"]*100:.2f}%</small></div>')
    basis = "설정 바스켓의 공시 비중을 과거에 고정해 분석했습니다." if group else "설정 바스켓 기준입니다."
    html += f'<p class="caption">{basis} 실제 보유 내역과 다를 수 있습니다.</p>'
    if row:
        html += f'<p class="caption">분석 근거 ID　<code class="ref-id">{_e(data["ref"])}</code></p>'
    title = "원화 변동성 기여도순" if data["combined"] else "공시 비중순"
    html += _section(f'편입 항목 {len(data["rows"])}개', f'{title} · — 미산출') + _universe(data)
    html += _details("분석 범위와 위험 계산 제외 사유", _coverage(data))
    method = (_focus_details(row) if row else "") + _method(data)
    html += _details("자료 출처와 계산 방법", method)
    if row:
        html += _details("검증 전 가설", _e(data["hypothesis"]["investor_value"]))
    return _page(html + '</div>', theme)
