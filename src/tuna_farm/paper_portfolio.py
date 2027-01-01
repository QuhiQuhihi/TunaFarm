"""Prospective KRW portfolios. Decisions are sealed before a subsequent eligible close."""

import math
from copy import deepcopy
from datetime import timedelta, timezone

from . import index_engine, index_study
from .analysis import instant

KST = timezone(timedelta(hours=9))
BOOKS = ("selected", "simple")


def session(stamp):
    return instant(stamp).astimezone(KST).date().isoformat()


def _positive(row, key, day):
    value = row[key].get(day)
    if not index_study._positive(value):
        raise ValueError(f'{day} {row["name"]} 시세·거래대금 확인 필요')
    return value


def _returns(panel, book, previous, day):
    values = {}
    for key in book["weights"]:
        row = panel["rows"].get(key)
        if not row or row["identifier"] != book["identifiers"][key]:
            raise ValueError(f"{day} {key} 상장 식별자 확인 필요")
        values[key] = _positive(row, "prices", day) / _positive(row, "prices", previous) - 1
    return values


def _ace(panel, day, previous=None):
    if not index_study._positive(panel["ace"].get(day)):
        raise ValueError(f"{day} ACE 수정종가 누락")
    return panel["ace"][day] / panel["ace"][previous] - 1 if previous else 0.


def _liquidity(prior, target, adv):
    stocks = {key: {"return": 0., "adv": adv[key]} for key in target.keys() | prior.keys()}
    return index_engine._evaluate(index_study.ASSUMPTIONS, stocks, prior, target)[0]


def _seal(data, rule, book, stamp):
    panel = data["panel"]
    today = session(stamp)
    end = panel["dates"][-1]
    eligible = {day: b for day, b in data["baskets"].items() if day <= end
                and instant(b.get("available_at") or b["captured"]) <= instant(stamp)}
    if not eligible or end > today or instant(data["meta"]["available_at"]) > instant(stamp):
        raise ValueError("아직 이용할 수 없는 공시 또는 시세입니다.")
    frame = index_study._universe(panel, eligible, len(panel["dates"]))
    prior = book["weights"]
    weights = index_study._weights(rule, frame, prior)
    names, ids, adv = {}, {}, {}
    for key in sorted(prior.keys() | weights.keys()):
        row = panel["rows"][key]
        names[key], ids[key] = row["name"], row["identifier"]
        if not ids[key] or (key in prior and book["identifiers"][key] != ids[key]):
            raise ValueError("편입 종목 식별자 변경")
        adv[key] = _positive(row, "adv", end)
    return {"signal": end, "after": today, "sealed_at": stamp, "basket": frame["day"],
            "basket_hash": eligible[frame["day"]]["digest"], "weights": weights, "adv": adv,
            "names": names, "identifiers": ids, "estimate": _liquidity(prior, weights, adv),
            "eligible": frame["eligible_weight"], "excluded": frame["excluded"]}


def start(data, rule, stamp):
    index_study.label(rule)
    state = {"as_of": data["panel"]["dates"][-1], "last": None, "cutoff": session(stamp)}
    for key, method in (("selected", rule), ("simple", "simple")):
        book = state[key] = {"weights": {}, "age": 0, "identifiers": {}, "names": {}, "method": method}
        book["pending"] = _seal(data, method, book, stamp)
    return state


