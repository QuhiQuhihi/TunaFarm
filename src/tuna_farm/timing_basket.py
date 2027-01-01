"""Read a saved theme or one development trial without opening a reserved input."""

import sqlite3
from contextlib import closing
from math import isfinite
from pathlib import Path

from . import development_workspace as development
from . import idea_inbox, index_engine, lab, product_ideas
from .analysis import identity, instant, number
from .lab_log import digest
from .workspace import load


def _connection(path):
    # lab_log.history initializes missing tables. This screen must never create a journal.
    if path.is_symlink() or path.is_junction():
        raise ValueError("팀 연구 원장의 위치를 확인하세요.")
    path = idea_inbox._private_path(path)
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True))


def _proposal(desk, key, version):
    path = Path(desk.idea_path)
    versions = {}
    if path.is_file():
        with _connection(path) as db:
            drafts = db.execute("""SELECT actor, recorded_at, body FROM lab_events
                WHERE data_kind='live' AND experiment_id=? AND event='draft' ORDER BY seq""", (key,))
            for n, (owner, stamp, body) in enumerate(drafts, 1):
                draft = load(body)
                if not draft.get("study"):
                    fields = (*product_ideas._FIELDS, "source", "brand", "market", "assets", "basket")
                    versions[n] = {**{k: draft[k] for k in fields if k in draft},
                                   "owner": owner, "recorded_at": stamp, "version": n}
    return development._select(versions, max(versions, default=0) if version == "" else version)


def _selection(path, key, draft, exp):
    ref = development._draft_ref(draft)
    choices = {}
    if path.is_file():
        with _connection(path) as db:
            db.execute("BEGIN")
            registrations = db.execute("""SELECT experiment_id, data_kind, body FROM lab_events
                WHERE event='registered' AND json_extract(body,'$.idea.idea_id')=? ORDER BY seq DESC""", (key,))
            for name, kind, body in registrations:
                idea = load(body)["idea"]
                refs = idea.get("resource_refs", [])
                if ref in refs and f'idea-version-{draft["version"]}' in refs:
                    if name in choices or kind not in development._KINDS or idea["data_kind"] != kind:
                        raise ValueError("실험 ID와 자료 구분을 확인하세요.")
                    choices[name] = kind
            if exp in choices:
                # Exclude the reserved results, commercial assumptions and reviews' free text.
                rows = db.execute("""SELECT seq, actor, recorded_at, event,
                    CASE WHEN event='review' THEN json_object('limits_ref',json_extract(body,'$.limits_ref'))
                         WHEN event='oos' THEN json_object('reused',json_extract(body,'$.reused'),
                                                           'violations',json_extract(body,'$.violations'))
                         ELSE body END FROM lab_events
                    WHERE data_kind=? AND experiment_id=? AND event IN
                    ('registered','proposed','started','scored','failed','rejected','retired','freeze',
                     'forward','forward_failed','oos','oos_failed','review') ORDER BY seq""", (choices[exp], exp))
                events = [{**load(body), "seq": seq, "experiment_id": exp, "actor": actor,
                           "recorded_at": stamp, "event": event} for seq, actor, stamp, event, body in rows]
                return list(choices), lab._studies(events)[exp]
    if exp:
        raise ValueError("제안 버전에 연결된 실험 ID를 확인하세요.")
    return list(choices), None


