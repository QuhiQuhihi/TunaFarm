"""Session-only timing research, shared by the FINOS and Explorer dashboards."""

from bisect import bisect_right
from datetime import date
import sqlite3

from . import development_workspace, periods, timing_basket, timing_chart, timing_data
from .history_render import _details, _e, _page, _section, _table

_PARAMS = {"theme", "idea_id", "version", "experiment_id", "timing_method",
           "timing_peer", "timing_date", "timing_symbol"}
_HEADINGS = ("3개월 전", "1개월 전", "현재", "1개월 후", "3개월 후", "6개월 후", "12개월 후")
_STATUS = {"observed": "과거 재현", "held": "보류", "scenario": "시나리오", "validated": "과거 검증 통과"}


def _inputs(desk, params):
    if (not development_workspace._team(desk) or params.keys() - _PARAMS
            or any(type(v) is not str or len(v) > 96 for v in params.values())
            or params.get("theme", "") not in ("", "light", "dark")):
        raise ValueError("팀 연구 화면과 분석 조건을 확인하세요.")
    p = {k: params.get(k, "").strip() for k in _PARAMS}
    p["timing_symbol"] = p["timing_symbol"] or "XLK"
    if p["timing_symbol"] not in timing_data.EQUITY:
        raise ValueError("지원하는 미국 비교 상품을 선택하세요.")
    return p


def _panel(p):
    panel = timing_data.load_panel()
    days = panel["dates"]
    cutoff = p["timing_date"] or days[-1]
    if date.fromisoformat(cutoff).isoformat() != cutoff or not days[0] <= cutoff <= days[-1]:
        raise ValueError("시세 범위 안에서 미국 기준일을 선택하세요.")
    end = bisect_right(days, cutoff)
    return panel, days[:end], {k: v[:end] for k, v in panel["prices"].items()}


def _basket(desk, p, panel, end, issues):
    if not p["idea_id"]:
        if p["version"] or p["experiment_id"] or p["timing_method"]:
            issues.append("아이디어와 일치하는 버전·실험을 선택하세요.")
        return {}
    try:
        item = timing_basket.read_basket(desk, p["idea_id"], p["version"], p["experiment_id"], p["timing_method"])
    except (ValueError, OSError, sqlite3.Error):
        issues.append("선택한 제안 버전, 실험과 방법론의 연결을 확인하세요.")
        return {}
    item["experiment_id"] = p["experiment_id"]
    item["idea_id"] = p["idea_id"]
    if item.get("theme_basket") and not p["experiment_id"]:
        from . import timing_theme
        try:
            replay = timing_theme.replay(panel, item["theme_basket"], end)
            item.update(replay)
        except (ValueError, OSError, sqlite3.Error, KeyError, TypeError):
            item["issues"].append("바스켓의 구성과 기준일을 확인하세요.")
    item["end"] = item["dates"][-1] if item["dates"] else None
    # Never carry a past observation into a newer market column, or backdate the trial.
    if item["dates"] and item["dates"][-1] != end:
        item["issues"].append(f'바스켓 종료일 {item["dates"][-1]}과 미국 기준일 {end}이 다릅니다. '
                              '같은 기준일을 선택해야 바스켓 전망을 비교할 수 있습니다.')
        item.update(levels=[], feasibility_history={}, feasibility="기준일 불일치")
    return item


