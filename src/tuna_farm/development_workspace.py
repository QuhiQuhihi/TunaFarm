"""Versioned proposals, independent lab studies and append-only review in FINOS."""
import re
from pathlib import Path
from statistics import median
from unicodedata import normalize

from . import house_patterns, idea_inbox, lab, lab_log, lab_render, periods, product_ideas
from .ace_disclosure import _FUNDS
from .analysis import identity, required
from .history_finos import _field
from .history_render import _details, _e, _line, _page, _section, _table
from .workspace import load

_PAGES = {"strategy": "전략 연구", "validation": "전략 검증", "incubation": "모의 운용", "verdict": "검토와 결과"}
_VERDICTS = {"hold": "보류", "revise": "보완 요청", "develop": "개발 제안", "reject": "기각"}
_OPERATIONS = {"freeze": "방법론 고정", "reject": "후보 탈락", "retire": "고정안 중단",
               "oos": "미사용 구간 검증", "forward": "모의 운용 관측 반영"}
_REQUIRED = {"reference": "타사 대안과 조사 범위", "rule": "검증할 규칙", "counterargument": "반론과 기각 조건",
             "next_check": "다음 검증 방법"}
_OUTLINE = {"market": "시장·시점", "investor_value": "투자자와 사용 목적", "assets": "기업·기초자산",
            "reference": "기존 상품과 개선점", "rule": "ETF 구성 원리", "counterargument": "반론과 기각 조건",
            "demand": "예상 수요와 근거", "next_check": "다음 검증 방법"}
_KINDS = {"historical": "과거 자료 재현", "live": "등록 이후 관측", "synthetic": "합성 자료 · 기능 확인용"}
_ORIGIN = ("peer_issuer", "benchmark_provider", "universe_provider", "universe_id")
_KR_CODE = re.compile(r"(?:A?[0-9]{4}[A-Z0-9][0-9]|KR7[0-9]{4}[A-Z0-9][0-9]{4})")
_OWN_PRODUCT = "자사 상품과 기존 바스켓은 신상품 검증에 사용할 수 없습니다."
_GUIDE = {"strategy": "누구의 어떤 투자 문제를 해결할지 적고, 타사 대안보다 불리해지는 조건을 확인하세요.",
          "validation": "제안 버전과 당시 투자 가능한 종목군을 맞춘 뒤 비용, 제약, 실패한 후보까지 확인하세요.",
          "incubation": "방법론을 고정한 실험에서 미사용 구간을 먼저 검증하고 이후 관측을 구분하세요.",
          "verdict": "투자 효용, 운용 가능성, 예상 수요를 따로 검토하세요. 실험 전에도 판단 근거와 재검토 조건을 남길 수 있습니다."}
_SOURCE_HELP = ("자료 담당자가 검증한 연구실 입력을 study_inputs 폴더에 JSON으로 등록하세요. "
                "비교 ETF 운용사, 모지수 제공사, 독립 주식 종목군의 출처와 ID를 확인해야 합니다.")


def _form(action, title, fields):
    return {"paramName": action + "_form", "type": "form", "label": title,
            "description": "화면의 아이디어 ID와 제안 버전을 확인하고 저장하세요.",
            "endpoint": "tuna-farm/desk/" + action, "inputParams": [
                _field("idea_id", "아이디어 ID"), _field("version", "제안 버전 · 숫자"), *fields,
                {"type": "button", "paramName": "save_record", "label": title,
                 "description": "기존 기록을 유지하고 새 기록을 추가합니다.", "value": True}]}


def form():
    return _form("verdict", "검토 기록 추가", [
        _field("experiment_id", "근거로 남길 실험 ID · 선택"),
        _field("verdict", "검토 결과", None, _VERDICTS.items()), _field("rationale", "판단 근거와 반론"),
        _field("next_check", "다음 확인 사항 또는 재검토 조건")])


def study_form():
    return _form("study", "실험 등록", [_field("experiment_id", "새 실험 ID"),
                                      _field("source", "승인된 자료 이름 · 확장자 제외")])


def method_form():
    return _form("method", "실험 진행", [
        _field("experiment_id", "실험 ID"), _field("operation", "검토 단계", None, _OPERATIONS.items()),
        _field("method_id", "방법론 ID"), _field("reason", "고정·탈락·중단 사유"),
        _field("source", "검증·모의 운용 자료 이름 · 확장자 제외")])


