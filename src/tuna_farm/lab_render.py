"""Static, escaped FINOS views of the experiment ledger. No browser-side model or script."""
from collections import Counter, defaultdict
from html import escape

from .finos_render import _STYLE, _chart, _stamp
from .lab import live_rows, research, summary
from .lab_log import encode

_STATUS = {"scored": "계산 완료", "rejected": "탈락", "failed": "실패", "pending": "대기",
           "retired": "검증 중단", "recalculated": "통계 재산출",
           "started": "실행 시작", "proposed": "방법론 등록", "registered": "아이디어 등록",
           "freeze": "방법론 고정", "statistics": "통계 저장", "oos": "표본 외 검증",
           "forward": "모의 운용", "assessment": "출시 검토", "outcome": "출시 후 대조",
           "review": "독립 검토", "design_failed": "설계 실패", "oos_failed": "표본 외 검증 실패",
           "forward_failed": "모의 운용 실패", "assess_failed": "출시 검토 실패",
           "outcome_failed": "대조 실패", "hold": "판단 보류", "watch": "관찰 유지"}
_CSS = """<style>
.tuna-farm-finos.lab{padding:14px 18px;line-height:1.55}
.lab h3 small{font-weight:400;padding-left:6px}
.lab .tile{border:1px solid var(--rule);background:transparent}
.lab .grid{grid-template-columns:repeat(auto-fit,minmax(130px,1fr))}
.lab .scroll{overflow:auto;max-height:65vh;margin:10px 0}
.lab th{top:0}.lab th:first-child,.lab td:first-child{left:0}
.lab .wrap{white-space:normal;min-width:255px;max-width:460px}
.lab details{margin:4px 0}.lab summary{font-size:13px}
.lab code{color:var(--dim);font:12px Consolas,monospace}
.lab .label{font-size:11px;letter-spacing:.07em;margin-right:7px}
.lab .trail{border-left:2px solid var(--rule);padding:2px 12px;margin:4px 0 10px}
.lab .line{padding:6px 0;border-bottom:1px solid var(--rule)}
.lab .head{display:flex;align-items:center;gap:16px;flex-wrap:wrap}
.lab .head h3{margin-right:auto}
.lab .badge{background:var(--panel);padding:3px 8px;border-radius:4px}
.lab .row{margin-top:14px;border-top:1px solid var(--rule);padding-top:10px}
.lab .focus{font-size:15px;color:var(--mint);font-weight:600}
.lab svg{height:125px}.lab .muted{margin-top:4px}
</style>"""


def e(value):
    return escape(str(value)) if value is not None else "—"


def num(value, fmt=".2f"):
    return format(value, fmt) if value is not None else "—"


def pct(value):
    return num(value, ".2%")


def table(headings, rows, wrap=False):
    head = "".join(f"<th>{title}</th>" for title in headings)
    body = []
    for row in rows:
        cells = "".join('<td class="' + ('wrap' if wrap and i == len(row)-1 else 'num' if i else '')
                        + '">' + e(value) + "</td>" for i, value in enumerate(row))
        body.append("<tr>" + cells + "</tr>")
    if not body:
        return '<small>선택 조건에 맞는 항목이 없습니다.</small>'
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def tiles(pairs):
    return '<div class="grid">' + "".join(
        f'<div class="tile"><small>{label}</small><h3>{e(value)}</h3></div>' for label, value in pairs) + "</div>"


def label(s):
    return f'<b>{e(s["idea"]["theme"])}</b> &nbsp; <code>{e(s["experiment_id"])}</code>'


