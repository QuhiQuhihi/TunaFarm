"""Index studies and immutable decisions. Never submit orders or publish an index."""
import re
import sqlite3
from datetime import UTC, datetime
from math import fsum, prod
from statistics import mean

from .analysis import identity, instant, number, required
from .lab_log import append, digest, history

VERSION = "lab-1.1"
ERRORS = (KeyError, ValueError, TypeError, AttributeError, ArithmeticError, IndexError)


def _cutoff(value, kind):
    stamp = instant(value)
    if kind != "synthetic" and stamp > datetime.now(UTC):
        raise ValueError("미래 기준 시각을 사용할 수 없습니다.")
    return stamp


def _reason(exc):
    return f"{type(exc).__name__} · {str(exc)[:500]}"


def _cum(rows, key):
    return prod(1+r[key] for r in rows)-1


def summary(rows):
    if not rows:
        raise ValueError("수익률 없음")
    nav = peak = 1
    drawdown = 0
    for row in rows:
        nav *= 1+row["net"]
        peak = max(peak, nav)
        drawdown = min(drawdown, nav/peak - 1)
    return {"n": len(rows), "from": rows[0]["start_at"], "to": rows[-1]["at"],
            **{key: _cum(rows, key) for key in ("net", "gross", "benchmark", "peer", "simple")},
            "max_drawdown": drawdown, "cost_bps_sum": fsum(r["cost_bps"] for r in rows),
            "turnover": fsum(r["turnover"] for r in rows if not r["launch"]),
            "stress_days": max(r["stress_days"] for r in rows),
            "days": max(r["days"] for r in rows),
            "exposure": mean(r["signal_exposure"] for r in rows),
            "max_issuer_weight": max(r["max_issuer_weight"] for r in rows),
            "max_sector_weight": max(r["max_sector_weight"] for r in rows)}


def _idea(data, kind):
    idea = dict(data)
    identity(idea["idea_id"])
    idea.setdefault("family_id", idea["idea_id"])
    identity(idea["family_id"])
    required(idea, "theme hypothesis counterargument next_check benchmark_id peer_id "
                   "hedge_policy currency basis input_ref")
    if idea["data_kind"] != kind or not re.fullmatch("[A-Z]{3}", idea["currency"]):
        raise ValueError("자료 구분 또는 통화 불일치")
    _cutoff(idea["as_of"], kind)
    if not number(idea["aum"], 0):
        raise ValueError("목표 운용 규모는 양수여야 합니다.")
    if type(idea["periods_per_year"]) is not int or not 1 <= idea["periods_per_year"] <= 366:
        raise ValueError("기간 빈도 확인 필요")
    if idea.get("limits"):
        required(idea, "limits_ref")
    allowed = {"theme", "hypothesis", "counterargument", "next_check", "signal", "benchmark_id", "peer_id",
               "hedge_policy", "currency", "basis", "input_ref", "family_id", "idea_id", "data_kind", "as_of",
               "limits", "limits_ref", "aum", "periods_per_year", "participation", "cost_bps", "model",
               "prompt_version", "resource_refs"}
    if set(idea) - allowed:
        raise ValueError("연구 입력 항목 확인 필요")
    return idea


def _studies(events):
    studies = {}
    for row in events:
        exp = row["experiment_id"]
        event = row["event"]
        if event == "registered":
            studies[exp] = {"experiment_id": exp, "idea": row["idea"], "owner": row["actor"],
                            "registration": row, "methods": {}, "events": [], "forward": []}
        s = studies[exp]
        s["events"].append(row)
        if event == "proposed":
            s["methods"][row["method_id"]] = {
                "method": row["method"], "status": "pending", "trial_id": exp + "/" + row["method_id"]}
        elif event in ("started", "failed", "scored", "rejected"):
            s["methods"][row["method_id"]].update(row, status=event)
        elif event == "forward":
            s["forward"].append(row)
        elif event == "retired":
            s["retired"] = row
            s["methods"][row["method_id"]].update(status="rejected", reason=row["reason"])
        elif event in ("freeze", "oos", "assessment", "outcome", "statistics", "design_failed", "recalculated"):
            s[event] = row
    return studies