def _team(desk):
    return getattr(desk, "team_home", None) is not None and getattr(desk, "personal", True) is False


def _ideas(desk):
    # Legacy pilot attachments stay in the original journal. Never renumber a draft.
    return {item["idea_id"]: {v["version"]: v for v in item["versions"] if not v["study"]}
            for item in product_ideas.read(desk.idea_path, {}, private=_team(desk))["ideas"]}


def _select(versions, version):
    if not re.fullmatch(r"[1-9][0-9]{0,8}", str(version)) or int(version) not in versions:
        raise ValueError("아이디어 ID와 제안 버전을 확인하세요.")
    return versions[int(version)]


def _submission(desk, owner, data, definition, optional=()):
    identity(owner)
    fields = {f["paramName"] for f in definition["inputParams"]}
    if (not isinstance(data, dict) or data.get("save_record") is not True
            or data.keys() - fields or fields - data.keys() - set(optional)):
        raise ValueError("입력 항목과 저장 버튼을 확인하세요.")
    idea_id = identity(data["idea_id"])
    return _select(_ideas(desk).get(idea_id, {}), data["version"])


def _draft_ref(row):
    return "draft-" + lab_log.digest({k: v for k, v in row.items() if v is not None})


def review_history(desk):
    path = Path(desk.idea_path).with_name("development_reviews.sqlite")
    if not path.is_file():
        return []
    return [{**r, "experiment_id": r.get("study_id")} for r in lab_log.history(path, "live")]


def submit(desk, owner, data):
    row = _submission(desk, owner, data, form(), ("experiment_id",))
    verdict = data["verdict"]
    if not isinstance(verdict, str) or verdict not in _VERDICTS:
        raise ValueError("검토 결과를 선택하세요.")
    idea_id = data["idea_id"]
    note = {"idea_id": idea_id, "title": row["title"], "version": row["version"], "draft_ref": _draft_ref(row),
            "independent": owner.casefold() != row["owner"].casefold(), "verdict": verdict,
            "rationale": product_ideas._text(data["rationale"], 2048, label="검토 근거"),
            "next_check": product_ideas._text(data["next_check"], 2048, label="재검토 조건")}
    exp = product_ideas._text(data.get("experiment_id", ""), 96, optional=True, label="실험 ID")
    if exp:
        study = _experiment(_studies(desk, idea_id, row), identity(exp))
        last = study["events"][-1]
        note.update(study_id=exp, study_seq=last["seq"], study_recorded_at=last["recorded_at"],
                    independent=note["independent"] and owner.casefold() != study["owner"].casefold())
    key = "review-" + lab_log.digest([owner, note])
    path = Path(desk.idea_path).with_name("development_reviews.sqlite")
    added = lab_log.append(path, "live", idea_id, owner, [(key, "review", {**note, "id": key})])
    message = "검토 기록을 추가했습니다." if added else "이미 기록한 검토입니다."
    return {"id": key, "idea_id": idea_id, "version": row["version"], "added": added, "message": message}


def _lab_path(desk):
    if not _team(desk):
        raise ValueError("실험 자료는 비공개 연구 환경에서만 사용할 수 있습니다.")
    return Path(desk.idea_path).with_name("development_lab.sqlite")


def _source(desk, name):
    folder = _lab_path(desk).parent / "study_inputs"
    if isinstance(name, str) and re.fullmatch(r"study-[0-9a-f]{64}", name, re.IGNORECASE):
        from .study_batch import read_prepared

        return read_prepared(folder.parent, name)
    file = folder / (identity(name) + ".json")
    if folder.is_symlink() or folder.is_junction() or file.is_symlink() or file.is_reserved() or not file.is_file():
        raise ValueError(_SOURCE_HELP)
    try:
        data = load(file.read_text(encoding="utf-8-sig"))
    except (ValueError, OSError) as exc:
        raise ValueError("승인된 입력 자료를 읽을 수 없습니다. 파일과 형식을 확인하세요.") from exc
    if not isinstance(data, dict) or not data.get("action"):
        raise ValueError(_SOURCE_HELP)
    return data


