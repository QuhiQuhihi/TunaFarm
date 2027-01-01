"""Korean peer comparison for the existing FINOS research widget."""

from .history_render import _agent_notice, _details, _e, _page, _section, _table
from .peer_study import RESEARCH_DATE, labels

_STYLE = """<style>
.tf .peers td,.tf .peers th{padding:7px 5px}
.peers .section-head{margin:14px 0 6px}
.peers article{margin:12px 0;padding-left:12px;border-left:2px solid var(--line)}
.peers article p{margin:4px 0}
.peers a{color:var(--blue)}
.peers .graph{display:block;width:100%;max-height:155px;margin:5px 0}
.peers .graph text{fill:var(--quiet);font-size:11px}
.peers td:first-child{white-space:normal}
.peers .reference-us{margin:10px 0;padding:10px 12px;background:var(--panel);border-radius:6px}
.peers .reference-us small{display:block;margin-top:3px}
.peers .sample{display:inline-block;width:18px;vertical-align:middle;border-top:2px solid;margin-right:6px}
.peers .sample.blue{border-top-style:dashed}
.peers .criterion{margin-bottom:6px}
@media(max-width:470px){.peers .graph text{font-size:14px}}
@media(max-width:390px){.tf .peers td,.tf .peers th{padding:6px 3px}}
</style>"""


def _graph(a, b):
    if a["issue"] or b["issue"] or a["dates"] != b["dates"] or len(a["dates"]) < 2:
        return ""
    lines = [[v / item["prices"][0] * 100 for v in item["prices"]] for item in (a, b)]
    high = max(map(max, lines)) + 0.4
    low = min(map(min, lines)) - 0.4

    def y(v):
        return 9 + 88 * (high - v) / (high - low)

    out = ('<svg class="graph" role="img" aria-label="원화 수정종가 추이. 시작일 100. 실선은 ACE, 점선은 국내 경쟁 ETF" '
           'viewBox="0 0 430 119" xmlns="http://www.w3.org/2000/svg">')
    for v in (low, high, 100):
        if v != 100 and abs(y(v) - y(100)) < 14:
            continue
        out += (f'<path d="M45 {y(v):.1f} h382" stroke="var(--line)" stroke-dasharray="3 3"/>'
                f'<text x="41" y="{y(v)+4:.1f}" text-anchor="end">{v:.1f}</text>')
    for color, series in zip(("accent", "blue"), lines, strict=True):
        points = " ".join(f"{45+i*382/(len(series)-1):.1f},{y(v):.1f}" for i, v in enumerate(series))
        dash = ' stroke-dasharray="5 3"' if color == "blue" else ""
        out += (f'<polyline points="{points}" stroke="var(--{color})" stroke-width="1.9" fill="none"{dash}/>'
                f'<circle cx="427" cy="{y(series[-1]):.1f}" r="2.8" fill="var(--{color})"/>')
    return (out + f'<text x="45" y="116">{_e(a["dates"][0])}</text>'
            '<text x="236" y="116" text-anchor="middle">수정종가 · 시작일 100</text>'
            f'<text x="427" y="116" text-anchor="end">{_e(a["dates"][-1])}</text></svg>')


def _products(data):
    a, b, us = data["products"]
    chart = _graph(a, b)
    rows = []
    for color, p in (("accent", a), ("blue", b)):
        line = f'<span class="sample {color}"></span>' if chart else ""
        desc = (f'<b>{line}{_e(p["name"])}</b>'
                f'<small>{_e(p["code"])} · {_e(p["style"])} · {_e(p["role"])}</small>')
        if p["issue"]:
            if not data["issue"].startswith(f'{p["name"]} · {p["issue"]}'):
                desc += f'<small class="warn">{_e(p["issue"])} · 수정종가 {p["count"]}개</small>'
            rows.append([desc, "—", "—"])
        else:
            rows.append([desc, f'{p["return"]:+.2f}%', f'{p["loss"]:.2f}%'])
    name = _e(us["name"].split(" (")[0])
    figures = (f'<span class="warn">{_e(us["issue"])} · 종가 {us["count"]}개</span>' if us["issue"] else
               f'수익률 {us["return"]:+.2f}% · 최대낙폭 {us["loss"]:.2f}%')
    return (_table(["국내 ETF · 원화(KRW)", "수익률", "최대낙폭"], rows) + chart
            + f'<div class="reference-us"><b>{name}</b> <span class="muted">{_e(us["code"])} · {_e(us["style"])}</span>'
            f'<small>미국 참고 상품 · 달러(USD) · {figures}</small></div>')