def _trial_hash(method, excess):
    # JSON distinguishes 0 from 0.0. These fields are real-valued rule parameters.
    rule = {k: v for k, v in method.items() if k != "method_id"}
    for k in ("cap", "min_adv"):
        rule[k] = float(rule[k]) or 0.0
    return digest([rule, excess])


def _sensitivity(study):
    """Use paired results only. Hold the universe, cost basis and other rules fixed."""
    m = study["methods"]
    completed = {mid: t for mid, t in m.items() if "summary" in t}
    for t in completed.values():
        r = t["summary"]
        limits = study["idea"].get("limits", {})
        anchors = [(limits[name] * study["idea"]["aum"] / r[field], name) for name, field in
                   (("max_days", "days"), ("max_stress_days", "stress_days"))
                   if name in limits and r[field] > 0]
        t["capacity_aum"] = min(anchors)[0] if anchors else None
        t["binding_limit"] = min(anchors)[1] if anchors else None
        pairs = []
        for other, alt in completed.items():
            changed = [key for key, value in t["method"].items()
                       if key != "method_id" and value != alt["method"][key]]
            if len(changed) == 1:
                a = alt["summary"]
                pairs.append({"method_id": other, "rule": changed[0], "net_delta": a["net"]-r["net"],
                              "cost_delta_bps": a["cost_bps_sum"]-r["cost_bps_sum"],
                              "exposure_delta": a["exposure"]-r["exposure"]})
        t["alternatives"] = pairs


def _series(studies, study):
    """All comparable, selected and unselected, observed strategies in the declared family."""
    from .research_stats import evaluate

    group = study["idea"]["family_id"]
    series, lookup, warnings = {}, {}, []
    attempted = failed = pending = rejected = 0
    for s in studies.values():
        if s["idea"]["family_id"] != group:
            continue
        if s["registration"]["comparison"] != study["registration"]["comparison"]:
            warnings.append("같은 비교군의 자료·수익률 기준 불일치")
            continue
        if "design_failed" in s or not s["methods"]:
            warnings.append("방법론 생성 미완료")
        for mid, t in s["methods"].items():
            attempted += 1
            if "excess" not in t:
                if t["status"] == "failed":
                    failed += 1
                else:
                    pending += 1
                continue
            rejected += t["status"] == "rejected"
            # Replaying the same rules on the same inputs adds no independent observation.
            key = _trial_hash(t["method"], t["excess"])
            series.setdefault(key, t["excess"])
            if s is study:
                lookup[mid] = key
    if pending:
        warnings.append("미완료 실험 포함")
    try:
        metrics = evaluate(series, study["idea"]["periods_per_year"])
    except ERRORS as exc:
        warnings.append(_reason(exc))
        metrics = {"trials": {}, "n_trials": len(series), "n_effective": None, "pbo": None}
    individual = metrics.pop("trials")
    metrics["trials"] = {mid: dict(individual[key]) for mid, key in lookup.items() if key in individual}
    metrics.update(attempted=attempted, failed=failed, pending=pending, rejected=rejected,
                   unique_scored=len(series), family_id=group, blocked=bool(warnings),
                   series_hash=digest(sorted(series)))
    if warnings:
        reason = " · ".join(dict.fromkeys(warnings))
        metrics.update(reason=reason, pbo=None, n_effective=None, cscv=None, walk_forward=None,
                       thresholds_periodic={}, mean_correlation=None, sharpe_std_periodic=None)
        for item in metrics["trials"].values():
            item.update(dsr=None, dsr_small_n=None, dsr_independent=None, reason=reason)
    return metrics


def research(path, kind):
    studies = _studies(history(path, kind))
    for s in studies.values():
        s["metrics"] = _series(studies, s)
        _sensitivity(s)
    return studies