def _check_external(desk, values):
    own = set(_FUNDS) | {key.upper() for key in getattr(desk, "catalog", ())}
    own.update(code for fund in _FUNDS.values() for code in fund[:2])
    kr_codes = set()
    for value in values:
        if not isinstance(value, str) or value.strip().casefold() in {"", "unknown", "n/a", "unverified", "미확인"}:
            raise ValueError(_SOURCE_HELP)
        upper = normalize("NFKC", value).strip().upper()
        tokens = re.findall("[A-Z0-9]+", upper)
        kr_codes.update(t.removeprefix("A") for t in tokens if _KR_CODE.fullmatch(t))
        if (upper in own or own.intersection(tokens)
                or re.search(r"(?<![A-Z])(?:ACE|KINDEX)(?![A-Z])|한국\s*투자\s*신탁\s*운용"
                             r"|KOREA\s*INVESTMENT\s*(?:TRUST\s*)?MANAGEMENT"
                             r"|(?<![A-Z0-9])P(?:[789]|1[01])-", upper)):
            raise ValueError(_OWN_PRODUCT)
    if kr_codes and (kr_codes & own or kr_codes & house_patterns.verified_symbols(desk)):
        raise ValueError(_OWN_PRODUCT)


def check_reference(desk, text):
    """Screen free-text peer references separately from internal brand-fit notes."""
    _check_external(desk, [text])


def _check_origin(desk, origin, idea, periods):
    if not isinstance(origin, dict) or origin.get("universe_kind") != "equity":
        raise ValueError(_SOURCE_HELP)
    required(origin, " ".join(_ORIGIN))
    required(idea, "peer_id benchmark_id input_ref")
    values = [*origin.values(), idea["peer_id"], idea["benchmark_id"], idea["input_ref"]]
    if not isinstance(periods, list) or not periods:
        raise ValueError("검증할 기간별 종목군이 필요합니다.")
    for period in periods:
        if not isinstance(period, dict) or not isinstance(period.get("stocks"), list) or not period["stocks"]:
            raise ValueError("기간별 종목 목록을 확인하세요.")
        values.append(period.get("source_ref"))
        for stock in period["stocks"]:
            if not isinstance(stock, dict) or not stock:
                raise ValueError("종목 행을 확인하세요.")
            values.extend((stock.get("security_id"), stock.get("issuer_id")))
    _check_external(desk, values)


def submit_study(desk, owner, data):
    path = _lab_path(desk)
    row = _submission(desk, owner, data, study_form())
    if not all(row[k] for k in _REQUIRED):
        raise ValueError("전략 연구에서 누락된 검증 항목을 보완하세요.")
    check_reference(desk, row["reference"])
    exp = identity(data["experiment_id"])
    request = _source(desk, data["source"])
    idea = request.get("idea")
    if (request.get("action") != "study" or not isinstance(idea, dict) or not idea.get("signal")
            or not isinstance(idea.get("data_kind"), str)
            or idea.get("data_kind") not in _KINDS):
        raise ValueError(_SOURCE_HELP)
    origin = request.pop("identity", None)
    _check_origin(desk, origin, idea, request.get("periods"))
    if not all(k in idea for k in ("currency", "as_of", "periods_per_year", "aum")):
        raise ValueError("연구 자료의 통화, 기준 시각, 연간 구간 수와 목표 규모를 확인하세요.")
    refs = idea.get("resource_refs", [])
    if not isinstance(refs, list) or any(not isinstance(r, str) or r.startswith(("draft-", "idea-version-", "origin-"))
                                         for r in refs):
        raise ValueError("연구 자료의 버전 참조를 확인하세요.")
    _check_external(desk, refs)
    kind = idea["data_kind"]
    if path.exists() and any(lab_log.history(path, k, exp) for k in _KINDS if k != kind):
        raise ValueError("다른 자료 구분에서 사용한 실험 ID입니다.")
    request["experiment_id"] = exp
    idea.update(idea_id=data["idea_id"], theme=row["title"], hypothesis=row["rule"],
                counterargument=row["counterargument"], next_check=row["next_check"],
                resource_refs=[*refs, f'idea-version-{row["version"]}', _draft_ref(row),
                               "origin-" + lab_log.digest(origin), "source-" + data["source"]])
    result = lab.execute(path, kind, owner, request)
    label = "실패 사유를 기록했습니다." if result["status"].endswith("failed") else "검증 결과를 기록했습니다."
    return {**result, "message": f"{exp} · {label} 전략 검증에서 실험 ID를 확인하세요."}


