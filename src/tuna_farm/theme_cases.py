"""Read-only desk views of versioned research. Presentation never writes a decision or starts a trial."""
import re
from pathlib import Path

from . import (
    idea_inbox,
    issuer_watch_view,
    proposal_score,
    theme_batch,
    theme_feed_view,
    theme_lab_view,
    theme_recovery_view,
)
from .history_render import _details, _e, _line, _page, _section, _table
from .workspace import load

_STAGES = {"strategy": "제안 메모", "validation": "대안과 관측 검증",
           "incubation": "모의 운용 가능 여부", "verdict": "평가표와 다음 확인"}
_KR = {"093320": "케이아이엔엑스", "018260": "삼성에스디에스", "064400": "LG씨엔에스",
       "SPY": "SPDR S&P 500 ETF", "ACWI": "아이셰어즈 MSCI 전세계 ETF"}
_FIELDS = (("market", "시장과 시점의 투자 논리"), ("investor", "투자자와 사용 목적"),
           ("assets", "기업과 기초자산"), ("difference", "기존 상품과 개선점"),
           ("construction", "ETF 구성 원리"))
_STYLE = """<style>.tf .themebox{border:1px solid var(--line);background:var(--panel);
border-radius:9px;padding:16px;margin:12px 0}.tf .themebox p{margin:6px 0}
.tf .case-code{user-select:all;color:var(--accent);white-space:nowrap}
.tf .themebox h3{font-size:16px;margin:0 0 6px}.tf .themebox .scroll td{white-space:normal;min-width:85px}
.tf .themebox td:first-child{min-width:122px}.tf .themebox small{color:var(--quiet)}
.tf .source-url{user-select:all;word-break:break-all}</style>"""


def _batch(desk):
    if getattr(desk, "personal", True) or not getattr(desk, "team_home", None):
        return None
    root = Path(desk.team_home).resolve() / "theme-review"
    if root.is_symlink() or root.is_junction():
        raise ValueError("연구 폴더를 확인하세요.")
    pointer = idea_inbox._private_path(root / "current")
    if not pointer.exists():
        return None
    key = pointer.read_text(encoding="ascii")
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("검토본 ID를 확인하세요.")
    path = idea_inbox._private_path(root / (key + ".json"))
    result = theme_batch.verify(load(path.read_text(encoding="utf8")))
    if result["id"] != key:
        raise ValueError("검토본 원본이 바뀌었습니다.")
    return result


def _token(b, c):
    return c["code"] + "-" + b["id"][:8]


def draft(desk, ref):
    """Use only a current, unambiguous source revision on an explicit draft save."""
    b = _batch(desk)
    rows = [c for c in b["cases"] if _token(b, c) == ref] if b else []
    if len(rows) != 1:
        raise ValueError("현재 검토본의 전체 초안 번호를 확인하세요.")
    case = rows[0]
    src = case["source"]
    current = idea_inbox.select(desk.inbox_path, src["source_id"], src["version"])
    idea_inbox.select(desk.inbox_path, b["guide"]["source_id"], b["guide"]["version"])
    return {**current, "preview_ref": ref, "preview_version": b["id"]}, dict(case["proposal"])


def _guide(b):
    g = b["guide"]
    rows = [(name, f"{weight}점") for _, name, weight in proposal_score.CRITERIA]
    note = ('<p>제안 메모 → 검토자 선정 평가 → 결론을 바꿀 질문 검증 → 정식 절차 이관</p>'
            '<p>시장 변화와 투자자 필요, 편입 기업, 기존 상품 대비 개선점, 구성 원리를 한 장에 정리합니다.</p>'
            + _table(["평가 항목", "배점"], rows)
            + '<p>항목별 1~5점입니다. 배점 × 평점 ÷ 5를 합산한 뒤 반올림합니다. 독립 평가가 여럿이면 '
              '항목별 중앙값을 쓰고, 최고·최저가 2점 이상 벌어진 항목은 해석 차이를 기록합니다.</p>'
              '<p>시범 기준은 70점 이상 개발 우선 검토, 55~69점 짧은 확인, 55점 미만 보류·종료 검토입니다. '
              '점수와 다른 판단을 할 때는 이유와 동의자를 남깁니다. 5~10건 적용 후 결과와 경계값을 재검토합니다.</p>'
              '<p>제안자를 제외한 검토자가 같은 버전을 평가합니다. 검증할 질문에만 담당자와 공수를 정합니다. '
              '확인한 근거와 남은 쟁점을 신상품협의회에 전달하는 단계는 사람이 결정합니다.</p>'
            + _line("원본 수정", _e(g["edited_at"]))
            + f'<p class="source-url">{_e(g["url"])}</p>')
    return _details("팀 지침서 · " + _e(g["title"]) + "　/　평가 기준 펼치기", note)