def _ideas(s):
    idea = s["idea"]
    count = Counter(t["status"] for t in s["methods"].values())
    stage = ("검증 중단" if "retired" in s else "모의 운용" if s["forward"] else "표본 외 검증" if "oos" in s else
             "방법론 고정" if "freeze" in s else "방법론 검토")
    details = (("반론", idea["counterargument"]), ("다음 확인", idea["next_check"]),
               ("모지수 / 비교 ETF", idea["benchmark_id"] + " / " + idea["peer_id"]),
               ("비교 기준", idea["basis"] + " · " + idea["hedge_policy"]),
               ("가정", f'참여율 {pct(idea.get("participation",.1))} · 편도 {idea.get("cost_bps",10)} bp'),
               ("제약 근거", idea.get("limits_ref", "미입력")), ("제약 설정", encode(idea.get("limits", {}))),
               ("입력", idea["input_ref"]), ("기준 시각", idea["as_of"]),
               ("아이디어 / 비교군", idea["idea_id"]+" / "+idea["family_id"]),
               ("계산 버전", s["registration"]["version"]))
    reason = e(s.get("design_failed", {}).get("reason", ""))
    return (f'<div class="row"><div class="head"><h3>{label(s)}</h3><span class="badge">{stage}</span>'
            f'<small>{e(s["owner"])} · {e(idea["signal"])} · {idea["aum"]:,.0f} {e(idea["currency"])}</small></div>'
            f'<div>{e(idea["hypothesis"])}</div><div class="gold">{reason}</div><details><summary>'
            f'방법론 {len(s["methods"])}건　/　탈락 {count["rejected"]}　/　실패 {count["failed"]}　 ·　가정과 출처</summary>'
            + "".join(f'<div><small>{k}　</small>{e(v)}</div>' for k, v in details) + "</details></div>")


def _methods(s, status, stats=False):
    choice = s.get("freeze", {}).get("method_id")
    m = s["metrics"]
    rows = []
    for mid, t in s["methods"].items():
        if status != "all" and status != t["status"]:
            continue
        a = t["method"]
        r = t.get("summary", {})
        q = m["trials"].get(mid, {})
        fields = [mid, "고정" if mid == choice and "retired" not in s else _STATUS[t["status"]]]
        if stats:
            fields.extend([num(q.get("sharpe")), pct(q.get("psr")), pct(q.get("dsr")),
                           pct(q.get("dsr_small_n")), pct(q.get("dsr_independent")),
                           pct(r.get("net")), pct(r.get("benchmark")), pct(r.get("peer")), pct(r.get("simple")),
                           pct(r.get("max_drawdown")), q.get("min_trl"), num(q.get("skewness")), num(q.get("kurtosis")),
                           t.get("reason") or q.get("reason")])
        else:
            fields.extend([a.get("count"), {"rank": "순위", "equal": "동일"}.get(str(a.get("weighting"))),
                           a.get("cap"), a.get("buffer"), a.get("rebalance"), a.get("min_adv"),
                           pct(r.get("turnover")), num(r.get("cost_bps_sum")), num(r.get("days")),
                           num(r.get("stress_days")), num(t.get("capacity_aum"), ",.0f"), pct(r.get("max_issuer_weight")),
                           pct(r.get("max_sector_weight")), num(r.get("exposure")), t.get("reason")])
        rows.append(fields)
    rows.sort(key=lambda row: {"고정": 0, "실패": 1, "탈락": 2}.get(row[1], 3))
    titles = (["연 샤프", "PSR", "DSR", "소표본 참고", "독립 가정", "순수익률", "모지수", "비교 ETF", "동일가중",
               "최대 낙폭", "최소 관측 수", "왜도", "첨도", "사유"] if stats else
              ["종목 수", "가중", "상한(비율)", "버퍼", "주기", "최소 거래대금", "누적 회전율", "비용 합계(bp)",
               "소요일", "스트레스 일수", "유동성 한계 규모", "최대 발행사", "최대 업종", "평균 노출", "탈락·실패 사유"])
    return table(["방법론 ID", "결과"] + titles, rows, True)


