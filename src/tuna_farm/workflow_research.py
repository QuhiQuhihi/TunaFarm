"""Private intake, versioned proposals and cross-desk research notes."""
import json
import sqlite3
from contextlib import closing
from datetime import timedelta, timezone

from . import decisions, external_peers, idea_inbox, lab_log, product_ideas
from . import development_workspace as development
from .analysis import identity, instant
from .history_finos import _field
from .history_render import _details, _e, _line, _page, _section, _table
from .research_desk import _history

_STYLE = """<style>
.tf .intake{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(340px,100%),1fr));gap:10px}
.tf .origin{display:flex;flex-direction:column;gap:7px;padding:14px 16px;border:1px solid var(--line);
background:var(--panel);border-radius:8px;overflow-wrap:anywhere}
.tf .origin h3{margin:0;font-size:15px;line-height:1.5}
.tf .origin div{display:flex;justify-content:space-between;gap:6px;align-items:center;flex-wrap:wrap}
.tf .origin summary,.tf .origin small{color:var(--quiet);font-size:12px}
.tf a{color:var(--blue);text-decoration:underline;text-underline-offset:3px}
.tf .origin code,.tf .noteid{user-select:all;font-weight:600;color:var(--accent)}
.tf .origin p{margin:0;white-space:pre-line}
.tf .origin footer{margin-top:auto;padding-top:6px;border-top:1px solid var(--line)}
.tf .origin footer a{font-size:12px}
.tf .origin .address{display:block;user-select:all;overflow-wrap:anywhere;word-break:break-all}
.tf .origin .flag{font-weight:600;color:var(--accent)}
.tf .note{padding:10px 0;border-bottom:1px solid var(--line)}
.tf .note p{white-space:pre-line}
</style>"""
_KST = timezone(timedelta(hours=9))
_NOTES = {"question": "비교 질문", "method": "근거와 방법 · 버전", "finding": "관찰과 해석",
          "challenge": "반례와 한계", "next_check": "다음 확인"}
_KINDS = {"theme": "테마 후보", "task": "리서치 작업"}


def _stamp(value):
    return instant(value).astimezone(_KST).strftime("%Y-%m-%d %H:%M KST")


def _ref(source):
    return "N-" + source["version"][:10]


def proposal_form():
    form = product_ideas.form()
    form["description"] = "자동 초안 번호로 새 제안을 저장할 때만 비운 항목에 초안 내용을 채웁니다. 직접 작성한 내용이 우선합니다."
    guidance = {"market": "지금 이 시장을 살펴볼 이유와 시점을 적으세요.",
                "investor_value": "어떤 투자자가 무엇을 위해 사용할지 적으세요. 저장에 필요한 항목입니다.",
                "assets": "투자 대상 기업과 기초자산의 근거를 적으세요.",
                "reference": "국내 경쟁 상품과 해외 참고 상품을 비교하세요. ACE 검토는 자사 브랜드 항목에 적으세요.",
                "rule": "편입 기준과 비중, 정기 변경 원칙을 적으세요."}
    form["inputParams"] = [
        _field("source_ref", "자동 초안 또는 노션 자료 번호 · 직접 제안은 비움",
               description="자동 초안의 전체 번호(T01-…) 또는 노션 카드의 N- 번호를 입력하세요."),
        _field("title", "아이디어 이름 · 비우면 자동 초안 또는 노션 제목 사용"),
        *[_field(k, label, description=guidance.get(k)) for k, label in development._OUTLINE.items()],
        _field("brand", "ACE 브랜드 적합성과 기존 상품과의 중복 · 선택"),
        *form["inputParams"][-2:],
    ]
    return form