def _close(panel, book, previous, day):
    returns = _returns(panel, book, previous, day)
    gross = math.fsum(w * returns[k] for k, w in book["weights"].items())
    if not math.isfinite(gross) or gross <= -1:
        raise ValueError("비정상 모의 수익률")
    drift = {k: w * (1 + returns[k]) / (1 + gross) for k, w in book["weights"].items()}
    plan = book["pending"]
    costs = {"cost_bps": 0., "turnover": 0., "days": 0., "stress_days": 0., "bottleneck": None}
    executed = None
    if plan and day > plan["after"]:
        weights = plan["weights"]
        for key in drift.keys() | weights.keys():
            row = panel["rows"].get(key)
            if not row or row["identifier"] != plan["identifiers"][key]:
                raise ValueError(f"{day} {key} 편입 식별자 확인 필요")
            _positive(row, "prices", day)
            if drift.get(key, 0) != weights.get(key, 0):
                _positive(row, "amounts", day)
        costs = _liquidity(drift, weights, plan["adv"])
        executed = plan
        book.update(weights=weights, names=plan["names"], identifiers=plan["identifiers"], age=1, pending=None)
    else:
        book.update(weights=drift, age=book["age"]+1)
    # Mark the old holdings to the close, then charge the new allocation at that close.
    net = (1 + gross) * (1 - costs["cost_bps"] / 10000) - 1
    return {"gross": gross, "net": net, "returns": returns, "execution": executed,
            **{k: costs[k] for k in ("cost_bps", "turnover", "days", "stress_days", "bottleneck")}}


def _check_history(panel, observations):
    """Check realized price relatives, allowing proportional rebasing after corporate actions."""
    if not observations:
        return
    expected = [row["day"] for row in observations]
    actual = [day for day in panel["dates"] if expected[0] <= day <= expected[-1]]
    if expected != actual:
        raise ValueError("과거 평가일 변경 · 기존 기록 유지")
    previous = None
    for row in observations:
        day = row["day"]
        if abs(row["ace"] - _ace(panel, day, previous)) > 1e-8:
            raise ValueError(f"{day} ACE 과거 수익률 정정 · 재검토 필요")
        for key in BOOKS:
            for sid, value in row[key]["returns"].items():
                src = panel["rows"].get(sid)
                if not src or abs(_positive(src, "prices", day) / _positive(src, "prices", previous) - 1 - value) > 1e-8:
                    raise ValueError(f"{day} {sid} 과거 수익률 정정 · 재검토 필요")
        previous = day


def advance(data, state, observations, stamp):
    """Mark newly available sessions only. A late refresh cannot backdate a new decision."""
    panel, meta = data["panel"], data["meta"]
    if (meta["end"] != panel["dates"][-1] or meta["end"] < state["as_of"]
            or meta["end"] > session(stamp) or instant(meta["available_at"]) > instant(stamp)):
        raise ValueError("시세 발행일 또는 관측일 역전")
    _check_history(panel, observations)
    current = deepcopy(state)
    rows = []
    for day in panel["dates"]:
        if day <= max(state["as_of"], state["cutoff"]):
            continue
        previous = current["last"]
        row = {"day": day, "ace": _ace(panel, day, previous)}
        for key in BOOKS:
            row[key] = _close(panel, current[key], previous, day)
        rows.append(row)
        current.update(last=day, as_of=day)
    if rows:
        for key in BOOKS:
            book = current[key]
            interval = 20 if key == "simple" else int(book["method"][3:])
            if book["pending"] is None and book["age"] >= interval:
                book["pending"] = _seal(data, book["method"], book, stamp)
                if book["age"] > interval:
                    rows[-1][key]["delay"] = book["age"] - interval
    return current, rows


def performance(rows):
    if not rows:
        return None
    selected = [row["selected"] for row in rows]
    return {"from": rows[0]["day"], "to": rows[-1]["day"], "intervals": len(rows)-1,
            "net": index_study._path([s["net"] for s in selected]),
            "gross": index_study._path([s["gross"] for s in selected]),
            "ace": index_study._path([r["ace"] for r in rows]),
            "simple": index_study._path([r["simple"]["net"] for r in rows]),
            "cost_bp": math.fsum(s["cost_bps"] for s in selected),
            "turnover": math.fsum(s["turnover"] for s in selected) * 100,
            "stress_days": max(s["stress_days"] for s in selected),
            "delays": sum(s.get("delay", 0) for s in selected)}
