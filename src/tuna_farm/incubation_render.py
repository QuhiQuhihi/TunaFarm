"""Read-only FINOS view of the saved rule, forward observations and launch scenarios."""

from .history_render import _agent_notice, _details, _e, _page, _section, _table
from .incubation_review import UNIT, money
from .index_study import label
from .paper_portfolio import session


def _amount(value):
    return "—" if value is None else f"{value/UNIT:,.2f}"


def _performance(d):
    p = d["perf"]
    if not p:
        return '<p>등록 후 첫 평가일을 기다리고 있습니다. 두 번째 종가부터 수익률을 비교합니다.</p>'
    if not p["intervals"]:
        return (f'<p>{_e(p["from"])} 첫 편입 · 비용 {p["cost_bp"]:.2f}bp · 회전율 {p["turnover"]:.1f}%</p>'
                '<p class="caption">다음 평가일 종가부터 첫 편입 비용을 포함한 수익률을 비교합니다.</p>')
    rows = [(name, f'{p[k]["return"]:+.2f}%', f'{p[k]["loss"]:.2f}%')
            for name, k in (("설계 지수 · 비용 전", "gross"), ("모의 운용 · 비용 후", "net"),
                            ("ACE ETF · 수정종가", "ace"), ("전체 동일비중 · 비용 후", "simple"))]
    details = [(_e(r["day"]), f'{r["net"]:+.2%}' if r["day"] != p["from"] else "편입 비용만 반영",
                f'{r["ace"]:+.2%}' if r["day"] != p["from"] else "—", f'{r["turnover"]:.1%}', f'{r["cost_bp"]:.2f}')
               for r in reversed(d["observations"])]
    return (f'<p>{_e(p["from"])} ~ {_e(p["to"])} · {p["intervals"]}개 구간</p>'
            + _table(("원화", "누적 수익률", "최대낙폭"), rows)
            + f'<p class="caption">첫 편입 비용 포함 · 누적 {p["cost_bp"]:.2f}bp · 회전율 {p["turnover"]:.1f}%</p>'
            + _details("일별 수익률과 비용", _table(("평가일", "모의", "ACE", "회전율", "비용(bp)"), details)))


def _portfolio(d):
    book, first = d["book"], d["initial"]
    info = first["estimate"]
    allocation = book if book["weights"] else first
    weights = allocation["weights"]
    count = len(weights)
    names = allocation["names"]
    title = "현재 모의 비중" if book["weights"] else "최초 목표 비중"
    rows = [(_e(names[k]), f'<div class="bar"><i class="accent" style="width:{w:.3%}"></i></div>',
             f'{w:.2%}', _e(k)) for k, w in sorted(weights.items(), key=lambda item: (-item[1], item[0]))]
    out = _table(("종목명", "비중 분포", "비중", "식별자"), rows)
    if book["weights"] and book["pending"]:
        nxt = book["pending"]
        out += _details(f'{nxt["signal"]} 판단 · 다음 조정안', _table(("종목명", "목표 비중"),
                        [(_e(nxt["names"][k]), f"{w:.2%}") for k, w in nxt["weights"].items()]))
    cap = d["review"]["capacity"]
    name = first["names"][info["bottleneck"]]
    out += (f'<p class="caption">첫 구성 근거　{first["basket"]} 공시 → {first["signal"]} 종가<br>'
            f'초기 편입 비용 {info["cost_bps"]:.1f}bp · 첫 구성에서 가장 오래 걸리는 종목은 {_e(name)}입니다. '
            f'거래대금이 절반이면 초기 조정에 최대 {info["stress_days"]:.2f}일이 필요합니다.</p>')
    if cap:
        out += (f'<p class="caption">거래대금 감소 시 하루 안에 조정 가능한 추정 규모 {money(cap)}. '
                '최근 20거래일 평균 거래대금의 10% 참여를 가정합니다. 실제 운용 한도는 별도 검토가 필요합니다.</p>')
    return _details(f'{title} · {count}개 기업 · 상위 3개 합계 {sum(sorted(weights.values())[-3:]):.1%}', out)


def _demand(d):
    a = d["demand"]
    last = a["scenarios"][-1]
    out = _section("12개월 후 순자산 가정", "저장한 가정" if d["cases"] else "예시")
    gap = a["target"] - last["base"]
    outcome = f'{money(gap)} 부족' if gap > 0 else '목표 도달'
    out += (f'<p><b>기본안 {money(last["base"])}</b> · 목표 {money(a["target"])} · '
            f'<b class="{"warn" if gap > 0 else "accent"}">{outcome}</b></p>'
            f'<p class="caption">초기 {money(a["seed"])} · 월 순유입 {money(a["monthly"])} · 가격 변동 없음<br>'
            '실제 수요는 판매 채널별로 확인해야 합니다.</p>')
    scenarios = _table(("기간", "하단", "기본", "상단", "필요 월 순유입"), [
        (f'{c["months"]}개월', _amount(c["low"]), f'<b class="accent">{_amount(c["base"])}</b>',
         _amount(c["high"]), _amount(c["required"])) for c in a["scenarios"]])
    scenarios += ('<p class="caption">월 순유입액을 절댓값의 50%만큼 줄이거나 늘렸습니다. '
                  '마지막 열은 기간별 목표 달성에 필요한 월 순유입액입니다.</p>')
    if a["aum"] and a["target"] > a["seed"]:
        ratio = (a["target"] - a["seed"]) / a["aum"]
        scenarios += f'<p class="caption">필요한 신규 자금은 기준 ETF 순자산의 {ratio:.2%}입니다.</p>'
    out += _details("3·6·12개월 수요 가정과 필요 자금 (억 원)", scenarios)
    peer = f'<p>{_e(a["date"])} 기준 순자산 {money(a["aum"])}</p>'
    if a["flow"] is not None:
        peer += (f'<p>{_e(a["flow_start"])} 이후 {a["flow_days"]}거래일 · 좌수 증감 추정 {a["delta_shares"]:+,}좌<br>'
                 f'기말 기준가로 환산한 증감액 {money(a["flow"])}</p>')
    peer += f'<p class="caption">{_e(a["note"])} 기준 ETF의 자금 변화를 신상품에 적용하지 않습니다.</p>'
    peer += _table(("상장 후", "월말 자료", "순자산 · 억 원"), [
        (f'{c["months"]}개월', _e(c["peer_date"] or c.get("peer_note", "확인 보류")),
         _amount(c["peer_aum"])) for c in a["scenarios"]])
    peer += (f'<a class="blue" target="_blank" rel="noreferrer" href="{_e(a["source"])}">ACE 상품 공시</a> · '
             f'<a class="blue" target="_blank" rel="noreferrer" href="{_e(a["report_url"])}">월간 보고서 목록</a>')
    out += _details(f'기준 ETF의 순자산과 좌수 · {_e(a["direction"])}', peer)
    if d["cases"]:
        out += _details("수요 가정 이력 (억 원)", _table(("저장일", "월 순유입", "목표 순자산", "12개월 기본안"),
            [(session(c["at"]), _amount(c["monthly"]), _amount(c["target"]),
              _amount(c["snapshot"]["demand"]["scenarios"][-1]["base"])) for c in reversed(d["cases"])]))
    return out