def _calculate(desk, p):
    from . import timing_credit, timing_launch, timing_outlook
    panel, days, prices = _panel(p)
    symbol = p["timing_symbol"]
    issues = []
    requested = any(p[k] for k in ("idea_id", "version", "experiment_id", "timing_method"))
    basket = _basket(desk, p, panel, days[-1], issues)
    credit = timing_credit.series(panel, days[-1])
    if credit.pop("dates") != days:
        raise ValueError("신용 지표의 기준일을 확인하세요.")
    spreads = credit.pop("values")
    breadth = timing_outlook.breadth(prices, len(days))
    market = timing_outlook.analyze(days, prices["SPY"], breadth, spreads, market=True)
    sector = timing_outlook.analyze(days, prices[symbol], breadth, spreads)
    custom = None
    if basket.get("levels"):
        # Never shift a missing US market observation onto another basket session.
        indicator = dict(zip(days, zip(breadth, spreads, strict=True), strict=True))
        aligned = [indicator.get(d, ((None, None), None)) for d in basket["dates"]]
        custom = timing_outlook.analyze(basket["dates"], basket["levels"], *zip(*aligned))
    peer = {}
    if p["timing_peer"]:
        from . import timing_peer
        try:
            peer = timing_peer.read_peer(p["timing_peer"], [r["date"] for r in market["points"][:3]])
        except (ValueError, OSError, sqlite3.Error):
            issues.append("국내 경쟁 ETF의 코드, 시세와 구성 종목 자료를 확인하세요.")
    feasible = [basket.get("feasibility_history", {}).get(r["date"])
                for r in (custom or market)["points"][:3]]
    if basket.get("levels"):
        feasible[-1] = basket["feasibility"]
    launch = timing_launch.compare(days, prices, symbol, breadth, spreads, basket, requested=requested)
    if basket:
        basket = {k: v for k, v in basket.items() if k not in ("dates", "levels", "feasibility_history")}
    reports = [("시장 국면", market),
               ("섹터 국면" if symbol in timing_data.SECTORS else "지수 국면", sector),
               ("바스켓 국면", custom)]
    return dict(as_of=days[-1], latest=panel["dates"][-1], start=days[0], symbol=symbol, credit=credit,
                names={k: timing_data._NAMES[k] for k in timing_data.EQUITY},
                reports=reports, basket=basket, basket_requested=requested, launch=launch,
                feasible=feasible, peer=peer, issues=issues,
                headings=_HEADINGS, states=timing_outlook.STATES["trend"], axes=timing_outlook.STATES, labels=_STATUS, **{k: panel[k] for k in ("source", "snapshot", "coverage")},
                exclusions=panel["issues"])


def _pct(value):
    return "—" if value is None else f"{value:.1%}"


def _probability(value):
    return "&gt;99.9%" if value > .999 else "&lt;0.1%" if value < .001 else _pct(value)


def _num(value):
    return "—" if value is None else f"{value:.3f}"


def _range(point):
    bounds = point["range"]
    return ("—" if point["month"] <= 0 else "산출 보류") if not bounds else f"{bounds[0]:+.1%} ~ {bounds[1]:+.1%}"


def _dimensions(d):
    for i in (2, 0, 1):
        title, report = d["reports"][i]
        if report:
            yield title, "trend", report["points"]
            yield title.replace("국면", "변동성"), "vol", report["vol"]
    market = d["reports"][0][1]
    yield "상승 섹터 참여", "breadth", market["breadth"]
    yield "위험 선호 추정", "credit", market["credit"]


def _state(q):
    if not q["probs"]:
        return "—"
    if q["month"] <= 0 or q["rank"] is None:
        return _e(q["label"])
    return f'{_e(q["label"])} {_probability(max(q["probs"]))}'


def _report_rows(d):
    rows = [[title, *map(_state, points)] for title, _, points in _dimensions(d)]
    custom = d["reports"][2][1]
    target = custom if d["basket_requested"] else d["reports"][0][1]
    rows.append(["기대 수익률 범위", *([_range(q) for q in target["points"]] if target else ["—"] * 7)])
    flows = [("보류" if r["flow"] is None else f'{r["flow"]/1e8:+,.2f}억<br>{_e(r["date"])}')
             for r in d["peer"].get("points", [])]
    rows.append(["경쟁 상품 순유입 추정", *(flows or ["미선택"]*3), *(["—"]*4)])
    rows.append(["투자자 관심도", "미연결", *(["—"]*6)])
    rows.append(["운용 가능성", *[f'{_e(x)}<br>{_e(custom["points"][i]["date"])}' if x and custom else "—"
                              for i, x in enumerate(d["feasible"])], *(["—"]*4)])
    return rows


