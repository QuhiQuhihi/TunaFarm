"""FINOS native HTML widgets and forms. Research spans funds; never inherit the ETF filter."""
from . import lab_demo
from .analysis import identity, required
from .lab import execute, live_rows, research
from .workspace import load

_TABS = {
    "design": ("지수 설계", (("ideas", "아이디어와 투자 가설", 10), ("methods", "방법론과 운용 제약", 17))),
    "validation": ("백테스트와 검증", (("robustness", "성과와 과최적화 진단", 16), ("trials", "실험 이력과 탈락 사유", 12))),
    "incubation": ("모의 운용과 출시", (("forward", "모의 운용 추이", 15), ("launch", "출시 후보와 시점 검토", 13))),
}
SLUGS = {slug for _, rows in _TABS.values() for slug, _, _ in rows}


def _field(key, label, options=(), value=""):
    result = {"type": "text", "paramName": key, "label": label, "description": label, "value": value}
    if options:
        result.update(options=[{"label": name, "value": code} for code, name in options], value=None)
    return result


def _form(slug, title, description, fields):
    return {"type": "form", "paramName": "form", "label": title, "description": description,
            "endpoint": "tuna-farm/research/" + slug,
            "inputParams": [_field("experiment_id", "실험 ID"), *fields,
                            {"type": "button", "paramName": "confirm", "label": title,
                             "description": description, "value": True}]}


def _forms(demo, sources):
    forms = {"methods": _form("methods", "방법론 검토", "고정 시 다른 후보는 탈락 처리됩니다. 고정한 버전은 수정할 수 없습니다.",
                              [_field("method_id", "방법론 ID"),
                               _field("action", "검토 구분", [("reject", "탈락"), ("freeze", "모의 검증용 고정"),
                                                           ("retire", "고정한 방법론 중단")]),
                               _field("reason", "판단 근거")]),
             "trials": _form("trials", "독립 검토", "다른 담당자의 실험에 검토를 추가합니다.",
                             [_field("reason", "검토 의견"), _field("limits_ref", "한도 문서 대조 완료 시에만 버전 참조 입력")])}
    if demo or sources:
        inputs = [_field("idea_id", "아이디어 ID · 재실험 시 유지"), _field("title", "아이디어 이름"),
                  _field("signal", "종목 선정 기준", [("quality", "수익성"), ("value", "가치"),
                                                   ("momentum", "모멘텀")]),
                  _field("aum", "목표 운용 규모 · 기준 통화", value="1000000000" if demo else ""),
                  _field("hypothesis", "투자 가설"), _field("counterargument", "반론"),
                  _field("next_check", "다음 확인 사항")]
        if sources:
            inputs.insert(0, _field("source", "승인된 입력 묶음", [(k, k) for k in sources]))
        forms["ideas"] = _form("ideas", "아이디어 실험", "27가지 방법론을 생성하고 실패와 탈락을 함께 기록합니다.", inputs)
    if demo:
        forms["forward"] = _form("forward", "합성 기간 진행", "고정 후 표본 외 검증을 한 번 실행하고 모의 운용을 진행하세요.",
                                 [_field("action", "진행 단계", [("oos", "미사용 24일 검증"),
                                         ("forward", "모의 운용"), ("assess", "출시 검토 기록")]),
                                  _field("count", "모의 운용 시 누적 일수", value="35")])
    return forms


def install(connector, sources):
    forms = _forms(connector.demo, sources)
    for key, (name, rows) in _TABS.items():
        layout, top = [], 0
        for slug, title, height in rows:
            wid = "tuna_farm_lab_" + slug
            params = [_field("experiment", "실험 ID 필터 · 전체는 빈칸")]
            if slug in ("methods", "trials", "robustness"):
                params.append(_field("status", "결과 필터", [("all", "전체"), ("rejected", "탈락"),
                                     ("failed", "실패"), ("scored", "계산 완료")]))
                params[-1]["value"] = "all"
            if slug in forms:
                params.append(forms[slug])
            connector.definitions[wid] = {
                "name": title, "description": f"{name} · {title} · 검토 대기",
                "category": "Tuna Farm ETF", "subCategory": name, "endpoint": "finos/lab/" + slug,
                "type": "html", "params": params, "gridData": {"w": 40, "h": height},
                "source": ["Tuna Farm"], "exportable": False, "disableRetrievalForCopilot": True}
            layout.append({"i": wid, "x": 0, "y": top, "w": 40, "h": height, "state": {"params": {}}})
            top += height
        connector.templates[0]["tabs"][key] = {"id": key, "name": name, "layout": layout}