def _training(desk, study, trial):
    """Rebuild the registered training request and verify both the input and result versions."""
    idea, registration = study["idea"], study["registration"]
    refs = idea["resource_refs"]
    if not refs[-1].startswith("source-"):
        raise ValueError
    request = development._source(desk, refs[-1].removeprefix("source-"))
    if request["action"] != "study" or refs[-2] != "origin-" + digest(request.pop("identity")):
        raise ValueError
    request["experiment_id"] = study["experiment_id"]
    proposal = request["idea"]
    if proposal.get("resource_refs", []) != refs[:-4]:
        raise ValueError
    proposal.update({k: idea[k] for k in ("idea_id", "theme", "hypothesis", "counterargument",
                                         "next_check", "resource_refs")})
    if (digest(request) != registration["input_digest"]
            or digest(request["periods"]) != registration["data_digest"]
            or lab._idea(proposal, idea["data_kind"]) != idea):
        raise ValueError
    replay = index_engine.backtest(idea, trial["method"], request["periods"])
    if digest(replay) != trial["result_digest"] or replay["violations"]:
        raise ValueError
    return replay["rows"]


def _forward(study, method_id):
    """Use only committed forward batches, never concatenate training or reserved rows."""
    if ("oos" not in study or study["oos"]["violations"]
            or study.get("freeze", {}).get("method_id") != method_id):
        raise ValueError
    if study["idea"]["data_kind"] == "live":
        first = instant(study["forward"][0]["rows"][0]["start_at"])
        if any(first < instant(study[event]["recorded_at"]) for event in ("registration", "freeze", "oos")):
            raise ValueError
    for batch in study["forward"]:
        if (batch["method_id"] != method_id or batch["version"] != lab.VERSION
                or lab.summary(batch["rows"]) != batch["summary"]
                or instant(batch["rows"][-1]["available_at"]) > instant(batch["as_of"])):
            raise ValueError
    return lab.live_rows(study)


def _levels(rows):
    first = instant(rows[0]["start_at"])
    dates, levels, checks = [first.date().isoformat()], [100.0], {}
    previous = first
    for row in rows:
        start, end, known = (instant(row[k]) for k in ("start_at", "at", "available_at"))
        if (start != previous or not start < end or known != end
                or start.date() >= end.date() or dates[-1] != start.date().isoformat()):
            raise ValueError
        value = levels[-1] * (1 + number(row["net"], -1))
        if not isfinite(value) or value <= 0:
            raise ValueError
        levels.append(value)
        dates.append(end.date().isoformat())
        checks[dates[-1]] = (f'비용 {number(row["cost_bps"], 0):.1f}bp · '
                             f'거래대금 절반 가정 {number(row["stress_days"], 0):.2f}일'
                             if row["turnover"] else "조정 없음 · 편입 소요 일수 미측정")
        previous = end
    return dates, levels, checks


def _feasibility(study, rows):
    idea = study["idea"]
    reviewed = any(e["event"] == "review" and e.get("limits_ref") == idea.get("limits_ref")
                   and instant(e["recorded_at"]) <= instant(rows[-1]["at"])
                   for e in study["events"])
    if any(batch["violations"] for batch in study["forward"]) or study.get("oos", {}).get("violations"):
        reason = "제약 위반 확인 필요"
    elif not study["forward"] or idea["data_kind"] != "live":
        reason = "등록 후 모의 관측 필요"
    elif study["oos"].get("reused"):
        reason = "독립 검증 필요"
    elif not idea.get("limits") or not reviewed:
        reason = "운용 한도·독립 검토 필요"
    else:
        reason = "등록한 제약 내 관측 · 검토 대기"
    return (f'{reason} · 목표 {idea["aum"]:,.0f} {idea["currency"]} · '
            f'거래대금 절반 가정 최장 {max(r["stress_days"] for r in rows):.2f}일')