def run_study(path, kind, owner, request):
    from .index_engine import backtest, generate

    exp = identity(request["experiment_id"])
    idea = _idea(request["idea"], kind)
    periods = request["periods"]
    base = {k: idea[k] for k in ("periods_per_year", "basis", "currency", "hedge_policy",
                                 "benchmark_id", "peer_id")}
    registration = {"idea": idea, "version": VERSION, "input_digest": digest(request),
                    "comparison": digest([periods, base]), "data_digest": digest(periods)}
    # Record intent before rule generation, including an invalid search specification.
    prior = history(path, kind, exp)
    if prior and prior[0]["version"] != VERSION:
        raise ValueError("다른 계산 버전의 실험입니다. 새 실험 ID가 필요합니다.")
    append(path, kind, exp, owner, [("register", "registered", registration)])
    try:
        methods = request["methods"] if "methods" in request else generate(idea)
        if not isinstance(methods, list) or not 1 <= len(methods) <= 500:
            raise ValueError("방법론 목록은 1~500건이어야 합니다.")
        ids = [identity(m["method_id"]) for m in methods]
        if len(set(ids)) != len(ids):
            raise ValueError("방법론 ID 중복")
    except ERRORS as exc:
        reason = _reason(exc)
        append(path, kind, exp, owner, [("design", "design_failed", {"reason": reason})])
        return {"experiment_id": exp, "status": "design_failed", "reason": reason}
    append(path, kind, exp, owner, [("proposal:"+mid, "proposed", {"method_id": mid, "method": m})
                                    for mid, m in zip(ids, methods, strict=True)])
    old = history(path, kind, exp)
    done = {r["method_id"] for r in old if r["event"] in ("scored", "failed")}
    for mid, m in zip(ids, methods, strict=True):
        if mid in done:
            continue
        key = {"method_id": mid}
        append(path, kind, exp, owner, [("start:"+mid, "started", key)])
        try:
            result = backtest(idea, m, periods)
            rows = result["rows"]
            if len(rows) != len(periods) or [r["at"] for r in rows] != [p["at"] for p in periods]:
                raise ValueError("기간 누락 또는 날짜 불일치")
            excess = [r["excess"] for r in rows]
            scored = {**key, "summary": summary(rows), "state": result["state"],
                      "excess": excess, "violations": result["violations"],
                      "trial_hash": _trial_hash(m, excess),
                      "result_digest": digest(result)}
            batch = [("result:"+mid, "scored", scored)]
            if result["violations"]:
                batch.append(("reject:"+mid, "rejected",
                              {**key, "reason": " · ".join(result["violations"][:4])}))
        except (*ERRORS, RuntimeError) as exc:
            batch = [("result:"+mid, "failed", {**key, "reason": _reason(exc)})]
        append(path, kind, exp, owner, batch)
    studies = _studies(history(path, kind))
    study = studies[exp]
    if "statistics" not in study:
        metrics = _series(studies, study)
        append(path, kind, exp, owner, [("statistics", "statistics", {"metrics": metrics})])
    return {"experiment_id": exp, "status": "completed" if any(
            "excess" in t for t in study["methods"].values()) else "failed",
            "methods": len(methods), **{label: sum(t["status"] == label for t in study["methods"].values())
                                       for label in ("scored", "failed", "rejected")}}


def _steps(s, action, request):
    from .index_engine import advance

    choice = s["freeze"]
    idea = s["idea"]
    prior = s["forward"][-1] if s["forward"] else None
    if action == "oos":
        if prior or "oos" in s:
            raise ValueError("검증 구간은 방법론 고정 후 한 번만 사용합니다.")
        state = s["methods"][choice["method_id"]]["state"]
        after = instant(state["at"])
    else:
        if "oos" not in s or s["oos"]["violations"]:
            raise ValueError("고정한 방법론의 표본 외 검증 및 제약 확인이 필요합니다.")
        state = prior["state"] if prior else None
        after = instant((prior or s["oos"])["state"]["at"])
        if idea["data_kind"] == "live" and not prior:
            after = max(after, instant(s["oos"]["recorded_at"]))
    cutoff = _cutoff(request["as_of"], idea["data_kind"])
    if cutoff < instant((prior or s.get("oos") or idea)["as_of"]):
        raise ValueError("분석 기준 시점 역전")
    periods = request["periods"]
    if not isinstance(periods, list) or not periods or instant(periods[0]["start_at"]) < after:
        raise ValueError("이전 분석 이후의 연속된 기간이 필요합니다.")
    rows, violations = [], []
    for p in periods:
        result = advance({**idea, "as_of": request["as_of"]},
                         s["methods"][choice["method_id"]]["method"], p, state)
        state = result["state"]
        rows.extend(result["rows"])
        violations.extend(result["violations"])
    if instant(rows[-1]["at"]) > cutoff:
        raise ValueError("기준 시각 이후 관측")
    return {"rows": rows, "state": state, "as_of": request["as_of"], "summary": summary(rows),
            "violations": list(dict.fromkeys(violations)), "method_id": choice["method_id"]}