def read_sources(paths, kind):
    sources = {}
    for path in paths:
        data = load(path.read_text(encoding="utf-8-sig"))
        name = identity(path.stem)
        if (name in sources or data["idea"]["data_kind"] != kind or not data["periods"]
                or data["action"] != "study" or "methods" in data):
            raise ValueError("기준 자료의 형식·구분·이름을 확인하세요.")
        sources[name] = data
    return sources


def submit(connector, slug, actor, data):
    form = _forms(connector.demo, connector.lab_sources).get(slug)
    if not form or not isinstance(data, dict) or data.get("confirm") is not True:
        raise ValueError("연구 작업 확인 필요")
    if data.keys() - {f["paramName"] for f in form["inputParams"]}:
        raise ValueError("지원하지 않는 연구 입력")
    fields = {}
    for name, value in data.items():
        if name == "confirm":
            continue
        if not isinstance(value, str) or len(value) > 2048 or "\0" in value:
            raise ValueError("문자열 입력을 확인하세요.")
        fields[name] = value.strip()
    exp = identity(fields.get("experiment_id"))
    request = fields
    path, kind = connector.desk.db, connector.data_kind
    if slug == "ideas":
        required(fields, "title signal hypothesis aum counterargument next_check idea_id")
        idea_id = identity(fields["idea_id"])
        aum = float(fields["aum"].replace(",", ""))
        if connector.demo:
            request = lab_demo.study(exp, fields["title"], fields["signal"], aum, idea_id=idea_id)
        else:
            base = connector.lab_sources.get(fields.get("source"))
            if base is None:
                raise ValueError("허용된 자료를 선택하세요.")
            request = {**base, "experiment_id": exp, "idea": {**base["idea"], "idea_id": idea_id,
                       "signal": fields["signal"], "theme": fields["title"], "aum": aum}}
        request["idea"].update({k: fields[k] for k in ("hypothesis", "counterargument", "next_check")})
    elif slug == "trials":
        request["action"] = "review"
    elif slug == "methods":
        if fields.get("action") not in ("freeze", "reject", "retire"):
            raise ValueError("검토 구분을 선택하세요.")
    elif slug == "forward":
        study = research(path, kind).get(exp)
        if not study or "freeze" not in study:
            raise ValueError("고정된 실험 ID가 필요합니다.")
        action = fields.get("action")
        if action == "oos":
            request = lab_demo.sample_step(exp, action, lab_demo.TRAIN, lab_demo.OOS)
        elif action == "forward":
            count = int(fields.get("count", ""))
            n = len(live_rows(study))
            if not n < count <= 365:
                raise ValueError("현재 일수보다 크고 365 이하의 누적 일수를 입력하세요.")
            request = lab_demo.sample_step(exp, action, lab_demo.TRAIN+lab_demo.OOS+n, count-n)
        elif action == "assess" and study["forward"]:
            stamp = study["forward"][-1]["as_of"]
            request = {"action": action, "experiment_id": exp, "as_of": stamp,
                       "market": lab_demo.market(stamp), "history_ref": "synthetic-no-launches", "history": []}
        else:
            raise ValueError("진행 단계와 모의 운용 이력을 확인하세요.")
    reply = execute(path, kind, actor, request)
    if reply["status"].endswith("failed"):
        raise ValueError("실패 이력을 저장했습니다. " + reply.get("reason", "실험 기록을 확인하세요."))
    message = "연구 기록을 저장했습니다. 관련 위젯을 새로고침하세요."
    if "methods" in reply:
        message = f"방법론 {reply['methods']}건 · 탈락 {reply['rejected']}건 · 실패 {reply['failed']}건"
    return {**reply, "message": exp+" · "+message}
