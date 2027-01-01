"""Script-free FINOS index study. Only the design period is visible here."""

from .history_render import _agent_notice, _details, _e, _page, _section, _table
from .index_research import differences
from .index_study import label

_QUESTION = {
    "L": "최근 변동성이 낮은 기업을 고르면 전체 동일비중보다 최대 낙폭이 작아질까?",
    "M": "최근 주가가 강했던 기업에 집중하면 비용을 차감해도 전체 동일비중을 앞설까?",
    "W": "공시 비중이 큰 핵심 기업만 담아도 ACE ETF보다 낙폭을 키우지 않고 수익률을 높일 수 있을까?",
}


def _chart(data):
    series = [("설계안", "accent", "solid", data["selected"]),
              ("ACE ETF", "blue", "dashed", data["ace"]),
              ("전체 동일비중", "quiet", "dotted", data["simple"])]
    paths = [v for _, _, _, r in series for v in r.get("path", [])]
    lo, hi = min(paths), max(paths)
    span = hi - lo or 1

    def y(v):
        return 123 - (v-lo) / span * 109

    start, end = _e(data["dates"][0]), _e(data["dates"][-1])
    svg = (f'<svg viewBox="0 0 460 153" style="width:100%;display:block;max-height:260px" role="img" '
           f'aria-label="{start}부터 {end}까지 원화 기준 성과 추이, 시작값 100">')
    for v in (lo, lo + span/2, lo + span):
        svg += (f'<path d="M42 {y(v):.2f}H454" stroke="var(--line)"/>'
                f'<text x="0" y="{y(v)+4:.2f}" fill="var(--quiet)" font-size="11">{v:.1f}</text>')
    for _, color, line, r in reversed(series):
        if "path" not in r:
            continue
        values = r["path"]
        points = " ".join(f"{42+410*i/(len(values)-1):.2f},{y(v):.2f}" for i, v in enumerate(values))
        width = 2.6 if color == "accent" else 1.6
        dash = {"solid": "none", "dashed": "6 3", "dotted": "2 3"}[line]
        svg += (f'<polyline points="{points}" stroke="var(--{color})" fill="none" stroke-width="{width}" '
                f'stroke-dasharray="{dash}"/>')
    svg += (f'<text x="42" y="145" fill="var(--quiet)" font-size="11">{start}</text>'
            f'<text x="453" y="145" text-anchor="end" fill="var(--quiet)" font-size="11">{end}</text></svg>')
    rows = []
    for name, color, line, r in series:
        if "path" in r:
            turn = f'{r["turnover"]:.1f}%' if "turnover" in r else "—"
            legend = (f'<b style="color:var(--{color})"><i style="display:inline-block;width:16px;'
                      f'vertical-align:middle;border-top:2px {line}"></i> {name}</b>')
            rows.append((legend, f'{r["return"]:+.2f}%', f'{r["loss"]:.2f}%', turn))
        else:
            rows.append((name, "보류", "—", "—"))
    return svg + _table(("시작값 100", "수익률", "최대낙폭", "누적 회전율"), rows)


def _event(d, event):
    weights = event["weights"]
    names = d["names"]
    rows = [(_e(names[k]), f'<span class="muted">{_e(k)}</span>',
             f'<div class="bar"><i class="accent" style="width:{w/.30:.3%}"></i></div>', f"{w:.2%}")
            for k, w in weights.items()]
    html = (f'<p class="caption">공시 {event["basket"]} → 판단 {event["signal"]} → 적용 {event["day"]}<br>'
            f'적격 {event["eligible"]}종목 · 공시 비중 합 {event["basket_weight"]:.2%} 중 '
            f'적격 합 {event["eligible_weight"]:.2%} · 회전율 {event["turnover"]:.1f}%</p>'
            + _table(("종목명", "코드", "눈금 0~30%", "목표 비중"), rows))
    if event["excluded"]:
        html += _details("제외 내역", _table(("종목", "사유"), [
            (_e(names.get(k, k)), _e(reason)) for k, reason in event["excluded"].items()]))
    return html