def _short(c):
    if c["replay"]:
        return "팀 후보 관측"
    return "타사만 관측" if any(v["status"] == "ok" for v in c["observations"].values()) else "자료 보류"


def _score(c):
    reasons = {**c, "construction": c["construction"] + " " + c["shortfall"]}
    rows = []
    for (key, title, weight), value in zip(proposal_score.CRITERIA, c["ratings"], strict=True):
        rows.append((_e(title), f"{value}/5", f"{weight * value / 5:g}/{weight}", _e(reasons[key])))
    return (_section(f'예비 평가 {c["score"]}점 · {_e(c["band"])}', "작성 보조 · 독립 심사 전")
            + _table(["평가 항목", "평점", "배점 반영", "평가 근거와 한계"], rows)
            + '<p class="caption">제안의 설명과 근거에 대한 예비 의견입니다. 수익률 순위나 심의 결과로 사용하지 않습니다.</p>')


def _proof(b, c):
    source = c["source"]
    links = [source, *c["references"]]
    out = '<p>10월 당시의 팀 판단과 이후 시세를 나눠 읽으세요. 원문 안의 ‘현재’는 기록 시점입니다.</p>'
    for ref in links:
        out += f'<p><b>{_e(ref["title"])}</b>　{_e(ref["edited_at"])}<br><span class="source-url">{_e(ref["url"])}</span></p>'
    if c.get("identity_source"):
        out += ('<p>미국 공시 · 2026-11-16 · 모딘에서 모덱서스 솔루션스로 사명 변경, MOD 유지. '
                '사후 종목 대사에만 사용했습니다.</p>'
                f'<p class="source-url">{_e(c["identity_source"])}</p>')
    out += _line("원문 버전", _e(source["version"]))
    out += "<p>" + _e(source["summary"]).replace("\n", "<br>") + "</p>"
    if source["next"]:
        out += _line("원문 재검토 조건", _e(source["next"]))
    return _details("노션 원문과 당시 판단 · 출처 주소", out)


def _name(b, c, symbol):
    local = {**_KR, c["us"]: c["us_name"], c["kr"]: c["kr_name"]}
    item = b["instruments"].get(symbol, {})
    label = local.get(symbol) or item.get("name", symbol)
    return f'{_e(label)} <small>{_e(symbol)}</small>'


def _members(b, c, obs, title):
    rows = []
    for m in sorted(obs["members"], key=lambda x: -x["return_pct"]):
        rows.append((_name(b, c, m["symbol"]), f'{m["return_pct"]:+.2f}%',
                     f'{m["contribution_pp"]:+.2f}%p', f'{m["end_weight_pct"]:.2f}%'))
    return _details(title, _table(["발행 종목", "등락률", "평균 기여", "기말 비중"], rows)
                    + f'<p>기말 상위 3개 {obs["top3_pct"]:.2f}% · 반올림 전 기여 잔차 {obs["residual_pp"]:+.8f}%p</p>')


def _analysis(b, c):
    o = c["observations"]
    core = o.get("owns")
    if not core or core["status"] != "ok":
        if o:
            return ("타사 ETF의 가격 변화입니다. 편입 원장이 없는 팀 후보의 성과로 바꿔 해석할 수 없습니다. "
                    + _e(c["contrary"]))
        return _e(c["shortfall"]) + " 자료가 부족해 수익률 계산을 보류했습니다."
    delta = theme_batch._delta(core, o.get("excluded"))
    if delta is not None:
        return (f'편입 후보와 제외한 좌석형 소프트웨어의 평균 차이는 {delta:+.2f}%p입니다. '
                '이 구간의 주가만으로 에이전트 매출 증가나 유료 좌석의 잠식 여부를 판단할 수 없습니다.')
    best = max(core["members"], key=lambda m: m["contribution_pp"])
    rest = [r["return_pct"] for r in core["members"] if r is not best]
    if not rest:
        return _e(c["contrary"])
    return (f'기여가 가장 큰 {_name(b, c, best["symbol"])}의 기여는 {best["contribution_pp"]:+.2f}%p입니다. '
            f'나머지 {len(rest)}개의 평균은 {sum(rest) / len(rest):+.2f}%입니다. '
            '단일 기업이 결과를 얼마나 바꾸는지 확인한 사후 비교입니다.')


