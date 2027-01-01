"""Script-free Korean research screens with distinct decision and recording times."""
from datetime import timedelta, timezone

from . import fund_render, rebalance_render
from .analysis import instant
from .fund_render import _bp, _pct, _strategy
from .history_render import (
    _details,
    _e,
    _line,
    _n,
    _page,
    _section,
)
from .research_desk import PHASES

_KST = timezone(timedelta(hours=9))
_VERDICTS = {"checked": "확인", "revise": "수정 요청", "unresolved": "미해결"}
_CSS = """<style>
.tf{max-width:1720px;margin:auto}
.tf .card{margin-top:14px;border:1px solid var(--line);border-radius:8px}
.tf .card>header{padding:14px 16px;background:var(--panel);border-radius:8px 8px 0 0}
.tf .card>header h3{font-size:16px;line-height:1.55;margin:6px 0}
.tf .inside{padding:0 16px}
.tf .inside>details:first-child{border-top:0;margin:0}
.tf .facts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:13px 26px}
.tf .facts b{display:block;color:var(--quiet);font-size:12px;margin-bottom:4px}
.tf .prose{white-space:pre-wrap;line-height:1.72}
.tf .entry{border-left:2px solid var(--blue);padding:0 14px;margin:6px 0 16px}
.tf .entry.result{border-color:var(--accent)}
.tf .figures{display:flex;gap:10px 18px;flex-wrap:wrap;margin-top:9px}
.tf .figures b{font-weight:650;margin-left:5px}
.tf .outline{color:var(--quiet);font-size:12px;margin:6px 0}
.tf .run{padding:11px 0;line-height:1.8}
.tf .wrap{max-width:100%}
@media(max-width:900px){.tf .facts{grid-template-columns:1fr}}
</style>"""


def _stamp(value):
    return instant(value).astimezone(_KST).strftime("%Y-%m-%d %H:%M KST")


def _kind(s):
    if s["data_kind"] == "synthetic":
        return "모의 리밸런싱"
    if s.get("scope") == "public":
        return "공개 자료 · 과거 시점"
    return "운용 자료 · 과거 시점"


def _source_notices(d):
    out = ""
    if d.get("stale"):
        out += '<div class="notice alert" role="alert">최근 갱신 실패 · 이전에 검증한 자료를 표시합니다.</div>'
    if d.get("pinned"):
        out += '<div class="notice">리밸런싱 검토에 사용한 이전 공시 자료입니다.</div>'
    return out


def _header(d, label):
    s = d.get("summary")
    details = _e(d["fund_id"])
    if s:
        details += f' · {_strategy(s)} · {_e(s["benchmark_id"])} · {_e(s["currency"])}'
    status = (f'<b class="tag blue">{_kind(s)}　·　{PHASES[s["stage"]]}</b>'
              f'<small>분석 기준　{_stamp(s["as_of"])}</small>' if s else
              '<small>전체 단계 · 최근 판단순</small>')
    head = (f'<header class="titleline"><div><div class="kicker">{label}</div>'
            f'<h1>{_e(d["fund_name"])}</h1><small>{details}</small></div><aside>{status}</aside></header>')
    return head + _source_notices(d)


def _evidence(d):
    if d["stage"] == "monitor":
        out = _source_notices(d) + rebalance_render._evidence(d["event"])
        fund = d["fund"]
        scope = "공개 자료" if fund["scope"] == "public" else "운용 자료 대조"
        out += _section("상품 분석", f'{scope} · 검토 대기 · 조회 기준 {fund_render._stamp(fund["as_of"])}')
        out += _details("보유 내역 · 지수와 설정 바스켓", fund_render._positions(fund, header=False))
        out += _details("기준가격과 성과 대조", fund_render._nav(d["nav"], {"window": "60"}, header=False))
        return out
    view = d["view"]
    out = rebalance_render._weights(view)
    out += rebalance_render._trade(view, header=False)
    return out + rebalance_render._review(view)


def _figures(s):
    pairs = []
    if "nav" in s:
        pairs += [("NAV (원)", _n(s["nav"])), ("종가 괴리율", _bp(s["premium_bp"]))]
    else:
        if s["index_turnover"] is not None:
            pairs.append(("지수 회전율", _pct(s["index_turnover"])))
        pairs.append(("액티브 셰어", _pct(s["active_share"])))
        if s["strategy"] == "active":
            pairs.append(("운용안 회전율", _pct(s["target_turnover"])))
    if "fill_pct" in s:
        pairs += [("체결률", _n(s["fill_pct"]) + "%" if s["fill_pct"] is not None else "—"),
                  ("체결 비용", _bp(s["cost_bp"]))]
    if "difference_bp" in s:
        passive = s["strategy"] == "passive"
        pairs += [("추적 차이" if passive else "초과수익률", _bp(s["difference_bp"])),
                  ("연율 추적오차" if passive else "연율 액티브 위험", _bp(s["risk_bp"]))]
    if s.get("unresolved"):
        pairs.append(("장부 대조", '<span class="warn">보류</span>'))
    return '<div class="figures">' + "".join(f'<span><small>{k}</small><b>{v}</b></span>' for k, v in pairs) + "</div>"


def _trace(s, refs):
    out = (f'<div class="run">사례　<code>{_e(s["case_id"])}</code>　·　실행　<code>{_e(s["run_id"])}</code>'
           f'<br>비교지수　{_e(s["benchmark_id"])}　·　{_e(s["currency"])}　·　계산 버전　{_e(s["version"])}'
           f'<br>입력 SHA-256　<code>{_e(s["input_sha256"])}</code></div>')
    if s.get("start_at"):
        out += f'<p>성과 구간　{_stamp(s["start_at"])} ~ {_stamp(s["end_at"])}　·　{_e(s["basis"])}</p>'
    if refs:
        out += '<div class="figures">' + "".join(f'<code class="ref-id">{_e(k)}</code>' for k in refs) + "</div>"
    return out


