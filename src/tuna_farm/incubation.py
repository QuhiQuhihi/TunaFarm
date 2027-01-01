"""ACE pilot registry. A method can be enrolled once. Reads never advance a portfolio."""

import re

from . import (
    incubation_prices,
    index_research,
    index_study,
    lab_log,
    paper_portfolio,
)
from .analysis import identity, instant

VERSION = "paper-v1"
PILOT_EXAMPLES = {"469150": "W4R20", "483320": "M6R5"}
DEFAULT_MONTHLY = 500_000_000
DEFAULT_TARGET = 20_000_000_000


def key(ticker, rule):
    index_study.label(rule)
    return identity(f"P10-{ticker}-{rule}")


def _db(desk):
    return desk.idea_path.with_name("paper.sqlite")


def records(desk, identifier):
    path = _db(desk)
    return lab_log.history(path, "live", identifier) if path.is_file() else []


def _proposal(ref, manifest, tr, rule, source):
    ticker = manifest["ticker"]
    if (manifest["version"] != index_study.VERSION or manifest["settings"] != index_study.ASSUMPTIONS
            or ref != f"P9-{ticker}-{rule}-{index_study.VERSION}-{lab_log.digest(manifest)[:16]}"):
        raise ValueError("자료 버전과 지수 설계 ID를 확인하세요.")
    trial = tr["trials"][rule]
    if trial["status"] == "failed":
        raise ValueError("실패한 규칙은 모의 운용을 시작할 수 없습니다.")
    return {"ref": ref, "rule": rule, "origin": source, "manifest": manifest, "end": tr["end"],
            "dsr": tr["stats"]["trials"].get(rule, {}).get("dsr"),
            "design": {k: trial[k] for k in ("return", "loss", "stress_days", "turnover")}}


def design(desk, ticker, rule, ref=None):
    """A saved P9 version remains usable across releases. Never unlock a reserved period here."""
    index_study.label(rule)
    path = desk.idea_path.with_name("index_trials.sqlite")
    if ref and path.is_file():
        events = lab_log.history(path, "historical", "P9-" + ticker)
        for row in events:
            if row["event"] != "frozen" or row["ref"] != ref or row["rule"] != rule:
                continue
            checked = next((r for r in events if r["event"] == "checked" and r["seq"] > row["seq"]
                            and r["actor"] == row["actor"] and r["selection"] == row["selection"]), None)
            if not checked or checked["validation"]["selected"]["status"] == "failed":
                raise ValueError("저장한 설계의 검증 완료 여부를 확인하세요.")
            proposal = _proposal(ref, row["manifest"], row["train"], rule, "저장한 설계")
            proposal["selection"] = row["selection"]
            return proposal
    study = desk.index({"fund_id": ticker, "index_pick": rule[:2], "index_weight": rule[2], "index_every": rule[3:]})
    expected = index_research.ref(study, rule)
    if ref is not None and ref != expected:
        raise ValueError("현재 자료 또는 저장한 설계와 일치하는 P9 ID를 넣으세요.")
    return _proposal(expected, study["manifest"], study["train"], rule, "공개 설계안")


def _replay(inputs, proposal):
    # Only a pre-registration day beyond the public P9 cutoff. Never a forward observation.
    dates = inputs["panel"]["dates"]
    end = proposal["end"]
    if end not in dates or end >= dates[-1]:
        return None
    i = dates.index(end)
    result = index_study._attempt(proposal["rule"], inputs["panel"], inputs["baskets"], {}, i, i+1)
    if "net" not in result:
        return {"reason": result["reason"]}
    return {"start": end, "end": dates[i+1], "net": result["return"], "gross": result["gross"],
            "cost_bp": result["cost_bp"], "signal": result["events"][0]["signal"]}


def _read(desk, ticker):
    fund = desk._select(ticker, "monitor")["fund"]
    return incubation_prices.read(desk.markets.home, desk.idea_path.parent, fund, funds=desk.sources.funds)


def register(desk, owner, proposal, inputs):
    ticker, rule = proposal["manifest"]["ticker"], proposal["rule"]
    pid = key(ticker, rule)
    existing = records(desk, pid)
    if existing:
        if existing[0]["proposal"]["ref"] != proposal["ref"]:
            raise ValueError("같은 규칙이 다른 시점에 이미 등록됐습니다. 기존 P10 ID를 확인하세요.")
        return False
    stamp = lab_log.now()
    if inputs["meta"]["end"] < proposal["end"] or inputs["meta"]["end"] != inputs["panel"]["dates"][-1]:
        raise ValueError("설계 종료일까지의 시세를 확인하세요.")
    state = paper_portfolio.start(inputs, rule, stamp)
    body = {"model": VERSION, "proposal": proposal, "state": state, "meta": inputs["meta"],
            "replay": _replay(inputs, proposal)}
    return lab_log.append(_db(desk), "live", pid, owner, [("start", "enrolled", body)])


def _current(rows):
    if not rows or rows[0]["event"] != "enrolled" or rows[0]["model"] != VERSION:
        raise ValueError("등록한 P10 ID를 확인하세요.")
    root = rows[0]
    p = root["proposal"]
    if (p["manifest"]["settings"] != index_study.ASSUMPTIONS or p["manifest"]["version"] != index_study.VERSION
            or root["experiment_id"] != key(p["manifest"]["ticker"], p["rule"])):
        raise ValueError("고정한 설계와 계산 코드가 다릅니다.")
    return next(r for r in reversed(rows) if "state" in r)


def _observations(rows):
    return [day for row in rows for day in row.get("observations", [])]