def _details_for_rule(d):
    r = d["selected"]
    events = r["events"]
    text = _event(d, events[-1])
    if len(events) > 1:
        text += _details(f"이전 조정 {len(events)-1}회", "".join(
            _details(e["day"], _event(d, e)) for e in reversed(events[:-1])))
    out = _details(f'모의 편입 종목과 제외 사유 · {_e(events[-1]["day"])} 기준', text)
    text = ('<p class="caption">' + '<br>'.join(map(_e, differences(d))) + '</p>'
            f'<p>비용 전 {r["gross"]:+.2f}% → 10bp 적용 {r["return"]:+.2f}% → '
             f'20bp 적용 {r["double_cost"]:+.2f}%</p>'
             f'<p class="caption">누적 비용 {r["cost_bp"]:.2f}bp · 첫 편입 회전율 100% 포함. '
             '매수·매도 금액에 각각 비용을 적용했습니다.</p>')
    if r["bottleneck"]:
        text += (f'<p>{_e(d["names"][r["bottleneck"]])} 기준 '
                 f'최대 {r["days"]:.2f}일 · 거래대금이 절반이면 {r["stress_days"]:.2f}일<br>'
                 f'거래대금이 절반으로 줄면 하루에 약 {r["capacity"]/1e8:,.1f}억 원까지 조정할 수 있습니다. '
                 '최근 20일 평균 거래대금의 10% 참여를 가정했습니다.</p>')
    return out + _details(f'성과 차이와 유동성 · 순자산 100억 원 가정 · 누적 비용 {r["cost_bp"]:.2f}bp', text)


def _diagnostics(d):
    stats = d["stats"]
    score = stats["trials"].get(d["rule"], {})

    def pct(v):
        return "보류" if v is None else f"{v:.1%}"

    rows = []
    for code, r in d["trials"].items():
        if "return" in r:
            rows.append((label(code), f'{r["return"]:+.2f}%', f'{r["loss"]:.2f}%',
                         "유동성 점검" if r["status"] == "review" else "계산"))
        else:
            rows.append((label(code), "—", "—", _e(r["reason"])))
    effective = stats.get("n_effective")
    return _details(f'규칙 비교와 과적합 점검 · {len(rows)}개 중 {d["failed"]}개 실패',
            f'<p>PSR {pct(score.get("psr"))}　DSR {pct(score.get("dsr"))}　PBO {pct(stats["pbo"])}</p>'
            + f'<p class="caption">ACE ETF 대비 일별 순초과수익률 · 중복 제외 {stats["n_trials"]}개'
            + (f' · 상관 조정 후 약 {effective:.1f}개' if effective else "") + '<br>'
            + _e(stats["reason"].replace("소표본 DSR은 참고용 근사치입니다.", "DSR 판정을 보류합니다."))
            + '</p>'
            + _details("모든 조합과 실패 사유", _table(("규칙", "순수익률", "최대낙폭", "상태"), rows))
            + _details("통계 해석", "PSR은 샤프 비율이 0을 웃돌 확률, DSR은 여러 규칙을 시도한 효과를 조정한 확률입니다. "
                       "PBO는 설계 표본을 반복 분할해 선택한 상위 규칙이 다른 쪽에서 중간 이하로 밀린 비율입니다. "
                       "동일한 수익 경로는 한 번만 세고 실패한 규칙에는 수익률을 붙이지 않습니다."))


