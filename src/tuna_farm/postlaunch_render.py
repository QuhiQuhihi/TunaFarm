"""Launch review in the existing FINOS comparison widget."""

from .history_render import (
    _agent_notice,
    _details,
    _e,
    _metrics,
    _page,
    _section,
    _table,
)
from .postlaunch import aum_gap, money, pct


def _url(link, title):
    return f'<a class="blue" href="{_e(link)}" target="_blank" rel="noreferrer">{_e(title)}</a>' if link else _e(title)


def _risk(value):
    return "—" if value is None else f"{value:.2f}%"


def _caption(text):
    return f'<p class="caption">{_e(text)}</p>'


def _thesis(data):
    t, perf, demand = data["thesis"], data["performance"], data["demand"]
    issuer = perf["issuer"]
    out = _metrics(
        ("상장 후 NAV 수익률", pct(issuer["nav"]), _url(perf["source"], "운용사 공시 · 누적"), "accent"),
        (data["methods"]["role"] + " 수익률", pct(issuer["benchmark"]), "단순 차이 " + pct(issuer["difference"], "%p"), ""),
        ("순자산 (원)", money(demand["aum"]), "최초 " + money(demand["seed"]["aum"]), ""),
        ("좌수 증감률 추정", pct(demand["unit_pct"]), "최초 좌수 대비", "blue"))
    if issuer["reason"]:
        out += f'<p class="warn">{_e(issuer["reason"])}</p>'
    out += _section("상장 전 투자 취지" if t["scope"] == "before" else "투자 취지 · 발표 시점 확인",
                    _url(t["url"], f'{t["publisher"]} · {t["date"]}'))
    out += (f'<section class="panel"><b>{_e(t["thesis"])}</b>'
            f'<p class="caption">반론　{_e(t["counter"])}</p></section>')
    caution = ("누적 수익률 차이만으로 추적오차를 판단할 수 없습니다. 분배금과 비용, 지수 산출 기준을 확인하세요."
               if data["style"] == "패시브" else
               "종목 선정 효과를 판단하려면 당시 보유 비중과 요인별 기여도가 필요합니다. 비교지수 비중과 운용 목표를 구분하세요.")
    original = _url(t.get("benchmark_url"), t["benchmark"])
    if t.get("benchmark_date"):
        original += " · " + _e(t["benchmark_date"])
    detail = (f'<p>{_e(t["test"])}</p>' + _caption(caution)
              + f'{_e(t["name"])} · {_url(t["url"], t["title"])}<br>'
              + original + _caption(t["note"]))
    return out, _details("검증 방법과 출시 당시 자료", detail)


def _forecast(data, units=""):
    a, d, p = data["archive"], data["demand"], data["performance"]
    valid = a["status"] == "valid"
    out = ""
    if valid:
        out += (f'<div class="notice"><b>팀의 가설　{_e(a["thesis"])}</b><br>기각 조건　{_e(a["reject"])}'
                f'<br><small>{_e(a["source_ref"])} · 결정 {_e(a["decided_at"])} · 입수 {_e(a["available_at"])}'
                ' · 원문과 기록 시각은 담당자 확인 필요</small></div>')
    table = []
    for row in d["rows"]:
        period = p["horizons"][str(row["months"])]
        label = f'{row["months"]}개월'
        price = pct(row["return"]) if row["return"] is not None else "보류"
        aum = money(row["aum"]) if row["aum"] is not None else "보류"
        if valid:
            table.extend([(label, "시장 수익률", pct(row["expected_return"]), price, pct(row["return_gap"], "%p")),
                          (label, "순자산", money(row["expected_aum"]), aum, aum_gap(row["aum_gap"]))])
        else:
            table.append((label, price, _risk(period["loss"]), aum, _e(row["date"])))
    out += _table(["상장 후", "지표", "당시 예상", "실제", "실제 − 예상"] if valid else
                  ["상장 후", "시장 수익률", "최대낙폭", "순자산", "순자산 기준일"], table)
    out += _caption("시장 수익률은 상장일부터 각 기념일까지의 원화 수정종가 기준입니다. 휴장일에는 직전 거래일 종가를 씁니다. "
                    "순자산은 상장 월에서 해당 개월 수만큼 지난 달의 공시액(억 원)입니다.")
    notes = []
    for r in d["rows"]:
        m = str(r["months"])
        period = p["horizons"][m]
        if period["reason"] or r["aum"] is None or "보류" in r["note"]:
            issues = [period["reason"], r["note"] if r["aum"] is None or "보류" in r["note"] else ""]
            notes.append(f'{m}개월　' + " · ".join(x for x in issues if x))
    if notes:
        out += _caption(" / ".join(notes))
    info = _table(["기간", "종가 기준일", "연 변동성", "순자산 기준일"], [
        (f'{r["months"]}개월', _e(p["horizons"][str(r["months"])]["end"]),
         _risk(p["horizons"][str(r["months"])]["volatility"]), _e(r["date"])) for r in d["rows"]])
    latest = p["latest"]
    info += _caption(f'상장일 종가부터 기준일까지　수익률 {pct(latest["return"])} · 최대낙폭 {_risk(latest["loss"])} '
                     + latest["reason"] + " " + p["note"])
    info += _caption("월간 보고서의 순자산은 억 원 단위로 반올림됩니다. 월말 마지막 거래일과 기준가가 맞을 때만 예상치와 대조합니다.")
    if a["status"] != "shared":
        info += (f'<p>출시 전 원문을 확인한 뒤 <code>runs/research/launch11/forecasts/{_e(data["ticker"])}.json</code>'
                 '에 기록하세요. 팀 기록은 로컬에서만 대조합니다. 입력 예시는 docs/phase11.md에 있습니다.</p>')
    out += units + _details("계산 기준" if a["status"] == "shared" else "계산 기준과 출시 전 기록 연결", info)
    if valid:
        return _section("예상과 실제 결과", "출시 전 팀 기록 기준") + out
    return (f'<p class="caption"><b>예측 오차 보류</b> · {_e(a["reason"])}</p>'
            + _details("기간별 시장 수익률과 순자산, 좌수 변화", out))