def live_rows(s):
    return [r for entry in s["forward"] for r in entry["rows"]]


def _assessment(s, request):
    from .launch_research import assess

    rows = live_rows(s)
    current = summary(rows)
    cutoff = _cutoff(request["as_of"], s["idea"]["data_kind"])
    if cutoff < instant(s["forward"][-1]["as_of"]) or (
            "assessment" in s and cutoff < instant(s["assessment"]["as_of"])):
        raise ValueError("모의 운용보다 이른 출시 검토")
    if any(e["event"] == "forward_failed" and e["seq"] > s["forward"][-1]["seq"] for e in s["events"]):
        raise ValueError("미해결 모의 운용 오류를 먼저 확인하세요.")
    choice = s["freeze"]
    metrics = choice["metrics"]
    idea = s["idea"]
    market = request["market"]
    market_history = request["history"]
    reviewed = idea["data_kind"] == "synthetic" or any(
        e["event"] == "review" and e.get("limits_ref") == idea.get("limits_ref")
        and instant(e["recorded_at"]) <= cutoff for e in s["events"])
    candidate = {"idea_id": idea["idea_id"], "as_of": request["as_of"], "currency": idea["currency"],
                 "observations": len(rows), "net_return": current["net"],
                 "benchmark_return": current["benchmark"],
                 "violations": [v for f in s["forward"] for v in f["violations"]],
                 "reviewed_limits": bool(idea.get("limits_ref") and idea.get("limits") and reviewed),
                 "dsr": metrics["trials"].get(choice["method_id"], {}).get("dsr"), "market": market}
    decision = assess(candidate, market_history)
    if idea["data_kind"] == "historical":
        decision.update(status="hold", priority=None, timing=None, reason="과거 재현 자료입니다.")
    if s["oos"].get("reused"):
        decision.update(status="hold", priority=None, timing=None, reason="비교군에서 이미 확인한 검증 기간입니다.")
    return {"candidate": candidate, "decision": decision, "history_digest": digest(market_history),
            "history_n": len(market_history), "as_of": request["as_of"], "live_to": current["to"]}


