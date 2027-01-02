"""Pre-experiment ETF hypotheses. Only explicit submissions create draft records."""

import json
import sqlite3
from contextlib import closing
from datetime import timedelta, timezone
from pathlib import Path

from . import lab_log
from .analysis import identity, instant
from .history_finos import _field
from .history_render import _details, _e, _page, _section

_FIELDS = {
    "title": "아이디어 이름",
    "investor_value": "투자자에게 줄 이점",
    "reference": "국내 경쟁 상품과 해외 참고 상품",
    "rule": "검증할 규칙",
    "counterargument": "반론과 기각 조건",
    "demand": "예상 수요와 근거",
    "next_check": "다음 검증 방법",
}
# These are original, dated notes. No market observations or trial outcomes are generated.
_KIND = "live"
_KST = timezone(timedelta(hours=9))


def form(*, with_study=False):
    fields = [_field(name, label + (" · 필수" if name in ("title", "investor_value") else ""))
              for name, label in _FIELDS.items()]
    if with_study:
        fields.insert(2, _field("study_ref", "분석 근거 ID · P9 저장 시 규칙 고정",
                                description="선택 항목입니다. P9 ID로 저장하면 검증할 지수 규칙이 고정됩니다."))
    fields.append(_field("idea_id", "기존 아이디어 ID · 수정할 때만",
                         description="기존 아이디어에 새 버전을 추가할 때만 입력하세요."))
    fields.append({"type": "button", "paramName": "save_record", "label": "초안 저장",
                   "description": "기존 초안을 보존하고 새 버전을 추가합니다.", "value": True})
    return {"paramName": "idea_form", "type": "form", "label": "아이디어 작성",
            "description": "새 아이디어는 기존 ID를 비워 두세요. 새 버전에는 이전 내용이 자동으로 입력되지 않습니다.",
            "endpoint": "tuna-farm/desk/ideas", "inputParams": fields}


def _text(value, limit, *, optional=False, label="입력값"):
    if not isinstance(value, str) or len(value) > limit or "\0" in value:
        raise ValueError(f"{label} 항목을 확인하세요. 최대 {limit:,}자까지 입력할 수 있습니다.")
    if not optional and not value.strip():
        raise ValueError(f"{label} 항목을 입력하세요.")
    value.encode("utf-8")
    return value.strip()


def theme_id(source):
    """An intake item has one identity across edits, previews and authors."""
    if not source or source.get("kind") not in ("theme", "task", "demo", "candidate"):
        return ""
    return "idea-" + lab_log.digest([source["kind"], identity(source["source_id"])])[:16]


def theme_origins(first_drafts):
    """Resolve pre-existing IDs by original theme, never by a later citation."""
    origins = {}
    for key, draft in first_drafts:
        source = draft.get("source")
        if source and source.get("kind") in ("theme", "task"):
            origins.setdefault(source["source_id"], []).append(key)
    return origins


def _resolve_theme(path, source):
    candidate = theme_id(source)
    # Local examples never share a source namespace with imported tasks.
    if not candidate or source["kind"] in ("demo", "candidate") or not Path(path).is_file():
        return candidate
    # Original proposals may predate stable theme IDs. Never rewrite them or
    # join two historical experiments simply because their source is shared.
    first = {}
    for row in lab_log.history(path, _KIND):
        if not row.get("study"):
            first.setdefault(row["experiment_id"], row)
    linked = theme_origins(first.items()).get(source["source_id"], [])
    if len(linked) > 1:
        raise ValueError("이 테마의 기존 제안 중 수정할 제안을 선택하세요.")
    if not linked and candidate in first:
        raise ValueError("기존 제안의 원본을 확인하세요.")
    return linked[0] if linked else candidate


