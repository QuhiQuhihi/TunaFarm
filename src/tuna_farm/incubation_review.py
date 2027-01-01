"""Local launch review. AUM arithmetic, comparable launches and portfolio evidence stay separate."""
from . import incubation, index_study, lab_log, launch_research, paper_portfolio
from .analysis import instant
from .workspace import load

UNIT = 100_000_000


def money(amount):
    return "보류" if amount is None else f"{amount/UNIT:,.2f}억 원"


def _commercial(home, candidate, target):
    """Optional reviewed local cohort in the launch_research format, never a list of live funds alone."""
    path = home / "launch10" / (candidate["idea_id"] + ".json")
    baseline = launch_research.assess(candidate, [])
    if not path.is_file():
        return baseline, "청산 상품을 포함한 출시 이력과 유통 채널별 수요 근거가 없습니다."
    try:
        inputs = load(path.read_text(encoding="utf-8-sig"))
        if (inputs["idea_id"] != candidate["idea_id"] or inputs["currency"] != "KRW"
                or inputs["includes_closed"] is not True or not inputs["history_ref"].strip()
                or instant(inputs["available_at"]) > instant(candidate["as_of"])
                or inputs["market"]["target_aum"] != target or not isinstance(inputs["history"], list)):
            raise ValueError("비교군과 시점 확인 필요")
        review = inputs.get("limits")
        if (review and review["as_of_day"] == candidate["last_day"] and review["reviewer"].strip()
                and review["source"].strip() and review["aum"] == index_study.ASSUMPTIONS["aum"]
                and instant(review["available_at"]) <= instant(candidate["as_of"])
                and review["checked"] is True and isinstance(review["violations"], list)):
            candidate = {**candidate, "reviewed_limits": True,
                         "violations": candidate["violations"] + review["violations"]}
        result = launch_research.assess({**candidate, "market": inputs["market"]}, inputs["history"])
        result["source_digest"] = lab_log.digest(inputs)
        return result, result["reason"]
    except (ValueError, TypeError, AttributeError, KeyError, ArithmeticError, OSError):
        return baseline, "출시 이력의 대상·출처·시점·목표액을 확인하세요. 예측을 보류합니다."


def assess(home, pid, proposal, initial, perf, demand, problems):
    stress = max(initial["estimate"]["stress_days"], perf["stress_days"] if perf else 0)
    problems = list(problems)
    if stress > 1:
        problems.append("거래대금이 절반이면 하루 안에 비중 조정이 어렵습니다.")
    if perf and perf["delays"]:
        problems.append("조정 판단이 늦어진 구간이 있습니다.")
    n = perf["intervals"] if perf else 0
    candidate = {"idea_id": pid, "currency": "KRW", "as_of": lab_log.now(), "observations": n,
                 "last_day": perf["to"] if perf else None,
                 "net_return": perf["net"]["return"]/100 if n else None,
                 "benchmark_return": perf["ace"]["return"]/100 if n else None, "violations": problems,
                 "reviewed_limits": False, "dsr": proposal["dsr"]}
    result, reason = _commercial(home, candidate, demand["target"])
    checks = list(problems)
    if not n:
        checks.append("등록 후 관측한 수익률이 없습니다.")
    if not result["portfolio"]["reviewed_limits"]:
        checks.append("목표 운용 규모에서 비용과 유동성 한도를 독립 검토해야 합니다.")
    if proposal["dsr"] is None:
        checks.append("설계 단계의 다중 시행 보정 통계(DSR)가 부족합니다.")
    if result["status"] != "review":
        checks.append(reason)
    projections = []
    for scenario in result["scenarios"]:
        projections.append({"months": scenario["months"], "forecasts": {
            h: {k: row.get(k) for k in ("aum", "net_flow", "target_probability")}
            for h, row in scenario["forecasts"].items()}})
    return {"status": result["status"], "timing": result["timing"], "checks": list(dict.fromkeys(checks)),
            "reason": reason, "stress": stress, "capacity": demand["seed"]/stress if stress else None,
            "forecasts": projections, "source_digest": result.get("source_digest")}