def _observations(b, c):
    out = _section("팀 기록 이후 실제 시세", f'{b["start"]} ~ {b["as_of"]} · 현지 종가')
    captions = {"owns": "팀 후보 · 미국 상장분", "excluded": "팀 제외군 · 좌석형 소프트웨어"}
    for currency, title in (("USD", "미국 · USD"), ("KRW", "한국 · KRW")):
        rows = []
        for k, result in c["observations"].items():
            if result["status"] != "ok" or result["currency"] != currency:
                continue
            if k in captions:
                label = f'{captions[k]} {len(result["members"])}개'
            else:
                label = _name(b, c, result["members"][0]["symbol"])
            rows.append((label, result["periods"] + 1, f'{result["return_pct"]:+.2f}%',
                         f'{result["max_drawdown_pct"]:.2f}%'))
        if rows:
            out += _section(title) + _table(["관찰 대상", "종가 수", "수정종가 변화", "최대 낙폭"], rows)
    for k, result in c["observations"].items():
        if result["status"] != "ok":
            out += '<p class="notice alert">계산 보류 · ' + _e(" / ".join(result["diagnostics"][:2])) + '</p>'
        elif k in captions:
            out += _members(b, c, result, captions[k] + " · 개별 등락과 기여도")
    out += f'<p class="notice">{_analysis(b, c)}</p>'
    if c["observations"]:
        out += ('<p class="caption">팀 기록 다음 공통 거래일인 10월 15일부터 12월 24일까지의 현지 통화 관찰입니다. '
                '종목별 수정종가를 첫날 값으로 나눠 비교합니다. 여러 종목의 경우 팀 메모의 동일가중 비교에 따라 '
                '시작 비중을 똑같이 두고 중간 재조정 없이 평균을 계산했습니다. '
                '분배금과 분할을 별도로 중복 적용하지 않습니다. 최대 낙폭은 일별 직전 고점 대비 최대 하락률입니다.</p>'
                '<p class="caption">매매비용과 환율을 가정하지 않았습니다. 통화 간 수익률 비교와 원안의 가중 성과, '
                '등록 이후 모의 수익률은 산출하지 않았습니다. 본 관찰은 사후 비교이며 미사용 구간 검증으로 세지 않습니다.</p>')
        m = b["market"]
        items = []
        for code in theme_batch._symbols(c):
            r = b["instruments"].get(code)
            if r:
                items.append((_name(b, c, code), _e(r["identifier"]), r["listing_id"], _e(r["provider"] or "—")))
        out += _details("상장 식별자와 검증 버전", _table(["이름", "식별자", "상장 ID", "ETF 운용사"], items)
                        + _line("시세 버전", _e(m["snapshot_id"])) + _line("검증", _e(m["audit_id"]) + " · " + _e(m["audit_status"]))
                        + _line("로컬 최초 확인", _e(m["first_seen_at"]))
                        + '<p>전체 자료는 검토 중입니다. 개별 공표 시각은 확인되지 않아 당시 매매 가능성을 추론하지 않습니다.</p>')
    return out


def _sections(b, c):
    strategy = _section(_e(c["name"]), "제안 검토용 · 원안 및 조사 의견")
    for i, (key, label) in enumerate(_FIELDS, 1):
        strategy += f'<h3>{i}. {label}</h3><p>{_e(c[key])}</p>'
    strategy += _line("반례", _e(c["contrary"])) + _line("사업성", _e(c["demand"])) + _proof(b, c)
    validation = _observations(b, c) + _line("추가로 필요한 원본", _e(c["shortfall"])) + _proof(b, c)
    incubation = (_section("등록 보류", "등록 후 관측 없음")
                  + _line("이 후보에서 먼저 해소할 사항", _e(c["shortfall"]))
                  + _line("등록 전 확인", _e(c["issue"]))
                  + '<p>제안 버전과 당시 종목군, 실제 적용할 비중·재편 규칙, 비용·유동성 근거가 필요합니다. '
                    '분석가가 자료를 확인한 뒤 실험을 등록하고 방법론을 고정해야 합니다. 이후 적격 종가부터 모의 결과를 기록합니다.</p>'
                  + _line("사후 관찰 범위", _e(c["headline"])) + _proof(b, c))
    verdict = (_section("검토 제안 · " + _e(c["action"]), "협의회 이관 전")
               + _line("결론을 바꿀 질문", _e(c["issue"])) + _line("투자성", _analysis(b, c))
               + _line("사업성", _e(c["demand"])) + _line("반론", _e(c["contrary"]))
               + _line("미확인", _e(c["shortfall"])) + _line("다음 확인", _e(c["next"]))
               + _line("담당 제안", _e(c["owner"]) + " · 실제 배정과 공수 미정")
               + _score(c) + _proof(b, c))
    return {"strategy": strategy, "validation": validation, "incubation": incubation, "verdict": verdict}


