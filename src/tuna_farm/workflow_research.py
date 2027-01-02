"""Private intake, versioned proposals and cross-desk research notes."""
import json
import re
import sqlite3
from contextlib import closing
from datetime import date, timedelta, timezone
from math import fsum, isfinite
from unicodedata import normalize

from . import decisions, external_peers, idea_inbox, lab_log, periods, product_ideas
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
_DEMO_TITLES = {"demo-cyber": "사이버 보안-양자내성암호", "demo-semiconductor": "반도체 설계"}
_WEIGHTED_METHODS = ("stock_pc1_weighted", "stock_pc1_quarterly")
_STOCK_METHODS = ("stock_pc1", *_WEIGHTED_METHODS)
_SELECTION_RULE = "선정한 종목에 동일한 비중을 부여한다."
_PC1_RULE = "대표 종목과 후보 바스켓을 각각 매일 동일비중으로 맞춰 추적오차를 비교한다."
_OPTIMIZED_RULE = "대표 종목과 나머지 종목의 배분을 유지하면서 추적오차를 최소화한 비중으로 매일 조정한다."
_QUARTERLY_RULES = {
    "optimized": "분기 리밸런싱 때 대표 종목과 추가 종목의 배분을 반영한 추적오차 최적화 비중으로 조정한다.",
    "equal": "분기 리밸런싱 때 대표 종목과 후보 바스켓을 각각 동일비중으로 조정한다.",
}


def _stamp(value):
    return instant(value).astimezone(_KST).strftime("%Y-%m-%d %H:%M KST")


def _ref(source):
    return "N-" + source["version"][:10]


def _source_for_ref(desk, ref):
    if ref.startswith("C-"):
        from . import idea_candidates
        return idea_candidates.resolve(desk, ref)
    matches = [s for s in idea_inbox.read(desk.inbox_path) if _ref(s) == ref]
    if len(matches) != 1:
        raise ValueError("연구 자료가 변경됐습니다. 원본을 다시 선택하세요.")
    return matches[0]


def _demo_sources(ref, rows, ideas):
    """Use the original source when available. Never change an already saved local ID."""
    if ref not in _DEMO_TITLES:
        raise ValueError("예시 테마를 확인하세요.")
    local = dict(kind="demo", source_id=ref, title=_DEMO_TITLES[ref], version=ref + "-1")
    versions = ideas.get(product_ideas.theme_id(local))
    if versions:
        source = versions[min(versions)].get("source", {})
        if source.get("kind") != "demo" or source.get("source_id") != ref:
            raise ValueError("예시 테마의 원본을 확인하세요.")
        return [local]

    def matches(row):
        title = re.sub(r"[\W_]+", "", normalize("NFKC", row["title"]).casefold())
        if ref == "demo-semiconductor":
            return row["kind"] == "theme" and title == "반도체설계"
        return row["kind"] == "task" and "사이버보안" in title and "양자내성암호" in title

    # A renamed intake item still belongs to its first proposal. Recheck its
    # current citation before saving a new revision under that same ID.
    origins = [group[min(group)].get("source") for group in ideas.values() if group]
    saved = {s["source_id"] for s in origins if s and matches(s)}
    linked = [r for r in rows if r["source_id"] in saved]
    return linked or [r for r in rows if matches(r)] or [local]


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


def save_proposal(desk, owner, data, *, base_version=""):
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
        source = _source_for_ref(desk, ref)
        if not fields.get("title"):
            fields["title"] = source["title"]
    private = {k: product_ideas._text(fields.pop(k, ""), 2048, optional=True) for k in ("market", "assets", "brand")}
    reference = product_ideas._text(fields.get("reference", ""), 2048, optional=True)
    if reference:
        development.check_reference(desk, reference)
    # The complete, checked citation and draft are a single append-only event.
    # Never depend on a second database transaction to reconstruct the original.
    return product_ideas.submit(desk.idea_path, owner, fields, source=source, base_version=base_version, **private)


def _stock_diagnostics(basket):
    seeds = basket["seeds"]
    if (not isinstance(seeds, list) or not 3 <= len(seeds) <= 5
            or any(not isinstance(s, str) or not re.fullmatch(r"[A-Z0-9]{1,8}([./-][A-Z0-9]{1,3})?", s)
                   for s in seeds)
            or len(set(seeds)) != len(seeds)):
        raise ValueError("서로 다른 대표 종목 3~5개를 선택하세요.")
    # The target names need not be constituents of the candidate basket.
    if (not isinstance(basket["start"], str) or date.fromisoformat(basket["start"]).isoformat() != basket["start"]
            or basket["start"] >= basket["as_of"] or type(basket["eligible"]) is not int or basket["eligible"] < 1
            or any(type(basket[k]) not in (float, int) or not isfinite(basket[k]) or basket[k] < 0
                   for k in ("tracking_error", "market_corr")) or basket["market_corr"] > 1):
        raise ValueError("종목 분석 기간과 비교 결과를 확인하세요.")