def save_proposal(desk, owner, data):
    if not development._team(desk) or not isinstance(data, dict) or data.get("save_record") is not True:
        raise ValueError("아이디어 작성 양식을 확인하세요.")
    fields = dict(data)
    ref = product_ideas._text(fields.pop("source_ref", ""), 64, optional=True)
    source = None
    if ref.startswith("T"):
        from . import theme_cases
        if product_ideas._text(fields.get("idea_id", ""), 96, optional=True):
            raise ValueError("자동 초안은 새 제안으로만 저장할 수 있습니다. 기존 아이디어 ID를 비우세요.")
        source, prefill = theme_cases.draft(desk, ref)
        for key in ("title", *development._OUTLINE, "brand"):
            value = fields.get(key, "")
            if isinstance(value, str) and not value.strip() and key in prefill:
                fields[key] = prefill[key]
    elif ref:
        matches = [s for s in idea_inbox.read(desk.inbox_path) if _ref(s) == ref]
        if len(matches) != 1:
            raise ValueError("노션 자료가 갱신됐거나 번호가 일치하지 않습니다. 원문을 확인하고 새 번호를 사용하세요.")
        source = matches[0]
        if not fields.get("title"):
            fields["title"] = source["title"]
    private = {k: product_ideas._text(fields.pop(k, ""), 2048, optional=True) for k in ("market", "assets", "brand")}
    reference = product_ideas._text(fields.get("reference", ""), 2048, optional=True)
    if reference:
        development.check_reference(desk, reference)
    # The complete, checked citation and draft are a single append-only event.
    # Never depend on a second database transaction to reconstruct the original.
    return product_ideas.submit(desk.idea_path, owner, fields, source=source, **private)


def _card(row, refs):
    title = _e(row["title"])
    url = _e(row["url"])
    code = _ref(row)
    detail = _line("수정", _stamp(row["edited_at"])) + _line("가져온 시각", _stamp(row["captured_at"]))
    detail += f'<small>노션 원문 주소 · 클릭해 선택</small><span class="address">{url}</span>'
    if row["summary"]:
        detail += f'<p>{_e(row["summary"])}</p>'
    if row["next"]:
        detail += _line("상품화 조건" if row["kind"] == "theme" else "다음 조치", _e(row["next"]))
    label = _KINDS[row["kind"]]
    if row["date"]:
        label += " · " + _e(row["date"])
    count = len(refs.get(row["version"], ()))
    state = "노션 원문 ↗"
    if count:
        detail += _line("인용한 아이디어", _e(", ".join(sorted(refs[row["version"]]))))
    return (f'<article class="origin"><div><small>{label}</small><small class="flag">{_e(row["status"])}</small></div>'
            f'<h3>{title}</h3>{_details("출처와 조사 내용", detail)}'
            f'<footer><div><code>{code}</code><a title="새 창이 차단되면 출처에서 원문 주소를 복사하세요." '
            'target="_blank" rel="noopener noreferrer" '
            f'href="{url}">{state}</a></div></footer></article>')


def _versions(groups, *, expanded=False):
    html = ""
    for group in groups:
        rows = group["versions"]
        body = ""
        for row in reversed(rows):
            summary = product_ideas._body(row) if row["study"] else development._strategy(row, {})
            if row.get("source"):
                summary += development._citation(row["source"])
            body += _details(product_ideas._version(row) + " · " + _e(row["title"]), summary,
                             expanded=row is rows[-1])
        html += (f'<article class="note"><code class="noteid">{_e(group["idea_id"])}</code>'
                 f'{_details(_e(rows[-1]["title"]) + f" · {len(rows)}개 버전", body, expanded=expanded)}</article>')
    return html or '<p class="caption">일치하는 제안이 없습니다.</p>'