def _robustness(s, status):
    m = s["metrics"]
    cscv = m.get("cscv") or {}
    wf = m.get("walk_forward") or {}
    scored = m["attempted"]-m["failed"]-m["pending"]
    subtitle = (f'<div class="muted">비교군 {e(m["family_id"])} · 계산 완료 {scored}건 중 탈락 {m["rejected"]}건 포함'
                f' · 아래 표는 선택한 실험의 방법론입니다.</div>')
    values = [("합산 시도", m["attempted"]), ("계산 실패", m["failed"]), ("미완료", m["pending"]),
              ("중복 제외 건수", scored-m["unique_scored"]), ("통계 비교군", m["unique_scored"]),
              ("유효 시행 수", num(m["n_effective"])),
              ("PBO", pct(m.get("pbo")))]
    extra = [("평균 상관", num(m.get("mean_correlation"))), ("관측 수", m.get("n_observations")),
             ("분할 수", cscv.get("splits")), ("분할 내 샤프", num(cscv.get("mean_is_sharpe"))),
             ("분할 외 샤프", num(cscv.get("mean_oos_sharpe"))), ("분할 외 손실", pct(cscv.get("oos_loss_rate"))),
             ("순차 검증 구간", wf.get("splits")), ("순차 검증 샤프", num(wf.get("mean_oos_sharpe"))),
             ("순차 검증 손실", pct(wf.get("oos_loss_rate")))]
    snap = ""
    if "freeze" in s:
        choice = s["freeze"]
        old = choice["metrics"]
        q = old["trials"].get(choice["method_id"], {})
        snap = (f'<div class="line">고정 당시 · {e(choice["method_id"])} · 비교군 {old["unique_scored"]}건 '
                f'· DSR {pct(q.get("dsr"))} · 소표본 참고 {pct(q.get("dsr_small_n"))} '
                f'· PBO {pct(old.get("pbo"))} · {e(old.get("version"))}</div>')
    return (subtitle + tiles(values) + f'<div class="gold">{e(m.get("reason",""))}</div>'
            '<details><summary>계산 기준과 학습 구간 내부 교차 검증</summary>'
            + tiles(extra) + f'<small>{e(m.get("assumptions"))} {e(wf.get("reason",""))} '
            f'최소 관측 수는 PSR 95% 가정입니다. {e(m.get("version"))}</small></details>' + snap + _methods(s, status, True))


def _design(s, status):
    rows = []
    for mid, trial in s["methods"].items():
        if status == "all" or status == trial["status"]:
            for pair in trial.get("alternatives", []):
                if status == "all" and pair["method_id"] < mid:
                    continue
                rows.append([mid, pair["method_id"], pair["rule"], num(100 * pair["net_delta"]),
                             num(pair["cost_delta_bps"]), num(pair["exposure_delta"])])
    return ('<details><summary>규칙 하나만 바꾼 비교 · 대안에서 기준을 뺀 변화</summary>'
            + table(["기준", "대안", "바꾼 규칙", "순수익률(%p)", "비용(bp)", "평균 노출"], rows)
            + '</details>' + _methods(s, status))


def _trials(s, status):
    rows = []
    for event in reversed(s["events"]):
        what = event["event"]
        if (status != "all" and what != status and not (status == "failed" and what.endswith("_failed"))
                and not (status == "rejected" and what == "retired")):
            continue
        note = event.get("reason") or event.get("decision", {}).get("reason") or event.get("finding")
        if what in ("statistics", "recalculated"):
            m = event["metrics"]
            note = f'{m.get("version")} · 산출 시점 비교군 {m["unique_scored"]} · {note or m.get("reason","")}'
        if what in ("oos", "forward"):
            note = f'{event["summary"]["to"]} · {event["summary"]["n"]}구간 · 위반 {len(event["violations"])}건'
        if what == "scored":
            note = "비용 차감 " + pct(event["summary"]["net"])
        if what == "registered":
            note = event["idea"]["input_ref"] + " · " + event["version"]
        rows.append([event["seq"], _STATUS.get(what, what), event.get("method_id"), event["actor"],
                     event["recorded_at"][:19].replace("T", " "), note])
    return table(["순번", "기록", "방법론 ID", "담당자", "기록 시각 (UTC)", "결과 및 근거"], rows, True)