def _stock_weights(basket):
    """Check the server-computed allocation against the selected rule, preserving zero weights."""
    members, weights = basket["members"], basket["weights"]
    method, pct = basket["weighting"], basket["seed_pct"]
    if (method not in ("equal", "optimized") or type(pct) is not int or not 0 <= pct <= 100
            or not isinstance(weights, list) or len(weights) != len(members)
            or any(type(w) not in (float, int) or not 0 <= w <= 1 for w in weights)
            or abs(fsum(weights) - 1) > 1e-8):
        raise ValueError("종목별 비중과 배분 방식을 확인하세요.")
    if (any(type(v) not in (float, int) or not isfinite(v) or v < 0
            for v in (basket["equal_te"], basket["optimized_te"]))
            or basket["tracking_error"] != basket[method + "_te"]):
        raise ValueError("선택한 비중 방식의 추적오차를 확인하세요.")
    if method == "equal":
        if any(abs(w - 1 / len(members)) > 1e-8 for w in weights):
            raise ValueError("동일비중 바스켓의 종목별 비중을 확인하세요.")
        return
    seed_weights = [w for m, w in zip(members, weights, strict=True) if m["symbol"] in basket["seeds"]]
    if 0 < len(seed_weights) < len(members) and abs(fsum(seed_weights) - pct / 100) > 1e-8:
        raise ValueError("대표 종목과 나머지 종목의 합산 비중을 확인하세요.")


def _check_atlas_origin(origin, as_of):
    """Validate the frozen observation without requiring today's Atlas data to replay a basket."""
    fields = {"snapshot_id", "cluster_id", "lineage_id", "as_of", "title", "seeds"}
    if (not isinstance(origin, dict) or origin.keys() != fields
            or not all(isinstance(origin[k], str) for k in fields - {"seeds"})
            or not origin["title"].strip()
            or date.fromisoformat(origin["as_of"]).isoformat() != origin["as_of"]
            or not isinstance(origin["seeds"], list) or len(origin["seeds"]) != 3
            or not all(isinstance(s, str) and s.strip() for s in origin["seeds"])
            or len(set(origin["seeds"])) != 3):
        raise ValueError("저장한 시장 지형도 관측과 대표 종목을 확인하세요.")
    day = origin["as_of"].replace("-", "")
    cluster = origin["cluster_id"]
    monthly = re.fullmatch(r"M-" + day + r"-[AF][0-9]{3}", cluster)
    key = cluster if monthly else day + "-" + cluster.replace("-", "")
    lineage = r"TH-[0-9]{4}" if cluster.startswith("CL-") else ""
    if (not monthly and not re.fullmatch(r"(CL|RG)-[0-9]{4}", cluster)
            or not re.fullmatch(lineage, origin["lineage_id"]) or origin["snapshot_id"] != key + "-V1"):
        raise ValueError("시장 지형도 관측 ID와 기준일이 일치하지 않습니다.")
    if origin["as_of"] > as_of:
        raise ValueError("바스켓 기준일은 시장 지형도 관측일보다 빠를 수 없습니다.")


def _basket_members(basket):
    """Accept server-verified memberships and their original method-specific evidence."""
    fields = {"as_of", "snapshot", "members", "window"}
    stock_pc1 = isinstance(basket, dict) and basket.get("method") in _STOCK_METHODS
    if stock_pc1:
        fields.update(("method", "seeds", "tracking_error", "market_corr", "eligible", "start"))
        if basket["method"] in _WEIGHTED_METHODS:
            fields.update(("weighting", "seed_pct", "weights", "equal_te", "optimized_te"))
        if basket["method"] == "stock_pc1_quarterly" and "atlas_origin" in basket:
            fields.add("atlas_origin")
    windows = periods.THEME_WINDOWS if stock_pc1 else periods.SVD_WINDOWS
    if (not isinstance(basket, dict) or basket.keys() != fields
            or not isinstance(basket["as_of"], str) or date.fromisoformat(basket["as_of"]).isoformat() != basket["as_of"]
            or not isinstance(basket["snapshot"], str) or not basket["snapshot"].strip()
            or type(basket["window"]) is not int or basket["window"] not in windows
            or not isinstance(basket["members"], list) or not 1 <= len(basket["members"]) <= 30):
        raise ValueError("기준일과 바스켓 구성을 확인하세요.")
    if stock_pc1:
        _stock_diagnostics(basket)
    if "atlas_origin" in basket:
        _check_atlas_origin(basket["atlas_origin"], basket["as_of"])
    members = basket["members"]
    for m in members:
        if (not isinstance(m, dict) or m.keys() != {"symbol", "name", "isin", "listing_id", "mic"}
                or type(m["listing_id"]) is not int
                or any(not isinstance(m[k], str) or not m[k].strip() for k in ("symbol", "name", "isin", "mic"))):
            raise ValueError("바스켓 종목 정보를 확인하세요.")
    if any(len({m[k] for m in members}) != len(members) for k in ("listing_id", "isin", "symbol")):
        raise ValueError("바스켓에 중복된 종목이 있습니다.")
    if stock_pc1 and len(set(basket["seeds"]).union(m["symbol"] for m in members)) > basket["eligible"]:
        raise ValueError("분석 대상 종목 수를 확인하세요.")
    if basket.get("method") in _WEIGHTED_METHODS:
        _stock_weights(basket)
    return members