def render(d, theme, *, agent=False):
    status = "미등록" if not d["registered"] else "공동 검토" if d["review"]["status"] == "review" else "출시 판단 보류"
    out = ('<header class="titleline"><div><div class="kicker">모의 운용·출시 검토</div>'
           f'<h1>{_e(d["name"])}</h1><small>{_e(d["ticker"])} · {_e(d["style"])}</small></div>'
           f'<span class="tag warn">{status}</span></header>{_agent_notice(agent)}'
           f'<p class="caption">{label(d["rule"])}마다 조정</p>')
    if not d["registered"]:
        if d.get("error"):
            return _page(out + f'<div class="notice alert">{_e(d["error"])}</div>', theme)
        return _page(out + '<div class="notice">신상품 아이디어 → 모의 운용에서 이 ID로 <b>설계 등록</b>을 선택하세요.'
                     f'<br><code class="ref-id">{_e(d["ref"])}</code></div>', theme)
    r = d["review"]
    for issue in d["problems"]:
        out += f'<div class="notice alert">{_e(issue)}</div>'
    out += _section("등록 후 성과", f'{session(d["start"])} 등록 · 시세 {_e(d["basis"])} 기준') + _performance(d)
    if d["style"] == "액티브":
        out += '<p class="caption">가설을 규칙으로 옮긴 모의 결과입니다. 실제 운용 판단은 별도로 확인하세요.</p>'
    out += (f'<div class="notice{" alert" if r["stress"] > 1 else ""}">거래대금이 절반이면 비중 조정에 '
            f'<b>최대 {r["stress"]:.2f}일</b>이 걸립니다.</div>')
    out += _portfolio(d)
    out += _demand(d)
    checks = [item for item in r["checks"] if item not in d["problems"] and item not in (
        "등록 후 관측한 수익률이 없습니다.", "거래대금이 절반이면 하루 안에 비중 조정이 어렵습니다.")]
    if checks:
        out += _section("출시 전 확인 사항", "검토 대기")
        out += "".join(f'<div class="rule">{_e(item)}</div>' for item in checks)
    if r["forecasts"]:
        out += _details("출시 이력에 따른 전망 (억 원)", _table(("출시 시점", "기간", "순유입", "순자산", "도달 확률"), [
            ("지금" if s["months"] == 0 else f'{s["months"]}개월 뒤', f"{h}개월",
             _amount(f["net_flow"]), _amount(f["aum"]),
             "보류" if f["target_probability"] is None else f'{f["target_probability"]:.1%}')
            for s in r["forecasts"] for h, f in s["forecasts"].items()]))
    if r["timing"]:
        out += f'<p>검토 후보 {_e(r["timing"])} · {_e(r["reason"])}</p>'
    replay = d["replay"]
    method = (f'<p>{_e(d["origin"])} · <code class="ref-id">{_e(d["ref"])}</code></p>'
              f'<p>등록 시각 {_e(d["start"])} · 최신 시세 {_e(d["latest"])} · 반영한 자료 {_e(d["market"])}</p>'
              '<p>거래비용은 거래금액의 10bp입니다. '
              '해외 주식은 한국·미국 거래일과 ECB 환율 공통일에 원화로 평가합니다. '
              '최초 비중과 조정안은 고정한 날 이후의 종가부터 적용합니다.</p>')
    if replay and "net" in replay:
        method += (f'<p>등록 전 계산 점검 · {replay["signal"]} 판단 → {replay["start"]} 종가 편입 → {replay["end"]} 평가. '
                   f'비용 전 {replay["gross"]:+.2f}% · 비용 후 {replay["net"]:+.2f}%. '
                   '기존 설정 바스켓 표본을 사후 재현한 하루입니다. 등록 후 성과에서 제외했습니다.</p>')
    out += _details("설계 근거와 등록 전 계산 점검", method)
    out += (f'<p class="caption">모의 운용 ID　<code class="ref-id">{_e(d["id"])}</code>'
            '<br>신상품 아이디어 → 모의 운용에서 저장한 뒤 새로고침하세요.</p>')
    return _page(out, theme)