def _facts(row):
    return '<div class="facts">' + "".join(
        f'<div><b>{title}</b><p class="prose">{_e(row[k])}</p></div>' for title, k in (
            ("확인한 사실", "finding"), ("판단 근거와 가설", "hypothesis"), ("반대 근거", "counterargument"),
            ("재검토 조건과 다음 확인 사항", "next_check"))) + "</div>"


def _card(d, *, expanded=False):
    s = d["snapshot"]
    verdict = _VERDICTS[d["reviews"][-1]["verdict"]] if d["reviews"] else "검토 대기"
    color = "accent" if verdict == _VERDICTS["checked"] else "warn"
    out = (f'<article class="card"><header><div class="flex"><b>{_kind(s)} · {PHASES[s["stage"]]}</b>'
           f'<span class="{color}">{verdict} · 결과 {len(d["outcomes"])}건</span></div>'
           f'<h3 class="prose">{_e(d["choice"])}</h3><div class="flex"><small>{_e(d["owner"])} · '
           f'분석 기준 {_stamp(s["as_of"])} · 기록 {_stamp(d["recorded_at"])}</small>'
           f'<code class="ref-id">{_e(d["id"])}</code></div></header><div class="inside">')
    refs = _trace(s, d["source_refs"])
    for r in d["resources"]:
        refs += _line(_e(r["title"]), _e(r["version"]) + '　·　' + _e(r["id"]))
    out += _details("가설과 반론, 재검토 조건", _facts(d) + _figures(s)
                    + _details("판단 당시 근거와 자료 버전", refs), expanded=expanded)
    for item in sorted(d["reviews"] + d["outcomes"], key=lambda r: instant(r["recorded_at"])):
        review = "verdict" in item
        title = "독립 검토 · " + _VERDICTS[item["verdict"]] if review else "사후 결과"
        row = item["snapshot"]
        kind = "entry" if review else "entry result"
        out += (f'<section class="{kind}"><div class="flex"><b>{title}　·　{_e(item["owner"])}</b>'
                f'<small>{PHASES[row["stage"]]}　·　분석 기준 {_stamp(row["as_of"])}　·　'
                f'기록 {_stamp(item["recorded_at"])}</small></div><p class="prose">{_e(item["comment"])}</p>')
        proof = _trace(row, item.get("source_refs")) + _e(item["id"])
        if not review:
            proof = _figures(row) + proof
        out += _details("검토 근거" if review else "계산 결과와 근거", proof) + "</section>"
    return out + "</div></article>"


def _records(d, slug):
    archive = slug == "history"
    out = _header(d, {"history": "판단 이력", "decision": "운용 판단", "followup": "독립 검토와 사후 결과"}[slug])
    rows = d["decisions"]
    if archive:
        if not rows:
            filtered = any(v for k, v in d["filters"].items() if k != "status" or v != "all")
            message = ("검색 결과가 없습니다. 검색어나 후속 상태, 기록 마감을 확인하세요." if filtered else
                       "아직 기록한 판단이 없습니다. 판단 기록에서 첫 판단을 남기세요.")
            return out + f'<div class="empty">{message}</div>'
        out += _section(f"판단 {len(rows)}건",
                        f'검토 대기 {sum(not r["reviews"] for r in rows)}건 · '
                        f'독립 검토 {sum(len(r["reviews"]) for r in rows)}건 · '
                        f'결과가 있는 판단 {sum(bool(r["outcomes"]) for r in rows)}건')
    else:
        s = d["summary"]
        desc = d["question"] or ("유효 지수와의 차이를 설명할 수 있나요?" if s["strategy"] == "passive"
                                  else "비교지수와 다른 비중을 택한 가설을 어떤 근거로 검증할 수 있나요?")
        out += _section(_e(desc)) + _figures(s)
        if slug == "decision":
            hint = "<b>판단 추가</b>에서 ETF와 검토 단계를 확인하세요. 근거 ID를 비우면 이 단계의 입력 전체를 인용합니다."
        else:
            hint = "<b>독립 검토</b>나 <b>결과 추가</b>에서 원래 판단 ID를 확인하세요. 판단을 작성한 사람은 독립 검토를 할 수 없습니다."
        out += f'<div class="notice">{hint}</div>'
        if d["notes"] and slug == "decision":
            memos = "".join(f'<p class="outline">{_e(n["owner"])} · {_stamp(n["recorded_at"])} · {_e(n["id"])}</p>'
                            + _facts(n) for n in d["notes"])
            out += _details("원본 운용 메모", memos)
        trace = _trace(s, d["refs"])
        for r in d.get("resources", []):
            trace += _line(_e(r["title"]), _e(r["version"]) + "　·　" + _e(r["id"]))
        out += _details("인용할 근거 ID와 자료 목록", trace)
        if not rows:
            return out + '<div class="empty">이 단계까지 기록한 판단이 없습니다.</div>'
        out += _section(f"이 단계까지의 판단 {len(rows)}건")
    for i, row in enumerate(reversed(rows)):
        out += _card(row, expanded=i == 0 and slug != "followup")
    return out


def render(slug, data, theme="dark"):
    if slug == "evidence":
        out = _evidence(data)
    else:
        out = _records(data, slug)
    return _page(_CSS + out, theme)