def _forward(s):
    if "freeze" not in s:
        return "<small>방법론을 고정한 뒤 표본 외 검증을 시작합니다.</small>"
    frozen = s["freeze"]
    mid = frozen["method_id"]
    rowsets = [("학습", s["methods"][mid]["summary"])]
    if "oos" in s:
        rowsets.append(("표본 외", s["oos"]["summary"]))
    rows = live_rows(s)
    if rows:
        rowsets.append(("모의 운용", summary(rows)))
    body = f'<div>{e(mid)} · {e(frozen["reason"])}</div>'
    if "retired" in s:
        body += '<div class="gold">검증 중단 · ' + e(s["retired"]["reason"]) + '</div>'
    if s.get("oos", {}).get("reused"):
        body += '<div class="gold">기존 검증 기간과 중복 · ' + e(", ".join(s["oos"]["reused"])) + '</div>'
    body += table(["구간", "시작", "종료", "관측", "지수", "비용 차감", "모지수", "비교 ETF", "동일가중", "낙폭", "스트레스 일수"],
                  [[k, r["from"][:10], r["to"][:10], r["n"],
                    *(pct(r[key]) for key in ("gross", "net", "benchmark", "peer", "simple", "max_drawdown")),
                    num(r["stress_days"])] for k, r in rowsets])
    for record in ([s["oos"]] if "oos" in s else []) + s["forward"]:
        if record["violations"]:
            body += f'<div class="gold">제약 위반 {len(record["violations"])}건 · {e(record["violations"][0])}</div>'
    if rows:
        def per_period(r):
            return (1+r["net"]) ** (1/r["n"]) - 1

        gap = (per_period(rowsets[-1][1]) - per_period(rowsets[0][1])) * 10000
        body += f'<div class="muted">모의 운용 − 학습 · 구간당 기하평균 순수익률 차이 {gap:+.2f} bp</div>'
        paper = parent = 1
        points = []
        for r in rows:
            paper *= 1 + r["net"]
            parent *= 1 + r["benchmark"]
            points.append({"at": r["at"][:10], "fund_pct": 100*(paper-1), "benchmark_pct": 100*(parent-1)})
        body += _chart(points).replace("NAV", "모의 운용")
        body += "<details><summary>기간별 노출과 거래 여건</summary>" + table(
            ["종료", "지수", "비용 차감", "신호 노출", "노출 변화", "회전율", "비용(bp)", "소요일", "취약 종목", "출처"],
            [[r["at"][:10], pct(r["gross"]), pct(r["net"]), num(r["signal_exposure"]), num(r["signal_drift"]),
              pct(r["turnover"]), num(r["cost_bps"]), num(r["days"]), r["bottleneck"], r["source_ref"]]
             for r in reversed(rows)]) + "</details>"
    return body


def _launch(studies):
    groups = defaultdict(list)
    held = []
    for s in studies:
        record = s.get("assessment")
        if "retired" in s:
            continue
        if not s["forward"]:
            continue
        if not record or record["seq"] < s["forward"][-1]["seq"] or any(
                ev["event"] in ("forward_failed", "assess_failed") and ev["seq"] > record["seq"]
                for ev in s["events"]):
            held.append(f'<div class="line">{label(s)} · 최신 관측과 검토 기록 확인 필요</div>')
            continue
        d = record["decision"]
        key = (record["as_of"], d.get("cohort"), d["currency"], d.get("target_aum"),
               tuple(r["months"] for r in d["scenarios"]), record["history_digest"], d["model"])
        groups[key].append((s, d))
    html = ""
    for (as_of, cohort, currency, target, _, _, _), group in groups.items():
        html += (f'<div class="row"><header><b>{e(cohort)} · 목표 {num(target,",.0f")} {e(currency)}</b>'
                 f'<span>{_stamp(as_of)}</span></header>')
        group.sort(key=lambda pair: -(pair[1]["priority"] if pair[1]["priority"] is not None else -1))
        for s, d in group:
            p = d["portfolio"]
            chosen = next((r for r in d["scenarios"] if r["timing"] == d["timing"]), None)
            timing = chosen["launch_at"][:10] if chosen else "시점 보류"
            label_status = "출시 검토안" if d["status"] == "review" else _STATUS[d["status"]]
            html += (f'<div class="line"><div class="head"><h3>{label(s)}</h3>'
                     f'<span class="gold">{label_status} · {e(timing)}</span></div>'
                     f'모의 {p["observations"]}구간 · 순수익률 {pct(p["net_return"])} · '
                     f'모지수 대비 {num(100*p["excess_return"],"+.2f")}%p · '
                     f'12개월 목표 도달 추정 {pct(d["priority"])}<br>{e(d["reason"])}'
                     '<details><summary>시나리오별 추정과 검증 자료</summary>')
            rows = []
            for item in d["scenarios"]:
                for horizon in ("3", "6", "12"):
                    forecast = item["forecasts"][horizon]
                    v = d["validation"][horizon]
                    bounds = forecast.get("ranges", {}).get("target_probability")
                    interval = " – ".join(pct(x) for x in bounds) if bounds else None
                    rows.append([item["launch_at"][:10], horizon+"개월", v["available"], v["scored"],
                                 num(forecast["net_flow"], ",.0f"), num(forecast["aum"], ",.0f"),
                                 pct(forecast["target_probability"]), interval, pct(forecast["excess_return"]),
                                 pct(forecast["risk"]), pct(forecast["max_drawdown"])])
            html += table(["가정 출시일", "기간", "사례", "검증", "순유입", "AUM", "목표 도달", "확률 범위", "초과수익률",
                           "위험", "최대 낙폭"], rows)
            html += (f'<small>{e(s["assessment"]["history_ref"])} · {e(d["model"])} · '
                     f'검토 ID {e(s["assessment"]["request_id"])}</small></details></div>')
            if "outcome" in s:
                o = s["outcome"]
                html += (f'<div>출시 후 대조 · {e(o["run_id"])} · 검토 ID {e(o["assessment_id"])} · {e(o["finding"])}'
                         f'<br>반론 · {e(o["counterargument"])}　다음 확인 · {e(o["next_check"])}</div>')
        html += "</div>"
    return html + "".join(held) or "<p>모의 운용 중인 후보가 없습니다.</p>"