def submit(path, owner, data, *, evidence=None, source=None, brand=None, market=None, assets=None,
           basket=None, base_version=""):
    identity(owner)
    if (not isinstance(data, dict) or data.get("save_record") is not True
            or data.keys() - _FIELDS.keys() - {"idea_id", "save_record"}):
        raise ValueError("아이디어 작성 양식과 저장 버튼을 확인하세요.")
    raw = _text(data.get("idea_id", ""), 96, optional=True, label="기존 아이디어 ID")
    draft = {k: _text(data.get(k, ""), 160 if k == "title" else 2048,
                      optional=k not in ("title", "investor_value"), label=label) for k, label in _FIELDS.items()}
    if raw:
        message = "기존 아이디어 ID를 확인하세요. 처음 저장할 때는 ID를 비워 두세요."
        try:
            identity(raw)
        except ValueError:
            raise ValueError(message) from None
    parent = raw or _resolve_theme(path, source)
    history = lab_log.history(path, _KIND, parent) if parent and Path(path).is_file() else []
    if raw and not history:
        raise ValueError(message)
    if base_version != "":
        revisions = {str(i): row for i, row in enumerate(history, 1) if not row.get("study")}
        if not raw or str(base_version) not in revisions:
            raise ValueError("제안 버전을 확인하세요.")
        prior = revisions[str(base_version)]
    else:
        prior = next((row for row in reversed(history) if not row.get("study")), {})
    # Only the private workflow can supply structured membership. A normal edit
    # carries the chosen version's membership, not the latest market selection.
    if basket is not None or prior.get("basket"):
        draft["basket"] = basket if basket is not None else prior["basket"]
    if evidence:
        draft["study"] = evidence(draft) if callable(evidence) else evidence
    # A citation belongs to this revision, even if the Notion page later changes.
    # These fields are supplied by the private workspace, never by a public form.
    if source:
        draft["source"] = source
    if brand:
        draft["brand"] = brand
    for key, value in (("market", market), ("assets", assets)):
        if value:
            draft[key] = _text(value, 2048)
    key = lab_log.digest([owner, draft])
    idea = parent or "idea-" + key[:16]

    def same_version(row):
        return (row["actor"] == owner and all(row.get(k) == draft.get(k)
                for k in (*_FIELDS, "study", "source", "brand", "market", "assets", "basket")))

    # Replaying a confirmed first attachment is safe. A stale open tab must
    # explicitly choose the saved version before changing its membership.
    if basket is not None and source and not raw and history and not any(map(same_version, history)):
        raise ValueError("이미 저장한 제안의 버전을 선택하세요.")
    added = lab_log.append(path, _KIND, idea, owner, [(key, "draft", draft)])
    versions = lab_log.history(path, _KIND, idea)
    version = next(i for i, row in enumerate(versions, 1) if same_version(row))
    outcome = "초안을 저장했습니다." if added else "이미 저장한 초안입니다."
    return {"idea_id": idea, "version": version, "added": added,
            "message": f'{draft["title"]} · {version}차 · {idea}　{outcome}'}


def _matches(row, query, key=""):
    values = [key, row["owner"], row.get("study") or "", row.get("brand", ""), row.get("market", ""), row.get("assets", ""),
              row.get("source", {}).get("title", ""), *(row[k] for k in _FIELDS)]
    return query.casefold() in " ".join(values).casefold()


def _drafts(path):
    """Looking up an example or a saved proposal must not initialize a journal."""
    path = Path(path)
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='lab_events'").fetchone():
            return []
        rows = db.execute("""SELECT experiment_id, actor, recorded_at, body FROM lab_events
                             WHERE data_kind=? AND event='draft' ORDER BY seq""", (_KIND,))
        return [{**json.loads(body), "experiment_id": key, "actor": actor, "recorded_at": stamp}
                for key, actor, stamp, body in rows]


def read(path, params, *, private=False):
    if not isinstance(params, dict) or params.keys() - {"query", "theme"} or params.get("theme", "") not in (
            "", "light", "dark"):
        raise ValueError("검색어와 화면 테마를 확인하세요.")
    query = _text(params.get("query", ""), 256, optional=True)
    rows = _drafts(path)
    groups = {}
    matches = set()
    if not private:
        private_ids = {row["experiment_id"] for row in rows
                       if row.get("basket") or row.get("source", {}).get("kind") == "candidate"}
        rows = [row for row in rows if row["experiment_id"] not in private_ids]
    fields = (*_FIELDS, "source", "brand") + (("market", "assets", "basket") if private else ())
    for row in rows:
        key = row["experiment_id"]
        versions = groups.setdefault(key, [])
        versions.append({**{k: row[k] for k in fields if k in row},
                         "study": row.get("study"), "owner": row["actor"],
                         "recorded_at": row["recorded_at"], "version": len(versions) + 1})
        if not query or _matches(versions[-1], query, key):
            matches.add(key)
    # Search across revisions but always show the complete lineage, newest idea first.
    order = dict.fromkeys(row["experiment_id"] for row in reversed(rows))
    return {"query": query, "ideas": [{"idea_id": key, "versions": groups[key]} for key in order if key in matches]}