def inbox(desk, params):
    from . import theme_cases
    if (not development._team(desk) or params.keys() - {"idea_id", "query", "kind", "theme"}
            or params.get("kind", "all") not in ("all", *_KINDS)
            or params.get("theme", "") not in ("", "light", "dark")):
        raise ValueError("원본 종류와 검색어를 확인하세요.")
    key = product_ideas._text(params.get("idea_id", ""), 96, optional=True)
    q = product_ideas._text(params.get("query", ""), 256, optional=True)
    if key:
        selected = theme_cases.selected(desk, "inbox", {**params, "idea_id": key})
        if selected is not None:
            return selected
    groups = product_ideas.read(desk.idea_path, {"query": "" if key else q}, private=True)["ideas"]
    # Earlier ACE pilot studies remain accessible in the archive with original version numbers.
    for group in groups:
        group["versions"] = [v for v in group["versions"] if not v["study"]]
    groups = [group for group in groups if group["versions"]]
    if key:
        matched = [g for g in groups if g["idea_id"] == key]
        content = (_section("저장한 아이디어", _e(key)) + _versions(matched, expanded=True) if matched else
                   '<p class="notice alert">조회 보류 · 테마 번호 또는 아이디어 ID를 확인하세요.</p>')
        return _page(_STYLE + content, params.get("theme"))
    data = idea_inbox.read(desk.inbox_path, q)
    refs = {}
    for g in groups:
        for v in g["versions"]:
            if v.get("source"):
                refs.setdefault(v["source"]["version"], set()).add(g["idea_id"])
    out = _STYLE + ('<header class="titleline"><div><div class="kicker">신상품 개발　/　01</div>'
                    '<h1>어떤 투자자 문제를 풀어야 할까?</h1></div></header>')
    if not q and params.get("kind", "all") == "all":
        out += theme_cases.overview(desk, "inbox")
    out += ('<p class="notice">자동 초안은 테마 번호로 열고 전체 초안 번호로 저장하세요. '
            '노션 원문을 인용하려면 <b>아이디어 작성</b>에 N- 번호를 넣고 투자자와 사용 목적을 적으세요. '
            '직접 제안할 때는 번호를 비우세요. 저장 후 아이디어 ID로 전략 연구를 이어갑니다.</p>')
    if groups:
        out += _details(f"저장한 아이디어 {len(groups)}건 · ID와 수정 이력", _versions(groups), expanded=True)
    out += _section("팀 노션", "작업유형 · 리서치　/　상태는 노션 원본 기준")
    if data:
        out += f'<p class="caption">표시 자료 중 최근 수집 {_stamp(max(s["captured_at"] for s in data))} · 원본 상태와 개발 판단은 별도로 기록합니다.</p>'
    if not q and params.get("kind", "all") == "all":
        try:
            out += _details("타사 ETF 시세에서 찾은 조사 질문 · 검토 전", external_peers.opportunities(desk))
        except (ValueError, OSError, sqlite3.Error):
            out += '<p class="notice">시장 후보 보류 · 시세 검증 자료를 확인하세요.</p>'
    for key, label in _KINDS.items():
        if params.get("kind", "all") not in ("all", key):
            continue
        rows = [r for r in data if r["kind"] == key]
        cards = "".join(_card(row, refs) for row in rows)
        out += _section(f"{label} {len(rows)}건")
        out += f'<section class="intake">{cards}</section>' if rows else '<p class="caption">표시할 원본이 없습니다. 수집 내역과 검색 조건을 확인하세요.</p>'
    return _page(out, params.get("theme"))


def note_form():
    return {"paramName": "note_form", "type": "form", "label": "연구 메모 남기기",
            "description": "상품이나 제안 없이 비교 방법과 반례를 남깁니다.",
            "endpoint": "tuna-farm/desk/note", "inputParams": [
                *[_field(k, v) for k, v in _NOTES.items()],
                _field("cites", "인용할 이전 메모 ID · 선택"),
                {"type": "button", "paramName": "save_record", "label": "메모 저장", "value": True,
                 "description": "이전 기록을 보존합니다."}]}


def _notes(desk):
    path = desk.team_home / "research_notes.sqlite"
    return lab_log.history(path, "live") if path.exists() else []