def view(desk, params, *, scenario=None):
    from . import incubation_demand

    ticker = params.get("fund_id") or next(iter(desk.catalog))
    info = desk.catalog[ticker]
    rule = index_study.rule_for(params, info["strategy"] == "passive")
    pid = incubation.key(ticker, rule)
    rows = incubation.records(desk, pid)
    data = {"name": info["name"], "ticker": ticker, "rule": rule, "id": pid,
            "style": "패시브" if info["strategy"] == "passive" else "액티브", "registered": bool(rows)}
    if not rows:
        try:
            data["ref"] = incubation.design(desk, ticker, rule)["ref"]
        except (ValueError, KeyError, OSError):
            data["error"] = "설계 규칙이 성립하지 않거나 자료 버전이 바뀌었습니다. 저장한 설계를 확인하세요."
        return data
    root, current = rows[0], incubation._current(rows)
    history = incubation._observations(rows)
    initial = root["state"]["selected"]["pending"]
    perf = paper_portfolio.performance(history)
    cases = [{"monthly": r["monthly"], "target": r["target"], "at": r["recorded_at"],
              "snapshot": r.get("snapshot")} for r in rows if r["event"] == "scenario"]
    home = desk.idea_path.parent
    fund = desk._select(ticker, "monitor")["fund"]
    case = scenario or (cases[-1] if cases else {"monthly": incubation.DEFAULT_MONTHLY, "target": incubation.DEFAULT_TARGET})
    problems = []
    if next(r for r in reversed(rows) if r["event"] != "scenario")["event"] == "blocked":
        problems.append("관측 반영에 실패했습니다. 시세·공시와 변경 이력을 대조하세요.")
    latest = current["meta"]["end"]
    try:
        inputs = incubation._read(desk, ticker)
        latest = inputs["meta"]["end"]
        run_id = inputs["meta"].get("fund_run_id")
        if run_id and run_id != fund["run_id"]:
            fund = desk.sources.fund_view(ticker, "positions", run_id)
        problems.extend(inputs["meta"]["issues"])
        if latest > max(current["state"]["as_of"], current["state"]["cutoff"]):
            problems.append(f"{latest}까지 새 시세가 있습니다. 관측 반영이 필요합니다.")
        if latest < current["state"]["as_of"]:
            problems.append("시세 기준일이 이전 기록보다 빠릅니다.")
    except (ValueError, OSError, KeyError, ArithmeticError):
        problems.append("새 시세·공시를 검증하지 못해 마지막 기록을 표시합니다.")
    captures = desk.sources.funds / "captures"
    folder = captures / fund["run_id"]
    demand = incubation_demand.assess(fund, seed=index_study.ASSUMPTIONS["aum"], monthly=case["monthly"],
                                      target=case["target"], captures=folder if folder.is_dir() else captures / "ace-ai",
                                      history=desk.markets.home, reports=home / "demand10")
    proposal = root["proposal"]
    review = assess(home, pid, proposal, initial, perf, demand, problems)
    book = current["state"]["selected"]
    return {**data, "ref": proposal["ref"], "start": root["recorded_at"], "latest": latest,
            "basis": current["meta"]["end"], "design": proposal["design"], "origin": proposal["origin"],
            "initial": initial, "book": book, "perf": perf, "demand": demand, "review": review, "cases": cases,
            "problems": problems, "replay": root["replay"], "market": current["meta"]["market"],
            "observations": [{"day": r["day"], "net": r["selected"]["net"], "ace": r["ace"],
                              "turnover": r["selected"]["turnover"], "cost_bp": r["selected"]["cost_bps"],
                              "delay": r["selected"].get("delay", 0)} for r in history]}


def public_rows(data):
    # No portfolio records, user scenarios, demand estimates, IDs, draft text or realized numbers.
    result = {"기준 상품": data["name"], "운용 유형": data["style"], "공개 규칙": index_study.label(data["rule"])}
    if data["registered"]:
        perf = data["perf"]
        result.update({"모의 관측": "관측 있음" if perf and perf["intervals"] else "수익률 관측 전",
                       "유동성": "거래대금 감소 시 주의" if data["review"]["stress"] > 1 else "추가 검토",
                       "기준 ETF 좌수": data["demand"]["direction"],
                       "자료 상태": "입력 확인 필요" if data["problems"] else "확인한 공개 자료"})
    else:
        result["모의 관측"] = "미등록"
    return [result]


def summary(data):
    if not data["registered"]:
        return [data.get("error", "미등록 규칙입니다. 모의 운용 양식에서 P9 ID로 등록하세요.")]
    p, d, r = data["perf"], data["demand"], data["review"]
    lines = [f'등록 {paper_portfolio.session(data["start"])} · 최신 평가 자료 {data["basis"]}']
    if p and p["intervals"]:
        lines.append(f'{p["intervals"]}구간 · 비용 차감 {p["net"]["return"]:+.2f}% · '
                     f'ACE ETF {p["ace"]["return"]:+.2f}% · 전체 동일비중 {p["simple"]["return"]:+.2f}%')
    else:
        lines.append("등록 후 수익률 관측 전입니다. 과거 재현 결과를 합산하지 않았습니다.")
    lines.append(f'거래대금 절반 가정 시 최대 {r["stress"]:.2f}일 · 초기 규모 {money(d["seed"])}')
    lines.append(f'기준 ETF {d["date"]} · {d["direction"]} · 좌수 증감의 기말 NAV 환산액 {money(d["flow"])}')
    cases = " / ".join(money(c["base"]) for c in d["scenarios"])
    lines.append(f'월 순유입 {money(d["monthly"])} 가정 · 3·6·12개월 순자산 {cases} · 조건부 시나리오')
    lines.append(f'목표 {money(d["target"])}까지 12개월간 필요한 월 순유입 약 {money(d["scenarios"][-1]["required"])}')
    if r["timing"]:
        lines.append("검토 후보 " + r["timing"] + " · " + r["reason"])
    lines.extend(item for item in r["checks"] if item != "등록 후 관측한 수익률이 없습니다.")
    return lines