def overview(desk, slug):
    b = _batch(desk)
    if not b:
        return theme_lab_view.render(desk, b)
    cases = b["cases"]
    out = _STYLE + '<div class="themebox">'
    observed = sum(bool(c["replay"]) for c in cases)
    peers = sum(_short(c) == "타사만 관측" for c in cases)
    out += _section(f'팀 테마 {len(cases)}건 · 검토 초안', f'시세 기준 {b["as_of"]}')
    out += (f'<p>팀 후보 종목 관측 {observed}건　·　타사만 관측 {peers}건　·　자료 보류 {len(cases)-observed-peers}건</p>'
            '<p>상단에 <b>T01</b>처럼 테마 번호를 입력하세요. 버전과 실험 ID는 비우세요. '
            '각 탭에서 같은 후보를 이어서 봅니다. 아래 행을 펼치면 선택을 바꾸지 않고 내용을 볼 수 있습니다.</p>')
    out += theme_lab_view.render(desk, b)
    out += issuer_watch_view.render(desk, b) + theme_recovery_view.render(desk, b) + theme_feed_view.render(desk, b) + _guide(b)
    for c in sorted(cases, key=lambda x: -x["score"]):
        if slug == "validation":
            info = c["headline"]
        elif slug == "incubation":
            info = "등록 보류 · " + c["shortfall"]
        elif slug == "verdict":
            info = f'{c["score"]}점 · {c["action"]}'
        else:
            info = f'{c["gate"]} · {c["status"]} · {_short(c)}'
        section = _sections(b, c)[slug if slug in _STAGES else "strategy"]
        out += _details(f'<b>{c["code"]}　{_e(c["title"])}</b>　{_e(info)}',
                        _line("내 제안으로 저장할 초안 번호", f'<code class="case-code">{_token(b, c)}</code>') + section)
    return out + "</div>"


def selected(desk, slug, params):
    key = str(params.get("idea_id", "")).strip().upper()
    if not re.fullmatch("T[0-9]{2}|N[0-9A-F]{10}", key):
        return None
    b = _batch(desk)
    cases = [c for c in b["cases"] if c["code"] == key] if b else []
    theme = params.get("theme")
    if key.startswith("N") and not params.get("experiment_id") and not params.get("version"):
        panel = theme_lab_view.render(desk, b, key)
        return _page(panel, theme) if panel else None
    if not cases or params.get("experiment_id") or params.get("version"):
        return _page('<p class="notice alert">테마 번호를 확인하고 제안 버전과 실험 ID를 비우세요.</p>', theme)
    c = cases[0]
    out = (_STYLE + '<div class="themebox">' + _section(f'{key}　{_e(c["title"])}', f'{c["gate"]} · 노션 {_e(c["status"])}')
           + theme_lab_view.render(desk, b, key)
           + _line("기존 검토 제안", _e(c["action"]) + " · " + _e(c["issue"]))
           + _line("사후 관찰", _e(c["headline"])) + issuer_watch_view.render(desk, b, c)
           + theme_recovery_view.render(desk, b, c)
           + theme_feed_view.render(desk, b, c) + _guide(b))
    parts = _sections(b, c)
    if slug == "inbox":
        out += "".join(_details(label, parts[k], expanded=k == "strategy") for k, label in _STAGES.items())
    else:
        out += parts[slug]
    out += (f'<p class="notice">초안 번호 <code class="case-code">{_token(b, c)}</code>　'
            '아이디어 작성의 자료 번호에 전체 번호를 넣고 직접 저장하면 제안서 항목을 가져옵니다. '
            '예비 점수와 관찰은 공식 판단이나 실험으로 등록되지 않습니다.</p></div>')
    return _page(out, theme)


def export(batch):
    from . import theme_report
    b = theme_batch.verify(batch)
    return theme_report.document(b, {c["code"]: _sections(b, c) for c in b["cases"]})