def save_note(desk, owner, data):
    if (not isinstance(data, dict) or data.keys() - _NOTES.keys() - {"cites", "save_record"}
            or data.get("save_record") is not True):
        raise ValueError("연구 메모 양식을 확인하세요.")
    row = {k: product_ideas._text(data.get(k, ""), 2048, label=v) for k, v in _NOTES.items()}
    row["cites"] = product_ideas._text(data.get("cites", ""), 96, optional=True)
    if row["cites"] and not any(n["experiment_id"] == row["cites"] for n in _notes(desk)):
        raise ValueError("이전 메모 ID를 확인하세요.")
    key = "memo-" + lab_log.digest([identity(owner), row])[:16]
    added = lab_log.append(desk.team_home / "research_notes.sqlite", "live", key, owner, [(key, "note", row)])
    return {"added": added, "id": key, "message": key + (" · 메모 저장" if added else " · 이미 저장한 메모")}


def _archive(desk, query):
    path = desk.pilot_home / "paper.sqlite"
    if not path.is_file():
        return ""
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT experiment_id,event,actor,recorded_at,body FROM lab_events ORDER BY seq DESC")
        body = ""
        for ref, event, actor, stamp, detail in rows:
            if query not in f"{ref} {actor} {event} {detail}".casefold():
                continue
            raw = json.dumps(json.loads(detail), ensure_ascii=False, indent=2)
            body += _details(f"{_e(ref)} · {_e(event)} · {_e(actor)} · {_stamp(stamp)}",
                             f'<pre style="white-space:pre-wrap">{_e(raw)}</pre>')
    return _details("기존 공개 파일럿 · 모의 운용 원장 읽기 전용", body) if body else ""


def knowledge(desk, params):
    if params.keys() - {"query", "theme"}:
        raise ValueError("검색어를 확인하세요.")
    query = product_ideas._text(params.get("query", ""), 256, optional=True).casefold()
    out = _STYLE + _section("비교 연구 메모", "원본 ID를 인용해 다음 조사에 연결합니다.")
    notes = [n for n in reversed(_notes(desk)) if query in " ".join(map(str, n.values())).casefold()]
    for n in notes:
        detail = "".join(_line(label, _e(n[k])) for k, label in _NOTES.items())
        if n["cites"]:
            detail += _line("이전 메모", _e(n["cites"]))
        out += _details(_e(n["question"]) + " · " + _e(n["experiment_id"]),
                        _line(_e(n["actor"]), _stamp(n["recorded_at"])) + detail)
    if not notes:
        out += '<p class="caption">해당 메모가 없습니다. 시장·전략 비교에서도 연구 메모를 남길 수 있습니다.</p>'
    out += _section("신상품 제안과 반론")
    out += _versions(product_ideas.read(desk.idea_path, {"query": query}, private=development._team(desk))["ideas"])
    for r in reversed(development.review_history(desk)):
        if query in " ".join(map(str, r.values())).casefold():
            out += _details(_e(r["title"]) + f' · {r["version"]}차 · ' + development._VERDICTS[r["verdict"]],
                            _line(_e(r["actor"]), _stamp(r["recorded_at"])) + _line("근거", _e(r["rationale"]))
                            + _line("다음 확인", _e(r["next_check"])) + _line("검토 ID", _e(r["id"])))
    out += _section("출시 상품 판단", "해당 상품의 분석과 검토 단계는 출시 상품 관리에서 확인하세요.")
    records = []
    for ticker, fund in desk.catalog.items():
        for row in _history(desk.path, ticker, query=query or None):
            detail = "".join(_line(label, _e(row[k])) for k, label in decisions.REASONING.items())
            detail += _line("기준 시각", _e(row["as_of"])) + _line("실행 ID", _e(row["run_id"]))
            for reply in (*row["reviews"], *row["outcomes"]):
                detail += _line(_e(reply["owner"]) + " · " + _stamp(reply["recorded_at"]), _e(reply["comment"]))
            records.append((row["recorded_at"], _e(fund["name"]), _e(row["owner"]), _details(_e(row["id"]), detail)))
    out += _table(["상품", "작성자", "기록 시각", "판단과 후속 기록"],
                  [(fund, owner, _stamp(stamp), content) for stamp, fund, owner, content in sorted(records, reverse=True)],
                  prose=(3,))
    if desk.sources is not None and desk.sources.scope == "public":
        out += _archive(desk, query)
    return _page(out, params.get("theme"))