def _delay(months):
    return "지금" if months == 0 else f"{months}개월 후"


def _candidate(report):
    if report["best"] is not None:
        return _delay(report["best"])
    leaders = [_delay(row["delay"]) for row in report["rows"] if row["rank"] == 1]
    return " · ".join(leaders) + " 동률" if len(leaders) > 1 else "보류"


def _pp(value):
    return "—" if value is None else f"{value*100:+.2f}%p"


def _launch_table(launch, report):
    spans = {s["delay"]: f'{_e(s["start"])} ~ {_e(s["end"])}' for s in launch["dates"]}
    rows = []
    for r in report["rows"]:
        label = _delay(r["delay"])
        if r["rank"] == 1:
            label = f"<strong>{label}</strong>"
        rows.append([label, spans[r["delay"]], f'{r["gain"]:+.2%}', _pct(r["loss"]), f'{r["drawdown"]:.2%}',
                     _pp(r["excess"]), _pct(r["waiting"]), _pp(r["score"])])
    if not rows:
        return ""
    return _table(["출시 시점", "출시 후 6개월", "평균 수익률", "손실 비율", "평균 최대 낙폭",
                   "시장 대비", "대기 중 수익률", "수익률 − 낙폭"], rows)


def _launch_review(d):
    launch = d["launch"]
    focus, levels = launch["focus"], launch["levels"]
    report = levels[focus]
    sector = "섹터" if d["symbol"] in timing_data.SECTORS else "지수"
    labels = {"combined": "종합", "basket": "바스켓", "sector": sector, "market": "시장"}
    keys = ["combined", "basket"] if d["basket_requested"] else []
    if d["symbol"] != "SPY":
        keys.append("sector")
    keys.append("market")
    title = "출시 판단" if d["basket_requested"] else "출시 판단 · 시장 기준"
    out = f'<h1>{title} · {_candidate(report)}</h1>'
    out += (f'<p>{_e(d["as_of"])} · 미국 대형주 (SPY)'
            + (f' · {_e(d["names"][d["symbol"]])} ({_e(d["symbol"])})' if d["symbol"] != "SPY" else "")
            + ' · 과거 유사 국면 모의 비교</p>')
    if d["basket"]:
        out += _basket_info(d["basket"])
    if not report["rows"]:
        out += f'<p>{_e(report["reason"])}</p>'
    out += _launch_table(launch, report)
    checks = []
    for key in keys:
        item = levels[key]
        test = item["validation"]
        reason = item["reason"] if key != focus or report["rows"] else ""
        checks.append([labels[key], _candidate(item), f'{item["cases"]} / {item["blocks"]}',
                       f'{test["n"]} / {test["blocks"]}', _pp(test["edge"]), _e(reason)])
    out += _table(["국면 기준", "우선 후보", "사례 / 비중첩", "검증 / 비중첩", "즉시 출시 대비 점수 차이", "확인 사항"],
                  checks, prose=(5,))
    method = ('<p>18개월이 경과한 월별 사례 중 현재 국면과 비슷한 사례에 더 큰 비중을 두고, '
              '같은 출발점에서 각 시점에 출시한 뒤 6개월간의 성과를 비교합니다. '
              '평균 수익률에서 평균 최대 낙폭의 크기를 뺀 값이 높은 순서입니다. '
              '대기 중 수익률은 출시까지의 등락으로 점수에 포함하지 않습니다.</p>'
              '<p>검증에서는 각 과거 시점까지 결과를 확인한 사례로 시점을 골라 즉시 출시와 점수를 비교합니다. '
              '시장 대비 수익률은 미국 대형주(SPY)와 기준이 일치할 때만 표시합니다.</p>')
    if d["basket_requested"]:
        context = " · ".join(labels[k] for k in report["context"] if k in labels)
        if context:
            method += f"<p>종합은 {context} 국면을 함께 고려한 바스켓 성과 기준입니다.</p>"
        method += '<p>상품 수요와 목표 운용 규모에서의 비용·유동성은 별도 검토 대상입니다.</p>'
    out += _details("출시 시점 비교 기준", method)
    for key in keys:
        if key != focus and levels[key]["rows"]:
            out += _details(labels[key] + " 기준 출시 시점", _launch_table(launch, levels[key]))
    return out