def _units(data):
    d = data["demand"]
    seed = d["seed"]
    out = _url(seed["url"], f'거래소 공시 · {seed["announced"]}')
    if d["shares"] is not None:
        out += (f'<p>최초 {seed["shares"]:,}좌 → 현재 약 {d["shares"]:,}좌　'
                f'<b class="blue">{d["unit_change"]:+,}좌</b></p>')
        out += _table(["최초 좌수 유지 시", "좌수 증감분의 현재 가치", "공시 순자산"],
                      [(money(d["fixed_aum"]), money(d["unit_value"], signed=True), money(d["aum"]))])
    return _details("최초 좌수와 증감분의 평가액" if d["shares"] is not None else "좌수 증감 추정 보류",
                    out + _caption(d["note"]) + _url(d["reports"], "ACE 월간 보고서 목록"))


def _peers(p):
    kr, us = p["domestic"], p["foreign"]
    out = _section("국내 경쟁 ETF와 사후 비교", f'{p["window"]}거래일 · 원화 수정종가')
    comparison = (f'<p>{_e(kr["entry"])} · {_e(kr["listing_date"])}</p>'
                  + _caption(kr["method"] + " " + kr["fit"]))
    if p["issue"]:
        out += f'<p>{_url(kr["url"], kr["name"])}</p><p class="warn">{_e(p["issue"])}</p>'
    else:
        out += (f'<div class="flex"><span>ACE − {_url(kr["url"], kr["name"])}</span>'
                f'<b class="blue">수익률 차이 {pct(p["full"]["gap"], "%p")}</b></div>')
        comparison += _table(["구간", "기간", "ACE", "경쟁 ETF", "차이"], [
            (label, _e(r["start"]) + " → " + _e(r["end"]), pct(r["ace"]), pct(r["peer"]), pct(r["gap"], "%p"))
            for label, r in (("전반", p["early"]), ("후반", p["late"]), ("전체", p["full"]))])
        comparison += _caption(f'전체 최대낙폭　ACE {_risk(p["full"]["ace_loss"])} · 경쟁 ETF {_risk(p["full"]["peer_loss"])}')
    comparison += _caption(p["note"]) + _caption(f'국내 상품 설명 기준일　{kr["as_of"] or "미표기"}')
    foreign = _section("해외 참고 ETF · 달러 기준") + _url(us["url"], us["name"]) + _caption(us["method"] + " " + us["fit"])
    foreign += _caption(us["issue"] or f'{us["start"]} → {us["end"]} · 수익률 {pct(us["return"])} · 최대낙폭 {_risk(us["loss"])}')
    foreign += _caption(f'해외 상품 설명 기준일　{us["as_of"] or "미표기"}')
    return out + _details("기간별 비교와 해외 참고 ETF", comparison + foreign)


def _methods(m, events):
    out = _url(m["source"], m["benchmark"]) + _caption(m["rule"])
    changed = sum(e["method_change"] is True for e in m["events"])
    status = f'산출 규칙 변경 {changed}건' if changed else '산출 규칙 변경 미확인'
    if changed:
        out += _caption("반영 전후의 성과만으로 규칙 변경의 효과를 판단할 수 없습니다.")
    for e in m["events"]:
        stamp = _url(e["source"], e["announced"] + " 발표")
        if e["rule_date"]:
            stamp += " · 규정 시행 " + _e(e["rule_date"])
        stamp += " · " + _url(e["supplement"], "반영 " + (e["effective"] or "미확인"))
        out += (f'<div class="notice"><b>{_e(e["category"])}</b>　<small>{stamp}</small><br>'
                f'{_e(e["before"])} → {_e(e["after"])}<br>{_e(e["implication"])}</div>')
    for e in events:
        if e["issue"]:
            out += _caption(e["issue"])
        else:
            out += _table(["반영일 종가 기준", "기간", "시장 수익률", "최대낙폭"], [
                (label, _e(r["start"]) + " → " + _e(r["end"]), pct(r["return"]), _risk(r["loss"]))
                for label, r in (("이전 20거래일", e["before"]), ("이후 20거래일", e["after"]))])
    return _details(f'{_e(m["role"])} 공시 · {status} · {_e(m["as_of"])} 기준', out + _caption(m["coverage"]))


def render(data, theme, *, agent=False):
    out = ('<header class="titleline"><div><div class="kicker">출시 후 연구</div>'
           f'<h1>{_e(data["name"])}</h1><small>{_e(data["ticker"])} · {_e(data["style"])}</small></div>'
           f'<small>{_e(data["listing"])} 상장 → {_e(data["day"])} 기준</small></header>{_agent_notice(agent)}')
    thesis, sources = _thesis(data)
    out += thesis + _forecast(data, _units(data)) + _peers(data["peers"])
    draft = data["proposal"]
    out += _section("개선 가설", "검토 전")
    out += f'<p>{_e(data["methods"]["question"])}</p>'
    out += f'<p class="caption">분석 근거 ID　<code class="ref-id">{_e(data["ref"])}</code></p>'
    out += _details("대안과 기각 조건",
                    f'<p>대안　{_e(draft["rule"])}</p><p>기각 조건　{_e(draft["counterargument"])}</p>'
                    f'<p>검증　{_e(draft["next_check"])}</p><p>수요 조사　{_e(draft["demand"])}</p>')
    out += sources + _methods(data["methods"], data["peers"]["events"])
    return _page(out, theme)