def _studies(desk, key, row):
    if not _team(desk) or not _lab_path(desk).exists():
        return []
    return [s for kind in _KINDS for s in lab.research(_lab_path(desk), kind).values()
            if s["idea"]["idea_id"] == key and _draft_ref(row) in s["idea"].get("resource_refs", [])]


def _experiment(studies, exp):
    matches = [s for s in studies if s["experiment_id"] == exp]
    if len(matches) != 1:
        raise ValueError("이 제안 버전에 연결된 실험 ID를 확인하세요.")
    return matches[0]


def submit_method(desk, owner, data):
    path = _lab_path(desk)
    row = _submission(desk, owner, data, method_form(), ("source", "reason"))
    exp = identity(data["experiment_id"])
    study = _experiment(_studies(desk, data["idea_id"], row), exp)
    method = identity(data["method_id"])
    action = data["operation"]
    if (not isinstance(action, str) or action not in _OPERATIONS
            or method not in study["methods"] or owner != study["owner"]):
        raise ValueError("실험 담당자와 검토 단계, 방법론 ID를 확인하세요.")
    idea = study["idea"]
    if action in ("oos", "forward"):
        if study.get("freeze", {}).get("method_id") != method:
            raise ValueError("해당 실험에서 고정한 방법론을 선택하세요.")
        request = _source(desk, data.get("source"))
        origin = request.pop("identity", None)
        if (request.get("action") != action or request.get("experiment_id") != exp
                or "origin-" + lab_log.digest(origin) not in idea["resource_refs"]
                or request.get("method_id", method) != method):
            raise ValueError("등록한 실험과 같은 종목군, 비교 기준, 검토 단계의 자료를 선택하세요.")
        _check_origin(desk, origin, idea, request.get("periods"))
    else:
        if data.get("source"):
            raise ValueError("방법론을 검토할 때는 검증 자료 이름을 비우세요.")
        request = {"action": action, "experiment_id": exp, "method_id": method,
                   "reason": product_ideas._text(data.get("reason"), 2048, label="검토 사유")}
    result = lab.execute(path, idea["data_kind"], owner, request)
    label = "실패 이력" if result["status"].endswith("failed") else _OPERATIONS[action]
    return {**result, "message": f"{exp} · {label} 기록을 확인하세요."}


def _choices(ideas):
    rows = [(_e(row["title"]), f'<code class="ref-id">{_e(key)}</code>', version, _e(row["owner"]),
             " · ".join(label for k, label in _REQUIRED.items() if not row[k]) or "필수 항목 작성")
            for key, versions in ideas.items() for version, row in reversed(versions.items())]
    if not rows:
        return '<p class="notice">아이디어 발굴에서 이름과 투자자에게 줄 이점을 적고 초안을 저장하세요.</p>'
    return ('<p class="intro">상단에서 아이디어 ID와 제안 버전을 지정하세요. 버전을 비우면 최신 제안을 엽니다.</p>'
            + _table(["아이디어", "아이디어 ID", "버전", "작성자", "실험 전 확인"], rows, prose=(0, 4)))


def _citation(source):
    if not isinstance(source, dict) or source.get("kind") == "demo":
        return ""
    title = _e(source.get("title"))
    if source.get("kind") == "candidate":
        return f'<p class="caption">아이디어 후보　{title} · 버전　<code>{_e(source["version"])}</code></p>'
    try:
        # Reuse the inbox's strict HTTPS host and path checks on output as well as intake.
        url = idea_inbox._metadata({"title": source.get("title"), "url": source.get("url")})["url"]
    except ValueError:
        title += " · 원문 주소 확인 필요"
    else:
        title = f'<a href="{_e(url)}" target="_blank" rel="noopener noreferrer">{title}</a>'
    preview = f' · 자동 초안　<code>{_e(source["preview_ref"])}</code>' if source.get("preview_ref") else ""
    return (f'<p class="caption">노션 원문　{title} · 수정 {_e(source.get("edited_at"))}{preview}<br>'
            f'원본 ID　{_e(source.get("source_id"))} · 버전　<code>{_e(source.get("version"))}</code></p>')


def basket_names(basket):
    return ", ".join(f'{m["name"]} ({m["symbol"]})' for m in basket["members"])