def save_basket(desk, owner, basket, title, investor_value="", *, idea_id="", version="", source_ref="",
                atlas_snapshot_id=""):
    """Save one explicitly requested basket draft. Never register a trial."""
    if not development._team(desk):
        raise ValueError("팀 연구 화면에서 바스켓을 저장하세요.")
    members = _basket_members(basket)
    key = product_ideas._text(idea_id, 96, optional=True)
    ref = product_ideas._text(source_ref, 64, optional=True)
    if "atlas_origin" in basket or (atlas_snapshot_id and (
            key or ref or version or basket.get("method") != "stock_pc1_quarterly")):
        raise ValueError("시장 지형도의 새 바스켓에는 관측 ID만 지정하세요.")
    source = None
    if ref:
        if ref.startswith("demo-"):
            matches = _demo_sources(ref, idea_inbox.read(desk.inbox_path), development._ideas(desk))
            if len(matches) != 1 or matches[0]["kind"] != "demo":
                raise ValueError("현재 연구 자료를 다시 선택하세요.")
            source = matches[0]
        else:
            source = _source_for_ref(desk, ref)
        if key != product_ideas._resolve_theme(desk.idea_path, source):
            raise ValueError("선택한 아이디어와 연구 자료가 일치하지 않습니다.")
        if version == "":
            # A candidate's ID is already visible, but no journal exists until save.
            key = ""
    if bool(key) != (version != ""):
        raise ValueError("아이디어 ID와 제안 버전을 함께 선택하세요.")
    base = development._select(development._ideas(desk).get(identity(key), {}), version) if key else {}
    previous = base.get("basket") or {}
    if atlas_snapshot_id:
        from . import explorer_atlas
        origin = explorer_atlas.origin(atlas_snapshot_id, basket["snapshot"])
        _check_atlas_origin(origin, basket["as_of"])
        basket = {**basket, "atlas_origin": origin}
    elif (not ref and basket.get("method") == "stock_pc1_quarterly" and "atlas_origin" in previous
          and previous["snapshot"] == basket["snapshot"]):
        # Derive the link from the selected revision, never the newest draft or a browser copy.
        origin = previous["atlas_origin"]
        _check_atlas_origin(origin, previous["as_of"])
        if origin["as_of"] <= basket["as_of"]:
            basket = {**basket, "atlas_origin": origin}
    purpose = product_ideas._text(investor_value, 2048, optional=True)
    proposal = {k: base.get(k, "") for k in product_ideas._FIELDS}
    stock_pc1 = basket.get("method") in _STOCK_METHODS
    hypothesis = ("대표 종목의 시장 공통 요인을 제외한 움직임을 다른 기업으로도 구현할 수 있을까?"
                  if stock_pc1 else
                  "시장 요인을 제외해도 강세를 보인 기업에 분산 투자할 수 있을까?")
    proposal.update(idea_id=key, title=title, save_record=True,
                    investor_value=purpose or base.get("investor_value") or hypothesis)
    defaults = (_SELECTION_RULE, _PC1_RULE, _OPTIMIZED_RULE, *_QUARTERLY_RULES.values())
    if not proposal["rule"] or (base.get("basket") and proposal["rule"] in defaults):
        proposal["rule"] = _PC1_RULE if stock_pc1 else _SELECTION_RULE
        if basket.get("method") == "stock_pc1_quarterly":
            proposal["rule"] = _QUARTERLY_RULES[basket["weighting"]]
        elif basket.get("weighting") == "optimized":
            proposal["rule"] = _OPTIMIZED_RULE
    names = development.basket_names(basket)
    if len(names) > 2048:
        names = ", ".join(m["symbol"] for m in members)
    return product_ideas.submit(desk.idea_path, owner, proposal, basket=basket, base_version=version, source=source,
                                assets=names, brand=base.get("brand"), market=base.get("market"))