def refresh(desk, owner, pid, rows):
    prior = _current(rows)
    last_check = next(r for r in reversed(rows) if r["event"] != "scenario")
    ticker = rows[0]["proposal"]["manifest"]["ticker"]
    latest = rows[-1]["seq"]
    try:
        inputs = _read(desk, ticker)
        stamp = lab_log.now()
        if instant(stamp) < instant(rows[-1]["recorded_at"]):
            raise ValueError("기록 시각 역전")
        state, new = paper_portfolio.advance(inputs, prior["state"], _observations(rows), stamp)
    except (ValueError, ArithmeticError, OSError) as exc:
        # A failed run must be recoverable without manufacturing an observation.
        failure = {"reason": str(exc) if isinstance(exc, ValueError) else "시세·공시 검증 실패"}
        if last_check["event"] != "blocked" or last_check["reason"] != failure["reason"]:
            lab_log.append(_db(desk), "live", pid, owner, [(f"gap-{latest}", "blocked", failure)], expected=latest)
        return "반영 보류 · 기존 비중과 관측 기록을 유지합니다."
    if not new and last_check["event"] != "blocked":
        return "등록 이후 반영할 새 평가일이 없습니다."
    body = {"state": state, "observations": new, "meta": inputs["meta"]}
    lab_log.append(_db(desk), "live", pid, owner, [(f"update-{latest}", "observed", body)], expected=latest)
    return f"평가일 {len(new)}개 반영 · {state['as_of']}"


def _amount(text):
    if not isinstance(text, str) or not text.strip() or len(text) > 12:
        raise ValueError("금액은 억 원 단위의 숫자로 입력하세요.")
    from decimal import Decimal

    if not re.fullmatch(r"-?[0-9]{1,5}(?:\.[0-9]{1,2})?", text.strip()) or abs(Decimal(text)) > 10_000:
        raise ValueError("금액은 억 원 단위로 소수 둘째 자리까지 입력하세요. 절댓값은 10,000 이하여야 합니다.")
    return int(Decimal(text) * 100_000_000)


def submit(desk, owner, data):
    identity(owner)
    if (not desk.with_study or not isinstance(data, dict) or data.get("save_record") is not True
            or data.keys() - {"paper_ref", "operation", "monthly", "target", "save_record"}):
        raise ValueError("모의 운용 입력과 저장 버튼을 확인하세요.")
    message = "설계를 등록하려면 P9 ID를, 등록한 설계를 갱신하려면 P10 ID를 입력하세요."
    try:
        ref = identity(data["paper_ref"].strip() if isinstance(data.get("paper_ref"), str) else "")
    except ValueError:
        raise ValueError(message) from None
    parts = ref.split("-")
    if len(parts) not in (3, 5) or parts[1] not in desk.catalog or parts[2] not in index_study.RULES:
        raise ValueError(message)
    ticker, rule = parts[1:3]
    pid = key(ticker, rule)
    rows = records(desk, pid)
    action = data.get("operation")
    if action == "start" and parts[0] == "P9" and len(parts) == 5:
        if rows and rows[0]["proposal"]["ref"] == ref:
            return {"message": f"{pid} · 이미 등록한 규칙입니다.", "id": pid}
        proposal = design(desk, ticker, rule, ref)
        register(desk, owner, proposal, _read(desk, ticker))
        message = "규칙 등록 완료 · 다음 평가일 종가부터 모의 운용합니다."
    elif ref == pid and action in ("update", "scenario"):
        _current(rows)
        if action == "update":
            message = refresh(desk, owner, pid, rows)
        else:
            monthly, target = _amount(data.get("monthly")), _amount(data.get("target"))
            if target <= 0:
                raise ValueError("목표 순자산은 양수로 입력하세요.")
            from .incubation_review import view

            snapshot = view(desk, {"fund_id": ticker, "index_pick": rule[:2], "index_weight": rule[2],
                                   "index_every": rule[3:]}, scenario={"monthly": monthly, "target": target})
            assumptions = {"monthly": monthly, "target": target,
                           "snapshot": {k: snapshot[k] for k in ("basis", "perf", "demand", "review")}}
            last = next((r for r in reversed(rows) if r["event"] == "scenario"), None)
            if not last or any(last.get(k) != v for k, v in assumptions.items()):
                seq = rows[-1]["seq"]
                lab_log.append(_db(desk), "live", pid, owner, [(f"case-{seq}", "scenario", assumptions)], expected=seq)
            message = "월 순유입과 목표 순자산 가정을 저장했습니다."
    else:
        raise ValueError(message)
    return {"message": f"{pid} · {message} ETF 전략 비교를 새로고침하세요.", "id": pid}


def batch(desk, *, enroll=False):
    """Explicit pilot enrollment or refresh of previously registered, public-only simulations."""
    if not desk.with_study:
        raise ValueError("ACE 공개 연구 전용입니다.")
    if enroll:
        for ticker, info in desk.catalog.items():
            rule = index_study.rule_for({}, info["strategy"] == "passive")
            for method in dict.fromkeys((rule, PILOT_EXAMPLES.get(ticker, rule))):
                pid = key(ticker, method)
                if not records(desk, pid):
                    proposal = design(desk, ticker, method)
                    register(desk, "public-pilot", proposal, _read(desk, ticker))
                yield pid, "공개 모의 포트폴리오 등록 확인"
    elif _db(desk).is_file():
        ids = [r["experiment_id"] for r in lab_log.history(_db(desk), "live") if r["event"] == "enrolled"]
        for pid in ids:
            yield pid, refresh(desk, "public-pilot", pid, records(desk, pid))