def _strategy(row, versions):
    names, out = "", ""
    if basket := row.get("basket"):
        from . import theme_markets
        names = basket_names(basket)
        quarterly = basket.get("method") == "stock_pc1_quarterly"
        weighted = quarterly or basket.get("method") == "stock_pc1_weighted"
        optimized = weighted and basket["weighting"] == "optimized"
        title = "추적오차 최적화 바스켓" if optimized else "동일비중 바스켓"
        region = theme_markets.market(basket["snapshot"])
        interval = periods.LABELS[basket["window"]]
        if region != "us":
            interval = f'{basket["window"]}거래일 · KRW'
        out += _section(title, f'{_e(basket["as_of"])} · SVD {interval}')
        if region != "us":
            info = theme_markets.describe(region)
            out += _line("수익률 기준", _e(info["basis"]))
            out += _line("1요인 부호 기준", _e(info["benchmark"]))
        if weighted or basket.get("method") == "stock_pc1":
            out += _line("비중 조정", "분기 리밸런싱" if quarterly else "매일")
            labels = {m["symbol"]: f'{m["name"]} ({m["symbol"]})' for m in basket["members"]}
            out += _line("대표 종목", _e(" · ".join(labels.get(s, s) for s in basket["seeds"])))
            out += _line("선정 시 추적오차 · 연환산", f'{basket["tracking_error"]:.2%}')
            if weighted:
                alternate = ("동일비중", "equal_te") if optimized else ("최적화", "optimized_te")
                out += _line(f"{alternate[0]} 추적오차 · 연환산", f'{basket[alternate[1]]:.2%}')
                pairs = list(zip(basket["members"], basket["weights"], strict=True))
                actual = sum(w for m, w in pairs if m["symbol"] in basket["seeds"])
                out += _line("대표 종목 합산 비중", f'{actual:.2%}')
                out += _line("최적화 시 대표 종목 설정 비중", f'{basket["seed_pct"]}%')
                out += _table(["종목", "비중"], [(_e(labels[m["symbol"]]), f"{w:.2%}") for m, w in pairs])
            diagnostic = (_line("관측 기간", f'{_e(basket["start"])} ~ {_e(basket["as_of"])}')
                          + _line("시장과 1요인 상관", f'{basket["market_corr"]:.3f}')
                          + _line("분석 대상", f'{basket["eligible"]:,}종목'))
            out += _details("종목 SVD", diagnostic)
        if not weighted:
            out += f'<p>{_e(names)}</p>'
        identifiers = [(_e(m["name"]), _e(m["symbol"]), _e(m["mic"]), _e(m["isin"]), m["listing_id"])
                       for m in basket["members"]]
        out += _details("종목 식별자와 시세 출처", _table(["종목", "티커", "시장", "ISIN", "상장 ID"], identifiers)
                        + f'<code>{_e(basket["snapshot"])}</code>')
    out += "".join(_section(title) + f'<p>{_e(row[key])}</p>' for key, title in _OUTLINE.items()
                   if row.get(key) and not (key == "assets" and row[key] == names))
    if row.get("brand"):
        out += _section("자사 브랜드 적합성과 상품 중복", "전략 검증과 수요 평가에서 제외")
        out += f'<p>{_e(row["brand"])}</p>'
    earlier = [v for v in versions if v < row["version"]]
    if earlier:
        prev = versions[max(earlier)]
        fields = {"title": "아이디어 이름", **_OUTLINE, "brand": "자사 브랜드 적합성과 상품 중복"}
        changes = [[label, f'<div class="detail">{_e(prev.get(k) or "미작성")}</div>']
                   for k, label in fields.items() if prev.get(k) != row.get(k)]
        if changes:
            out += _details(f'{prev["version"]}차에서 달라진 항목', _table(["항목", "수정 전"], changes, prose=(1,)))
    return out


def _verdict(desk, key, row):
    records = [r for r in review_history(desk) if r["idea_id"] == key and r["draft_ref"] == _draft_ref(row)]
    out = _section("제안 검토 이력", f"{len(records)}건 · 최신순")
    if not records:
        return out + '<p class="notice">검토 기록 추가에서 실험 전에도 보류, 보완 요청, 개발 제안 또는 기각 사유를 남길 수 있습니다.</p>'
    for note in reversed(records):
        kind = "독립 검토" if note["independent"] else "작성자 판단"
        target = f' · 실험 {_e(note["study_id"])}의 {note["study_seq"]}번 기록까지' if note.get("study_id") else ""
        out += (f'<section class="panel"><h3>{_VERDICTS[note["verdict"]]} · {kind}</h3>'
                f'<small>{_e(note["actor"])} · {_e(note["recorded_at"])}{target}</small><p>{_e(note["rationale"])}</p>'
                f'<small>다음 확인</small><p>{_e(note["next_check"])}</p></section>')
    return out