def read_basket(desk, idea_id, version, experiment_id, method_id=""):
    """Keep theme membership and its selection method apart from trial net returns."""
    path = development._lab_path(desk)  # Reject public or personal sessions before reading any files.
    try:
        key = identity(idea_id)
        exp = "" if experiment_id == "" else identity(experiment_id)
        method = "" if method_id == "" else identity(method_id)
    except ValueError:
        raise ValueError("아이디어·실험·방법론 ID 형식을 확인하세요.") from None
    if method and not exp:
        raise ValueError("방법론과 함께 실험 ID를 선택하세요.")
    try:
        draft = _proposal(desk, key, version)
        experiments, study = _selection(path, key, draft, exp)
    except (sqlite3.Error, OSError, KeyError, TypeError, AttributeError):
        raise ValueError("등록한 제안과 실험 원장을 확인하세요.") from None
    data = dict(name=draft["title"], version=draft["version"], experiments=experiments,
                method_id="", methods=[], dates=[], levels=[], currency="", basis="", hedge_policy="",
                feasibility="판단 보류", feasibility_history={}, issues=[], as_of="", stage="", data_kind="")
    issues = data["issues"]
    if draft.get("basket"):
        # This revision fixes the selection and its replay rule. When the user
        # chooses a trial, the trial's own rules and costs determine its levels.
        from .workflow_research import _basket_members
        try:
            _basket_members(draft["basket"])
        except ValueError:
            issues.append("저장한 바스켓의 구성과 선정 기준을 확인하세요.")
        else:
            data["theme_basket"] = draft["basket"]
        if not study:
            return data
    if not study:
        issues.append("실험 ID를 선택하세요." if experiments else "이 제안 버전에 등록된 실험이 없습니다.")
        return data
    idea = study["idea"]
    frozen = study.get("freeze", {}).get("method_id")
    methods = [mid for mid, trial in study["methods"].items()
               if trial["status"] == "scored" and (not frozen or mid == frozen)]
    data.update(methods=methods, currency=idea["currency"], basis=idea["basis"],
                hedge_policy=idea["hedge_policy"], data_kind=idea["data_kind"])
    if method and method not in methods:
        raise ValueError("이 실험에서 검증을 통과한 방법론 ID를 선택하세요.")
    if not methods:
        issues.append("검증을 통과한 활성 방법론이 없습니다. 전략 검증에서 실패·탈락 사유를 확인하세요.")
        return data
    if not method and len(methods) > 1:
        issues.append("분석할 방법론 ID를 선택하세요.")
        return data
    method = method or methods[0]
    forward = bool(study["forward"])
    kind = idea["data_kind"]
    phase = "등록 후 모의 운용" if kind == "live" else development._KINDS[kind] + " · 후속 관측"
    if not forward:
        phase = ("합성 자료" if kind == "synthetic" else "과거 재현") + " · 학습 구간"
    as_of = (study["forward"][-1] if forward else idea)["as_of"]
    data.update(method_id=method, stage=phase + " · 비용 차감", as_of=as_of)
    if study["registration"]["version"] != lab.VERSION:
        issues.append("등록 당시 계산 버전과 달라 시계열을 보류합니다.")
        return data
    if idea["periods_per_year"] <= 52:
        issues.append("주간·월간 자료는 일별 바스켓 국면에 사용할 수 없습니다.")
        return data
    latest = max(e["seq"] for e in study["events"] if e["event"] in ("registered", "oos", "forward"))
    if any(e["seq"] > latest and e["event"] in ("oos_failed", "forward_failed") for e in study["events"]):
        issues.append("미해결 검증 또는 모의 운용 오류가 있어 바스켓 분석을 보류합니다.")
        return data
    try:
        rows = _forward(study, method) if forward else _training(desk, study, study["methods"][method])
        if instant(rows[-1]["available_at"]) > instant(rows[-1]["at"]):
            issues.append("마지막 구간은 종가 시각 이후 공개되어 해당 날짜의 분석에서 제외했습니다.")
            rows = rows[:-1]
            if not rows:
                return data
        dates, levels, checks = _levels(rows)
        readiness = _feasibility(study, rows)
    except (*lab.ERRORS, OSError, RuntimeError):
        issues.append("등록 원본과 계산 결과의 일치 여부, 날짜 연속성 또는 자료 이용 시각을 확인하세요.")
        return data
    data.update(dates=dates, levels=levels, feasibility_history=checks, feasibility=readiness)
    return data