_EXAMPLE = {
    "title": "국내 AI 반도체 분산형 ETF",
    "investor_value": "한 기업에 대한 의존도를 낮추면서 국내 AI 반도체 기업에 투자할 수 있을까?",
    "reference": "ACE AI반도체TOP3+와 미국 상장 반도체 ETF의 종목 집중도와 선정 기준을 비교한다.",
    "rule": "같은 국내 반도체 종목군에서 분기마다 한 기업의 비중을 15%로 제한하고 초과분은 나머지 기업에 비례 배분한다.",
    "counterargument": "다른 대형주로 비중이 쏠릴 수 있다. 규칙을 정할 때 쓰지 않은 기간에 상위 3개 기업의 합산 비중이 낮아지지 않으면 가설을 기각한다.",
    "demand": "기존 상품의 집중도를 부담스러워하는 투자자가 있는지 판매사 인터뷰로 확인한다.",
    "next_check": "시점별 구성 종목과 발행사 정보를 확보해 같은 기간의 집중도와 비용 차감 수익률을 비교한다.",
}


def _fields(row, keys):
    return "".join(f'<div class="idea-field"><small>{_FIELDS[k]}</small><p>{_e(row[k])}</p></div>'
                   for k in keys if row[k])


def _body(row, *, example=False, compact=False):
    body = _fields(row, ("investor_value",))
    rules = _fields(row, ("rule", "counterargument"))
    more = _fields(row, ("reference", "demand", "next_check"))
    if compact:
        if rules or more:
            body += _details("가설 상세", rules + more)
    else:
        body += rules
        if more:
            body += _details("비교 상품과 검증 방법", more) if example else more
    if row.get("study"):
        report = row["study"]
        extra = ""
        if report.startswith("P11-"):
            report, _, snapshot = report.partition("\n\n저장 시점의 근거 원문과 계산 결과\n")
            if snapshot:
                extra = _details("출처와 계산 내역 · JSON", f'<code>{_e(snapshot)}</code>')
        body += _details("저장 당시 분석 근거", f'<p>{_e(report)}</p>' + extra)
    return body


def _version(row):
    stamp = instant(row["recorded_at"]).astimezone(_KST).strftime("%Y-%m-%d %H:%M KST")
    return f'{row["version"]}차 · {_e(row["owner"])} · {stamp}'


def render(data, theme="dark", *, example=None):
    ideas, query = data["ideas"], data["query"]
    title = "검색 결과" if query else "저장한 아이디어" if ideas else "투자 가설 세우기"
    count = f'<span class="tag blue">초안 {len(ideas)}건</span>' if ideas else ""
    out = (f'<header class="titleline"><div><div class="kicker">신상품 아이디어</div>'
           f'<h1>{title}</h1></div>{count}</header><div class="ideas">')
    if query:
        if not ideas:
            return _page(out + f'<div class="empty">‘{_e(query)}’ 검색 결과가 없습니다.<br>'
                         '검색어를 지우면 전체 목록이 보입니다.</div></div>', theme)
        out += '<p class="caption">이전 버전까지 검색한 결과입니다. 최신 초안부터 표시합니다.</p>'
    elif not ideas:
        draft = example or _EXAMPLE
        out += ('<p class="intro"><b>아이디어 작성</b>에서 이름과 투자자에게 줄 이점을 적으세요.</p>'
                '<section class="panel example"><small>작성 예시 · 저장되지 않음</small>'
                f'<h2>{_e(draft["title"])}</h2>' + _body(draft, example=True) + '</section>')
    else:
        out += '<p class="caption">새 버전을 저장하려면 <b>아이디어 작성</b>에 기존 ID와 새 내용을 입력하세요.</p>'
    for idea in ideas:
        *past, latest = idea["versions"]
        out += _section(_e(latest["title"]), _version(latest))
        out += '<section class="panel">' + _body(latest, compact=not query)
        out += f'<p class="caption">아이디어 ID　<code class="ref-id">{_e(idea["idea_id"])}</code></p>'
        for row in reversed(past):
            hit = query and _matches(row, query)
            label = _version(row) + " · " + _e(row["title"])
            out += _details(("검색어 일치 · " if hit else "") + label, _body(row))
        out += "</section>"
    if example and not query:
        if ideas:
            out += _details("작성 예시 · " + _e(example["title"]), _body(example))
        out += _details("분석 근거 첨부와 모의 운용",
                        '<p><b>분석 근거 ID</b>에 상품 비교(P7), 편입 종목(P8), 지수 설계(P9) 또는 출시 후 연구(P11)의 ID를 넣으세요. '
                        '팀 전망은 원문 식별값만 남깁니다.</p>'
                        '<p>실행 가능한 P9 설계안을 저장하면 규칙을 고정하고 남겨 둔 기간을 검증합니다. '
                        '<b>모의 운용</b>에서 P9 ID로 설계를 등록한 뒤 P10 ID로 관측을 반영하거나 수요 가정을 저장하세요.</p>')
    return _page(out + "</div>", theme)