def _sources(data):
    details = ""
    for p in data["products"]:
        details += (f'<article><a href="{_e(p["url"])}" target="_blank" rel="noopener noreferrer">'
                    f'{_e(p["name"])} ↗</a><p>{_e(p["method"])}</p><p>{_e(p["fit"])}</p>'
                    f'<small>{_e(p["terms"])}</small></article>')
    b = data["basket"]
    total = b["상위 3개 합계(%)"]
    if total is not None:
        top = " · ".join(f'{_e(b[f"{n}위"])} {_e(b[f"{n}위 비중(%)"])}%' for n in (1, 2, 3))
        details += (f'<b>ACE 설정 바스켓 상위 3개 · {_e(total)}%</b><p>{top}</p>'
                    '<p class="caption">설정 바스켓은 실제 보유 내역과 다를 수 있습니다.</p>')
    else:
        details += '<p>공시 항목이 3개 미만이라 상위 3개 비중을 계산하지 않았습니다.</p>'
    return (details + f'<p class="caption">상품 조사일 {RESEARCH_DATE} · 시세 기준일 이후의 설명과 비용은 실험에서 제외했습니다. '
            '국내 총보수와 미국 총비용률은 포함 항목이 다릅니다.</p>')


def _experiment(data):
    style = data["basket"]["운용 방식"]
    html = _section("국내 ETF 혼합 실험", f'{_e(style)} · 과거 원화 수익률 기준')
    if data["issue"]:
        return html + f'<div class="notice alert">판정 보류 · {_e(data["issue"])}</div>'
    rows = []
    for t in data["trials"]:
        flags = [f'<span class="{"accent" if v == "충족" else "muted"}">{v}</span>' for v in labels(t)]
        rows.append([f'<b>{t["weight"]}%</b>', f'{t["return"]:+.2f}%', f'{t["loss"]:.2f}%', *flags])
    budget = data["budget"]
    criterion = (f'ACE보다 최대낙폭이 작고 수익률이 뒤지는 폭은 {budget}%p 이내인가?' if style == "패시브" else
                 f'국내 경쟁 ETF보다 수익률이 높고 최대낙폭이 커진 폭은 {budget}%p 이내인가?')
    html += f'<p class="criterion">{criterion}</p>'
    return html + _table(["ACE 비중", "수익률", "최대낙폭", "전체", "전반", "후반"], rows)


def _method(data):
    text = ('<p>분할과 분배금을 반영한 수정종가로 수익률을 계산했습니다. 차트는 시작일을 100으로 둡니다. '
            '최대낙폭은 기간 중 고점에서 가장 크게 하락한 비율을 양수로 표시합니다.</p>'
            '<p>시장가격과 NAV는 다를 수 있습니다. 미국 ETF는 거래일과 마감 시각, 통화가 달라 혼합 실험에서 제외했습니다.</p>')
    if data["trials"]:
        mid = data["products"][0]["dates"][data["window"] // 2]
        text += ('<p>처음에 ACE를 제외한 나머지는 국내 경쟁 ETF에 투자하고 기간 중 비중을 조정하지 않습니다. '
                 f'전체 기간을 {_e(mid)} 종가 기준으로 나눠 전반과 후반에 각각 처음 비중을 적용했습니다. '
                 '추가 거래비용과 세금은 제외하고 반올림 전에 판정했습니다.</p>')
    text += f'<p>판정 기준 · {_e(data["rule"])}</p>'
    return text + f'<small>{_e(data["version"])} · {_e(data["snapshot"])} · {_e(data["audit"])}</small>'


def render_study(data, theme="dark", *, agent=False):
    period = f'{_e(data["start"])} ~ {_e(data["day"])}' if data["start"] else f'{_e(data["day"])} 기준'
    out = (_STYLE + '<div class="peers"><header class="titleline"><div><div class="kicker">국내·해외 비교</div>'
           f'<h1>ETF 수익률과 최대낙폭</h1></div><small>한국 {data["window"]}거래일 · {period}</small></header>{_agent_notice(agent)}'
           + _products(data) + _experiment(data))
    out += ('<p class="caption">혼합 실험으로 새 규칙의 효과나 투자 수요를 판단할 수 없습니다.</p>'
            f'<p class="caption">분석 근거 ID　<code class="ref-id">{_e(data["ref"])}</code></p>')
    out += _details("검증 전 가설과 다음 실험", f'<b>{_e(data["idea"])}</b><p>{_e(data["next_test"])}</p>')
    out += _details("편입 기준 · 비교 이유 · 비용과 출처", _sources(data))
    out += _details("계산 방법과 시세 자료", _method(data))
    return _page(out + "</div>", theme)