def _evidence(d):
    out = _section("타이밍 분석", "상승 · 횡보 · 하락")
    out += ('<p>방향은 3개월 수익률과 변동성에 따른 횡보 폭(±3~10%)을 비교합니다. 변동성은 최근 1개월과 직전 12개월의 중앙값을 비교합니다. '
            '미국 11개 섹터 중 6개 이상 오르면 참여 우세로 분류합니다.</p>'
            f'<p>{_e(d["credit"]["label"])} · {_e(d["credit"]["source"])}<br>{_e(d["credit"]["faq"])}</p>'
            '<p>결과가 나온 월별 사례 중 기준일과 국면이 비슷한 시점에 가중치를 부여한 기간별 추정치입니다. '
            '실제 이후 국면과 비교한 브라이어 점수는 낮을수록 좋습니다.</p>')
    for title, key, points in _dimensions(d):
        cells = []
        for q in points[3:]:
            s = q["validation"]
            probabilities = " / ".join(_probability(x) for x in q["probs"]) if q["probs"] else "—"
            errors = " / ".join(_num(s.get(k)) for k in ("error", "baseline", "persistence"))
            cells.append((f'{q["month"]}개월 후', probabilities, str(q["pairs"]),
                          f'{s.get("n", 0)} / {s.get("independent", 0)}', errors, _e(q["reason"])))
        out += _details(title, _table(["기간", " / ".join(d["axes"][key]), "사례", "평가 / 비중첩",
                                       "오차 · 모형 / 빈도 / 지속", "검증 상태"], cells))
    out += _section("자료와 제외 내역", "미국 시세의 최초 공개 시각 미확인")
    c = d["coverage"]
    out += (f'<p>전체 자료판 {d["start"]} ~ {d["latest"]} · {c["sessions"]:,}거래일 중 기본 가격 검사 '
            f'{c["basic"]:,}일 · 식별 및 기업행사 확인 {c["strict"]:,}일 · 공통 일별 수익률 {c["returns"]:,}개</p>'
            f'<p>{_e(d["source"])}<br><code>{_e(d["snapshot"])}</code></p>')
    for issue in d["exclusions"]:
        out += f'<p>{_e(issue)}</p>'
    if peer := d["peer"]:
        out += _section("국내 경쟁 상품", _e(peer["name"]) + " · " + _e(peer["symbol"]))
        out += ('<p>직전 1개월 일별 상장좌수 변화에 당일 기준가를 곱한 합계입니다. 실제 설정·환매 내역과 차이가 날 수 있습니다. '
                'FunETF 자료는 요청일 기준이며 실제 보유 내역이나 신상품 수요를 뜻하지 않습니다.</p>')
        out += _table(["한국 관측일", "순유입 추정(원)", "구성 요청일", "자료 상태", "행 수", "확인 사항"],
                      [(_e(r["date"]), "보류" if r["flow"] is None else f'{r["flow"]:+,.0f}',
                        _e(r["requested"]), _e(r["status"]), _e(r["components"]), _e(r["reason"]))
                       for r in peer["points"]], prose=(5,))
        for line in [*peer["issues"], *peer["sources"]]:
            out += f'<p>{_e(line)}</p>'
    return out