def render(d, theme, *, agent=False):
    m, r = d["manifest"], d["selected"]
    out = ('<header class="titleline"><div><div class="kicker">지수 설계·백테스트</div>'
           f'<h1>{_e(m["name"])}</h1><small>{_e(m["ticker"])} · {_e(m["style"])}</small></div>'
           f'<span class="tag blue">과거 자료로 모의실험</span></header>{_agent_notice(agent)}'
           f'<p class="caption">{label(d["rule"])}마다 조정</p>')
    out += _section("설계 구간", f'원화 · {len(d["dates"])-1}일 · 검증용 {d["reserved"]}일 별도')
    if "reason" in r:
        out += (f'<div class="notice alert">계산 보류 · {_e(r["reason"])}</div>'
                f'<p class="caption">{_e(d["dates"][0])} ~ {_e(d["dates"][-1])}</p>')
    else:
        out += _chart(d)
        out += '<p class="caption">설계안과 동일비중은 거래금액당 10bp를 차감했습니다. ACE는 수정종가 기준입니다.</p>'
        if r["status"] == "review":
            out += (f'<div class="notice alert">유동성 점검 필요 · 순자산 100억 원에서 거래대금이 절반으로 줄면 '
                    f'조정에 최대 {r["stress_days"]:.2f}일이 걸립니다. 모의실험은 당일 조정을 가정합니다.</div>')
        for name, obj in (("ACE ETF", d["ace"]), ("동일비중", d["simple"])):
            if "reason" in obj:
                out += f'<p class="warn">{name} · {_e(obj["reason"])}</p>'
    out += '<p class="caption">설정 바스켓의 최초 공개 시각은 미확인입니다. 분석 기간이 짧아 가설 채택을 보류합니다.</p>'
    if m["style"] == "액티브":
        out += '<p class="caption">가설을 규칙으로 옮긴 모의 결과입니다. 실제 운용 판단은 별도로 확인하세요.</p>'
    save = ("저장하면 실패 사유만 기록합니다. 검증 구간은 열지 않습니다." if "reason" in r else
            "저장하면 규칙을 고정하고 남은 기간을 검증합니다. 같은 구간을 다시 쓰면 탐색용으로 표시합니다.")
    out += (f'<p class="caption">분석 근거 ID　<code class="ref-id">{_e(d["ref"])}</code></p>'
            f'<div class="notice">아이디어 작성에 이 ID를 넣으세요. {save}</div>')
    if "net" in r:
        out += _details_for_rule(d)
    out += _diagnostics(d)
    sources = _table(("바스켓 기준일", "수집 시각 · UTC"), [
        (f'<a class="blue" target="_blank" rel="noreferrer" href="{_e(src["url"])}">{day}</a>',
         _e(src["captured"][:19].replace("T", " "))) for day, src in m["sources"].items()])
    gaps = "".join(f'<p class="warn">{_e(day)} · {_e(reason)}</p>' for day, reason in m["skipped"].items())
    out += gaps + _details("투자 가설과 자료 출처", (
        f'<p><b>{_QUESTION[d["rule"][0]]}</b></p>'
        "판단일 기준 가장 최근의 ACE 설정 바스켓 표본을 씁니다. 현금·선물·ETF와 확인되지 않은 종목을 제외합니다. "
        "저변동과 추세는 최근 20개 수익률의 표준편차와 누적 수익률입니다. 공시 비중은 원문 순위입니다. "
        "기업당 한 종목을 뽑고 순위 가중은 1위부터 내림차순으로 점수를 줍니다. 상한 초과분은 남은 종목에 재배분합니다. "
        "다음 평가일 종가로 적용하고, 전체 동일비중은 적격 기업을 20일마다 조정합니다. "
        "해외형은 한국·미국·ECB 공통일에 원화로 환산합니다. 시차와 환헤지 차이가 있습니다. "
        "공식 지수와 실제 운용 내역은 별도 확인이 필요합니다. 종목 선정에 과거 EPS를 쓰지 않습니다."
        f'<p class="caption">시세 { _e(m["market"]) } · 계산 방식 {m["version"]} · 검증 종료 {d["end"]}</p>'
        + sources))
    return _page(out, theme)