def _card(row, refs, origins=None):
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
    if origins is not None:
        links = origins.get(row["source_id"], [product_ideas.theme_id(row)])
        detail += _line("아이디어 ID", _e(", ".join(links)))
    if refs.get(row["version"]):
        detail += _line("인용한 아이디어", _e(", ".join(sorted(refs[row["version"]]))))
    return (f'<article class="origin"><div><small>{label}</small><small class="flag">{_e(row["status"])}</small></div>'
            f'<h3>{title}</h3>{_details("출처와 조사 내용", detail)}'
            f'<footer><div><code>{code}</code><a title="새 창이 차단되면 출처에서 원문 주소를 복사하세요." '
            'target="_blank" rel="noopener noreferrer" '
            f'href="{url}">원문 ↗</a></div></footer></article>')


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


def venture(desk, params):
    """Filter local discovery materials without equating mentions with completed deals."""
    if not development._team(desk) or params.keys() - {"vc_query", "theme"}:
        raise ValueError("VC 조사 조건을 확인하세요.")
    term = product_ideas._text(params.get("vc_query", ""), 256, optional=True)
    match = re.compile(r"(?<![A-Za-z])VC(?![A-Za-z])|벤처캐피탈|후기\s*투자|growth equity|"
                       r"late[r -]*stage|시리즈\s*[C-H]|series\s+[C-H]\b|pre-?ipo", re.I)
    sources = [row for row in idea_inbox.read(desk.inbox_path, term)
               if match.search(" ".join(row.get(k) or "" for k in ("title", "summary", "next")))]
    out = _STYLE + '<div class="kicker">신상품 개발</div><h1>VC 투자 동향</h1>'
    out += _section("팀 조사 자료", f"{len(sources)}건")
    out += ('<div class="intake">' + "".join(_card(row, {}) for row in sources) + "</div>"
            if sources else '<p class="caption">검색 조건에 맞는 후기 투자 자료가 없습니다.</p>')
    return _page(out, params.get("theme"))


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
    groups = product_ideas.read(desk.idea_path, {}, private=True)["ideas"]
    # Earlier ACE pilot studies remain accessible in the archive with original version numbers.
    for group in groups:
        group["versions"] = [v for v in group["versions"] if not v["study"]]
    groups = [group for group in groups if group["versions"]]
    if key:
        matched = [g for g in groups if g["idea_id"] == key]
        content = (_section("저장한 아이디어", _e(key)) + _versions(matched, expanded=True) if matched else
                   '<p class="notice alert">조회 보류 · 테마 번호 또는 아이디어 ID를 확인하세요.</p>')
        return _page(_STYLE + content, params.get("theme"))
    origins = product_ideas.theme_origins((g["idea_id"], g["versions"][0]) for g in groups)
    if q:
        groups = [g for g in groups if any(product_ideas._matches(v, q, g["idea_id"]) for v in g["versions"])]
    data = idea_inbox.read(desk.inbox_path, q)
    refs = {}
    for g in groups:
        for v in g["versions"]:
            if v.get("source"):
                refs.setdefault(v["source"]["version"], set()).add(g["idea_id"])
    out = _STYLE + '<h1>아이디어 발굴</h1>'
    overview = not q and params.get("kind", "all") == "all"
    if overview:
        incomplete = sum(any(not g["versions"][-1][k] for k in development._REQUIRED) for g in groups)
        counts = [(label, sum(s["kind"] == kind for s in data)) for kind, label in _KINDS.items()]
        counts.extend([("저장한 제안", len(groups)), ("작성 중인 제안", incomplete)])
        out += '<p>' + '　'.join(f'{label} <b>{count}건</b>' for label, count in counts) + '</p>'
        out += theme_cases.overview(desk, "inbox")
    if groups:
        out += _details("저장한 제안" if overview else f"저장한 제안 {len(groups)}건", _versions(groups), expanded=True)
    if overview:
        try:
            out += _details("타사 ETF 시세에서 찾은 조사 질문 · 검토 전", external_peers.opportunities(desk))
        except (ValueError, OSError, sqlite3.Error):
            out += '<p class="notice">시장 후보 보류 · 시세 검증 자료를 확인하세요.</p>'
    for key, label in _KINDS.items():
        if params.get("kind", "all") not in ("all", key):
            continue
        rows = [r for r in data if r["kind"] == key]
        cards = "".join(_card(row, refs, origins) for row in rows)
        out += _section(label if overview else f"{label} {len(rows)}건")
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


def knowledge(desk, params, *, include_management=True):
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
    if not include_management:
        return _page(out, params.get("theme"))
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