def _study(study, slug):
    idea = study["idea"]
    out = _section(_e(study["experiment_id"]), _KINDS[idea["data_kind"]])
    out += _line("모지수 · 비교 상품", _e(idea["benchmark_id"]) + " · " + _e(idea["peer_id"]))
    out += _line("자료 기준 시각", _e(idea["as_of"])) + _line("실험 등록 시각", _e(study["registration"]["recorded_at"]))
    if slug == "validation":
        out += lab_render._ideas(study)
        out += _details("검증 결과를 읽는 기준", "<p>누적 회전율은 최초 편입을 제외한 편도 합계입니다. "
                        "과적합 진단에는 계산 후 탈락한 후보도 포함합니다. 실패한 후보는 수익률을 비워 둡니다.</p>")
        out += _details("후보별 비용과 제약", lab_render._design(study, "all"), expanded=True)
        out += _details("성과와 과적합 진단", lab_render._robustness(study, "all"))
    elif slug == "incubation":
        if idea["data_kind"] == "historical":
            out += '<p class="notice">과거 자료로 재현한 결과입니다. 등록 이후의 모의 성과와 구분하세요.</p>'
        if "freeze" not in study:
            out += '<p class="notice">실험 진행에서 방법론 ID와 선택 근거를 적어 방법론을 고정하세요. 다른 후보는 탈락 처리됩니다.</p>'
        elif "retired" not in study:
            operation = "모의 운용 관측 반영" if "oos" in study else "미사용 구간 검증"
            out += f'<p class="notice">실험 진행에서 {operation}을 선택하고 고정한 방법론 ID와 승인된 자료 이름을 입력하세요.</p>'
        out += lab_render._forward(study)
    elif study["forward"]:
        out += lab_render._launch([study])
    else:
        out += '<p class="notice">등록 후 관측이 없어 출시 시점 판단을 보류합니다.</p>'
    return out + _details("실험 이력과 실패 사유", lab_render._trials(study, "all"))


def _selection(slug, params):
    if (slug not in _PAGES or not isinstance(params, dict)
            or params.keys() - {"idea_id", "version", "experiment_id", "theme"}
            or any(not isinstance(params.get(k, ""), str) for k in ("idea_id", "experiment_id"))
            or params.get("theme", "") not in ("", "dark", "light")):
        raise ValueError("개발 화면의 입력 항목을 확인하세요.")
    return (params.get("idea_id", "").strip(), params.get("version", ""),
            params.get("experiment_id", "").strip(), params.get("theme", "dark"))


def _evaluation_reviews(desk, key, row, exp):
    ref = _draft_ref(row)
    reviews = []
    for note in reversed(review_history(desk)):
        if note["idea_id"] != key or note["draft_ref"] != ref:
            continue
        study = note["experiment_id"]
        if exp and study and study != exp:
            continue
        target = f'실험 {_e(study)} · {_e(note["study_seq"])}번 기록까지' if study else "제안 전체"
        kind = "독립 검토" if note["independent"] else "작성자 판단"
        reviews.append((target, _VERDICTS[note["verdict"]], f'{_e(note["actor"])} · {kind}',
                        _e(note["recorded_at"]), _e(note["rationale"]), _e(note["next_check"])))
    if not reviews:
        return ""
    return _details(f"판단 이력 · {len(reviews)}건", _table(
        ["대상", "판단", "검토자", "기록 시각", "근거와 반론", "다음 확인"], reviews, prose=(0, 4, 5)))