def _act(path, studies, s, actor, request):
    action = request["action"]
    if action == "review":
        if identity(actor).casefold() == s["owner"].casefold():
            raise ValueError("독립 검토자는 다른 담당자로 지정하세요.")
        required(request, "reason")
        body = {"reason": request["reason"], "target_seq": s["events"][-1]["seq"]}
        if request.get("limits_ref"):
            if request["limits_ref"] != s["idea"].get("limits_ref"):
                raise ValueError("운용 한도 문서 버전이 다릅니다.")
            body["limits_ref"] = request["limits_ref"]
        return body
    if s["owner"] != actor:
        raise ValueError("연구 담당자만 변경할 수 있습니다.")
    if action == "recalculate":
        required(request, "reason")
        return {"metrics": _series(studies, s), "reason": request["reason"]}
    if "retired" in s and action != "outcome":
        raise ValueError("중단한 방법론입니다. 새 실험으로 진행하세요.")
    if action == "retire":
        required(request, "reason method_id")
        if not s.get("freeze") or s["freeze"]["method_id"] != request["method_id"]:
            raise ValueError("고정한 방법론의 ID가 필요합니다.")
        return {"method_id": request["method_id"], "reason": request["reason"]}
    if action in ("freeze", "reject"):
        required(request, "reason")
        mid = identity(request["method_id"])
        if "freeze" in s or s["methods"].get(mid, {}).get("status") != "scored":
            raise ValueError("고정 전 제약을 통과한 방법론을 선택하세요.")
        body = {"method_id": mid, "reason": request["reason"]}
        if action == "freeze":
            metrics = _series(studies, s)
            if metrics["blocked"] or "statistics" not in s:
                raise ValueError("비교군 검증 보류 · " + metrics.get("reason", ""))
            body["metrics"] = metrics
        return body
    if "freeze" not in s:
        raise ValueError("방법론을 먼저 고정하세요.")
    if action in ("oos", "forward"):
        result = _steps(s, action, request)
        if action == "oos":
            check = result["summary"]
            result["reused"] = [
                other["experiment_id"] for other in studies.values()
                if other["idea"]["family_id"] == s["idea"]["family_id"] and "oos" in other
                and instant(check["from"]) < instant(other["oos"]["summary"]["to"])
                and instant(other["oos"]["summary"]["from"]) < instant(check["to"])]
        return result
    if action == "assess":
        required(request, "history_ref")
        return {**_assessment(s, request), "history_ref": request["history_ref"]}
    if action == "outcome":
        from .journal import records
        from .launch_research import review_launch
        ref = identity(request["assessment_id"])
        frozen = next((e for e in s["events"] if e["event"] == "assessment" and e["request_id"] == ref), None)
        if not frozen:
            raise ValueError("원래 출시 검토 기록이 필요합니다.")
        _cutoff(request["as_of"], s["idea"]["data_kind"])
        try:
            run = next((r for r in records(path, kind="run", data_kind=s["idea"]["data_kind"])
                        if r["id"] == request["run_id"]), None)
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc):
                raise
            raise ValueError("운용 저널에 연결된 실행이 없습니다.") from exc
        if (not run or run["fund_id"] != request["actual"]["launch_id"] or run["failed_sections"]
                or run["currency"] != s["idea"]["currency"]
                or not instant(request["actual"]["launched_at"]) <= instant(run["as_of"]) <= instant(request["as_of"])):
            raise ValueError("상품·통화·시점이 일치하는 운용 기록이 필요합니다.")
        required(request, "finding counterargument next_check")
        return {**{k: request[k] for k in ("finding", "counterargument", "next_check", "run_id",
                                           "assessment_id", "as_of")},
                "case_id": run["case_id"], "comparison": review_launch(
                    frozen["decision"], request["actual"], request["as_of"], request.get("timing", "now"))}
    raise ValueError("지원하지 않는 연구 작업")


ACTIONS = {"study", "reject", "freeze", "oos", "forward", "assess", "review", "outcome",
           "retire", "recalculate"}


def execute(path, kind, actor, request):
    """One command. Replayed commands never mutate earlier observations or choices."""
    if not isinstance(request, dict) or request.get("action") not in ACTIONS:
        raise ValueError("연구 작업 확인 필요")
    action = request["action"]
    exp = identity(request["experiment_id"])
    if action == "study":
        return run_study(path, kind, actor, request)
    rid = identity(request["request_id"]) if "request_id" in request else digest(request)
    events = history(path, kind)
    studies = _studies(events)
    if exp not in studies:
        raise ValueError("실험 ID를 확인하세요.")
    s = studies[exp]
    meta = {"input_digest": digest(request), "request_id": rid, "version": VERSION}
    for event in s["events"]:
        if event.get("request_id") == rid:
            if meta["input_digest"] != event["input_digest"] or event["actor"] != actor:
                raise ValueError("이미 사용한 요청 ID입니다.")
            return {"experiment_id": exp, "status": event["event"], "replayed": True,
                    "reason": event.get("reason", "")}
    try:
        body = _act(path, studies, s, actor, request)
    except ERRORS as exc:
        if action not in ("oos", "forward", "assess", "outcome") or actor != s["owner"]:
            raise
        reason = _reason(exc)
        append(path, kind, exp, actor, [("request:"+rid, action+"_failed", {**meta, "reason": reason})])
        return {"experiment_id": exp, "status": action+"_failed", "reason": reason}
    event = {"reject": "rejected", "assess": "assessment",
             "retire": "retired", "recalculate": "recalculated"}.get(action, action)
    batch = [("request:"+rid, event, {**body, **meta})]
    if action == "freeze":
        for mid, t in s["methods"].items():
            if mid != body["method_id"] and t["status"] == "scored":
                batch.append(("reject:"+mid, "rejected", {"method_id": mid,
                              "reason": "다른 방법론 채택 · " + body["method_id"] + " · " + body["reason"]}))
    append(path, kind, exp, actor, batch, expected=s["events"][-1]["seq"],
           family_seq=events[-1]["seq"] if action in ("freeze", "oos", "recalculate") else None)
    return {"experiment_id": exp, "request_id": rid, "status": event}