def _basket_info(b):
    title = f'<h2>{_e(b["name"])} · {_e(b["version"])}차</h2>'
    tags = [b["experiment_id"], b["method_id"], b["stage"], b["basis"], b["currency"], b["hedge_policy"]]
    out = title + ("<p>" + " · ".join(_e(t) for t in tags if t) + "</p>" if any(tags) else "")
    saved = b.get("theme_basket")
    if not saved or b["experiment_id"]:
        return out + (f'<p>{_e(b["as_of"])}</p>' if b["as_of"] else "")
    members = {m["symbol"]: f'{m["name"]} ({m["symbol"]})' for m in saved["members"]}
    names = list(members.values())
    count = f'구성 {len(names)}종목'
    weighted = saved.get("method") in ("stock_pc1_weighted", "stock_pc1_quarterly")
    if weighted:
        weights = saved["weights"]
        names = [f"{n} {w:.2%}" for n, w in zip(names, weights, strict=True)]
        if 0 in weights:
            count = f'편입 {len(weights) - weights.count(0)}종목 · 후보 {len(weights)}종목'
    body = f'<p>{_e(", ".join(names))}</p>'
    if b.get("rebalance") in ("daily", "quarterly"):
        seeds = ", ".join(members.get(s, s) for s in saved["seeds"])
        window = periods.basket_label(saved["window"])
        body += f'<p>대표 종목 · {_e(seeds)}</p>'
        alternative = ""
        if weighted:
            share = sum(w for s, w in zip(members, weights, strict=True) if s in saved["seeds"])
            if saved["weighting"] == "optimized":
                alternative = f' · 동일비중 {saved["equal_te"]:.2%}'
            else:
                alternative = f' · 최적화 {saved["optimized_te"]:.2%}'
            request = (f' · 최적화 요청 {saved["seed_pct"]}%' if abs(share - saved["seed_pct"]/100) > 1e-8
                       else "")
            body += f'<p>대표 종목 비중 {share:.2%}{request}</p>'
        body += (f'<p>선정 시 연환산 추적오차 {saved["tracking_error"]:.2%}{alternative} · {window} · '
                 f'{_e(saved["start"])} ~ {_e(saved["as_of"])}</p>'
                 '<p>종목 간 상관을 구할 때만 미국 주식의 1요인을 제거했습니다. '
                 '추적오차는 대표 종목 동일비중 바스켓 대비 일별 수익률 차이의 표본 표준편차에 √252를 곱한 값입니다. '
                 '</p>')
    if b.get("start") and b.get("end"):
        body += f'<p>모의 구간 · {_e(b["start"])} ~ {_e(b["end"])} · 선정 종목 고정</p>'
    body += f'<p>아이디어 ID · {_e(b["idea_id"])}</p>'
    return out + _details(f'{count} · 선정일 {_e(saved["as_of"])}', body)


def _render(d, theme):
    out = _launch_review(d)
    out += _section("종합 전망", d["as_of"])
    out += _table(["분석 항목", *d["headings"]], _report_rows(d))
    for message in [*d["issues"], *d["basket"].get("issues", [])]:
        out += f'<p>{_e(message)}</p>'
    for title, report in (d["reports"][2], *d["reports"][:2]):
        if report and (svg := timing_chart.graph(report["history"])):
            out += _section(title, "상승 · 횡보 · 하락") + svg
    return _page(out + _evidence(d), theme)


def view(desk, params):
    try:
        p = _inputs(desk, params)
        data = _calculate(desk, p)
        return {"html": _render(data, p["theme"]), "overview": {"timing": data}}
    except ImportError as exc:
        if exc.name != "numpy":
            raise
        reason = "시장 타이밍 계산에는 NumPy가 필요합니다. README의 설치 절차를 확인하세요."
    except (ValueError, OSError, sqlite3.Error, ArithmeticError):
        reason = "delivery 폴더의 미국 시세 파일과 거래일 범위, 분석 대상을 확인하세요."
    return {"html": _page(f'<div class="notice alert" role="alert">조회 보류 · {reason}</div>', params.get("theme")),
            "overview": {"timing_error": reason}}