def _evaluation_scores(desk, key, row):
    from . import proposal_score

    scores = proposal_score.history(desk, key, row["version"])
    if not scores:
        return ""
    criteria = [list(c) for c in proposal_score.CRITERIA]
    latest = {r["actor"].casefold(): r["ratings"] for r in scores if r["criteria"] == criteria}
    out = ""
    if len(latest) > 1:
        columns = list(zip(*latest.values(), strict=True))
        points = proposal_score.total([median(ratings) for ratings in columns])
        out += _line(f"평가자 {len(latest)}명 · 최신 평가의 항목별 중앙값 기준",
                     f"{points} / 100점 · {proposal_score.band(points)}")
        out += _table(["항목", "배점", "중앙값", "최저~최고"],
                      [(label, f"{weight}%", f"{median(values):g}점", f"{min(values)}~{max(values)}점")
                       for (_, label, weight), values in zip(criteria, columns, strict=True)])
    out += "".join(proposal_score._evidence(score) for score in reversed(scores))
    return _details(f"제안 독립 평가 · {len(scores)}건", out)


def render_evaluation(desk, params):
    """Explorer evidence for one proposal revision and at most one linked study."""
    from . import theme_cases

    if not _team(desk):
        raise ValueError("검증과 판단은 비공개 연구 환경에서만 조회할 수 있습니다.")
    key, version, exp, theme = _selection("validation", params)
    if type(version) not in (str, int):
        raise ValueError("제안 버전을 확인하세요.")
    if not key:
        return render(desk, "validation", params)
    selected = theme_cases.selected(desk, "validation", {**params, "idea_id": key})
    if selected is not None:
        return selected
    versions = _ideas(desk).get(key, {})
    row = _select(versions, max(versions, default=0) if version == "" else version)
    studies = _studies(desk, key, row)
    if exp:
        studies = [_experiment(studies, exp)]
    out = _section("검증과 판단", product_ideas._version(row))
    if len(studies) == 1:
        study = studies[0]
        out += _study(study, "validation")
        if "freeze" in study:
            out += _details("미사용 구간과 모의 운용", lab_render._forward(study))
        if study["forward"] and "retired" not in study:
            out += _details("출시 검토", lab_render._launch([study]))
    else:
        out += _line(_e(row["title"]), "실험을 선택하세요." if studies else "등록된 실험 없음")
    out += _evaluation_scores(desk, key, row) + _evaluation_reviews(desk, key, row, exp)
    return _page(out, theme)


def render(desk, slug, params):
    key, version, exp, theme = _selection(slug, params)
    overview = ""
    if _team(desk):
        from . import theme_cases
        if key:
            selected = theme_cases.selected(desk, slug, {**params, "idea_id": key})
            if selected is not None:
                return selected
        elif not version and not exp:
            overview = theme_cases.overview(desk, slug)
    ideas = _ideas(desk)
    out = f'<header class="titleline"><div><div class="kicker">신상품 개발</div><h1>{_PAGES[slug]}</h1></div></header>'
    if not key and not version and not exp:
        return _page(out + f'<p class="notice">{_GUIDE[slug]}</p>' + overview + _choices(ideas), theme)
    versions = ideas.get(key, {})
    row = _select(versions, max(versions, default=0) if version == "" else version)
    out += _section(_e(row["title"]), product_ideas._version(row))
    out += f'<code class="ref-id">{_e(key)}</code>'
    if _team(desk):
        out += _citation(row.get("source"))
    missing = [label for k, label in _REQUIRED.items() if not row[k]]
    if missing:
        out += '<p class="notice alert">실험 등록 전 보완할 항목　' + " · ".join(missing) + '</p>'
    if slug == "strategy":
        if exp:
            raise ValueError("전략 연구는 제안 버전으로 조회하세요.")
        return _page(out + _strategy(row, versions), theme)
    studies = _studies(desk, key, row)
    if exp:
        studies = [_experiment(studies, exp)]
    if slug == "verdict":
        from . import proposal_score
        out += _strategy(row, versions) + proposal_score.render(desk, key, row["version"]) + _verdict(desk, key, row)
    if slug in ("validation", "incubation") and _team(desk):
        folder = _lab_path(desk).parent / "study_inputs"
        names = [] if folder.is_symlink() or folder.is_junction() else sorted(
            p.stem for p in folder.glob("*.json") if not p.is_symlink() and p.is_file())
        hint = "연구 자료 목록　" + _e(" · ".join(names)) if names else _SOURCE_HELP
        out += f'<p class="notice">{hint}</p>'
    if not studies and slug != "verdict":
        out += '<p class="notice">이 버전에 등록된 실험이 없습니다. 전략 검증에서 자료와 실험 등록 여부를 확인하세요.</p>'
    return _page(out + "".join(_study(s, slug) for s in studies), theme)