_HINTS = {
    "ideas": "아이디어 ID를 유지하고 조건이 바뀌면 새 실험 ID를 사용하세요.",
    "methods": "회전율은 최초 설정을 제외한 편도 합계입니다. 유동성 한계 규모는 매매 소요일 제약만 적용한 기준 통화 추정치입니다.",
    "robustness": "비용과 무위험수익률을 차감한 학습 성과입니다. 탈락한 결과도 포함하며 계산 실패는 별도로 집계합니다.",
    "trials": "등록부터 선택·탈락·실패까지 기록이 남습니다. 위의 결과 필터에서 실패 또는 탈락을 선택하세요.",
    "forward": "방법론 고정 후 미사용 구간과 모의 운용을 구분해 비교합니다. 실제 ETF 실적은 운용 탭에서 확인하세요.",
    "launch": "동일한 기준 시각·비교군·통화·목표·시나리오·이력 안에서만 우선순위를 비교합니다. 수치가 없는 항목은 판단 보류입니다.",
}


def render(path, kind, slug, params):
    studies = list(reversed(research(path, kind).values()))
    exp = params.get("experiment")
    if exp:
        studies = [s for s in studies if s["experiment_id"] == exp.strip()]
    status = params.get("status") or "all"
    if status not in ("all", "rejected", "failed", "scored"):
        raise ValueError("결과 필터가 올바르지 않습니다.")
    theme = "light" if params.get("theme") == "light" else "dark"
    source = {"synthetic": "합성 예시", "historical": "과거 재현", "live": "실자료 연구"}[kind]
    html = (f'<header><b>{source}　·　검토 대기</b><span>실험 {len(studies)}건</span></header>'
            f'<div class="muted">{_HINTS[slug]}</div>')
    if not studies:
        html += '<div class="empty">일치하는 실험이 없습니다. 지수 설계에서 새 실험을 등록하세요.</div>'
    elif slug == "launch":
        html += _launch(studies)
    elif slug == "ideas":
        html += "".join(_ideas(s) for s in studies)
    else:
        if slug == "forward":
            studies.sort(key=lambda s: not bool(s["forward"]))
        for i, s in enumerate(studies):
            fn = {"methods": _design, "robustness": _robustness, "trials": _trials, "forward": None}[slug]
            body = fn(s, status) if fn else _forward(s)
            opened = " open" if i == 0 or (slug == "forward" and s["forward"]) else ""
            html += (f'<details class="row"{opened}><summary>{label(s)}　·　{e(s["owner"])}　'
                     f'·　{len(s["methods"])}개 방법론</summary>{body}</details>')
    return ('<!doctype html><html lang="ko"><head><meta charset="utf-8"></head><body style="margin:0">'
            + _STYLE + _CSS + f'<section class="tuna-farm-finos {theme} lab">' + html + '</section></body></html>')
