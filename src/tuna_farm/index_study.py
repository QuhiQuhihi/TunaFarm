"""Fixed family of ACE-inspired research indices. Price paths never leave the local calculator."""

import math
from itertools import pairwise, product
from statistics import stdev

from . import index_engine, lab_log, research_stats

VERSION = "v1"
SIGNALS = {"L": "저변동", "M": "추세", "W": "공시 비중"}
WEIGHTS = {"E": "동일비중", "R": "순위 가중 상한 30%", "C": "순위 가중 상한 20%"}
INTERVALS = (5, 20)
ASSUMPTIONS = {"aum": 10_000_000_000, "participation": .10, "cost_bps": 10}
RULES = tuple(f"{s}{n}{w}{k}" for s, n, w, k in product(SIGNALS, (4, 6), WEIGHTS, INTERVALS))


def rule_for(params, passive):
    pick = params.get("index_pick", "default")
    weight = params.get("index_weight", "default")
    every = params.get("index_every", "20")
    if pick == "default":
        pick = "L6" if passive else "M6"
    if weight == "default":
        weight = "E" if passive else "R"
    if pick not in {r[:2] for r in RULES} or weight not in WEIGHTS or every not in ("5", "20"):
        raise ValueError("지수 규칙 확인 필요")
    return pick + weight + every


def label(rule):
    if rule not in RULES:
        raise ValueError("지수 규칙 확인 필요")
    return f"{SIGNALS[rule[0]]} {rule[1]}개 · {WEIGHTS[rule[2]]} · {rule[3:]}거래일"


def _method(rule):
    return {"signal": rule[0], "count": int(rule[1]), "weighting": "equal" if rule[2] == "E" else "rank",
            "cap": .2 if rule[2] == "C" else .3, "buffer": 0, "min_adv": 0, "rebalance": int(rule[3:])}


def _positive(value):
    return value is not None and math.isfinite(value) and value > 0


def _universe(panel, baskets, i):
    # Select at close i-1 using only the most recent sampled basket then available.
    days = panel["dates"]
    signal = days[i-1]
    stamp = max(day for day in baskets if day <= signal)
    eligible, skipped = {}, {}
    issues = panel["issues"].get(stamp, {})
    for item in baskets[stamp]["basket"]:
        key = item["security_id"]
        row = panel["rows"].get(key)
        if not row or key in issues or row["issue"]:
            skipped[key] = issues.get(key) or (row and row["issue"]) or "식별 미확인"
            continue
        values = [row["prices"].get(d) for d in days[i-21:i]]
        adv = row["adv"].get(signal)
        if len(values) != 21 or not all(map(_positive, values)) or not _positive(adv):
            skipped[key] = "과거 20개 수익률·거래대금 부족"
            continue
        changes = [b / a - 1 for a, b in pairwise(values)]
        eligible[key] = {"issuer_id": row["issuer"], "adv": adv, "W": item["weight"],
                         "M": values[-1] / values[0] - 1, "L": -stdev(changes)}
    return {"day": stamp, "signal": signal, "stocks": eligible, "excluded": skipped,
            "eligible_weight": math.fsum(r["W"] for r in eligible.values()),
            "basket_weight": math.fsum(r["weight"] for r in baskets[stamp]["basket"])}


def _weights(rule, universe, prior):
    eligible = universe["stocks"]
    if rule == "simple":
        # A single liquid line per eligible issuer, ignoring all ranking signals.
        representatives = {}
        for key in sorted(eligible, key=lambda k: (-eligible[k]["adv"], k)):
            representatives.setdefault(eligible[key]["issuer_id"], key)
        if not representatives:
            raise ValueError("동일비중 비교군 부족")
        return {key: 1 / len(representatives) for key in representatives.values()}
    method = _method(rule)
    if method["count"] * method["cap"] < 1:
        raise ValueError("발행사 4곳에 20%씩 배분하면 최대 80%입니다.")
    return index_engine._target(eligible, method, prior)


def _step(panel, i, prior, target):
    signal, day, end = panel["dates"][i-1:i+2]
    stocks = {}
    for key in sorted(prior.keys() | target.keys()):
        row = panel["rows"][key]
        delta = abs(prior.get(key, 0) - target.get(key, 0))
        adv = row["adv"].get(signal)
        if delta and not all(map(_positive, (adv, row["amounts"].get(day)))):
            raise ValueError(f'{day} {row["name"]} 거래대금 확인 필요')
        a, b = row["prices"].get(day), row["prices"].get(end)
        if not _positive(a) or (key in target and not _positive(b)):
            raise ValueError(f'{day} ~ {end} {row["name"]} 보유 구간 시세 부족')
        stocks[key] = {"adv": adv if delta else 1, "return": b / a - 1 if key in target else 0}
    return index_engine._evaluate(ASSUMPTIONS, stocks, prior, target)


def _path(values):
    path = [100.]
    peak, loss = 100., 0.
    for v in values:
        path.append(path[-1] * (1 + v))
        peak = max(peak, path[-1])
        loss = max(loss, 1 - path[-1] / peak)
    return {"return": path[-1] - 100, "loss": loss * 100, "path": path}


def _result(rule, rows, events, closing):
    net = [r["net"] for r in rows]
    gross = _path([r["gross"] for r in rows])["return"]
    stress = _path([r["net"] - r["cost_bps"]/10000 for r in rows])["return"]
    slow = max(rows, key=lambda r: r["days"])
    return {"rule": rule, "status": "review" if slow["stress_days"] > 1 else "computed",
            "net": net, **_path(net), "gross": gross, "double_cost": stress,
            "turnover": math.fsum(r["turnover"] for r in rows) * 100,
            "cost_bp": math.fsum(r["cost_bps"] for r in rows), "days": slow["days"],
            "stress_days": slow["stress_days"], "bottleneck": slow["bottleneck"],
            "capacity": ASSUMPTIONS["aum"]/slow["stress_days"] if slow["stress_days"] else None,
            "events": events, "closing": closing}


def _simulate(rule, panel, baskets, frames, start, stop, *, resume=None, offset=0):
    prior = {} if resume is None else resume.copy()
    interval = 20 if rule == "simple" else int(rule[3:])
    rows, events = [], []
    for i in range(start, stop):
        day = panel["dates"][i]
        reset = (i - start + offset) % interval == 0
        if reset:
            if i not in frames:
                frames[i] = _universe(panel, baskets, i)
            frame = frames[i]
            target = _weights(rule, frame, prior)
        else:
            target = prior
        result, prior = _step(panel, i, prior, target)
        rows.append(result)
        if reset:
            events.append({"day": day, "signal": frame["signal"], "basket": frame["day"], "weights": target,
                           "turnover": result["turnover"]*100, "cost_bp": result["cost_bps"],
                           "eligible": len(frame["stocks"]), "excluded": frame["excluded"],
                           "eligible_weight": frame["eligible_weight"], "basket_weight": frame["basket_weight"]})
    return _result(rule, rows, events, prior)


def _attempt(rule, *args, **kwargs):
    try:
        return _simulate(rule, *args, **kwargs)
    except (ValueError, ArithmeticError) as exc:
        return {"rule": rule, "status": "failed", "reason": str(exc)}


def _reference(panel, start, stop):
    prices = [panel["ace"].get(d) for d in panel["dates"][start:stop+1]]
    if not all(map(_positive, prices)):
        return {"status": "failed", "reason": "ACE 비교 시세 누락"}
    returns = [b / a - 1 for a, b in pairwise(prices)]
    return {"status": "computed", "net": returns, **_path(returns)}


def _stats(trials, ace):
    if ace["status"] == "failed":
        return {"reason": ace["reason"], "trials": {}, "pbo": None, "n_trials": 0}
    # Collapse identical realized training paths, while retaining every rule and failed attempt.
    keys, columns = {}, {}
    for code, trial in trials.items():
        if trial["status"] == "failed":
            continue
        excess = [x - y for x, y in zip(trial["net"], ace["net"], strict=True)]
        key = lab_log.digest(excess)
        keys[code] = key
        columns[key] = excess
    stats = research_stats.evaluate(columns, 252)
    stats["trials"] = {code: stats["trials"][key] for code, key in keys.items()}
    return stats


def train(panel, baskets):
    dates = panel["dates"]
    first = next((i for i, d in enumerate(dates) if i >= 20 and d >= min(baskets)), None)
    if first is None or len(dates)-first < 5:
        raise ValueError("시세 기간 부족")
    start = first + 1
    split = start + (len(dates)-1-start)*2//3
    frames = {}
    trials = {r: _attempt(r, panel, baskets, frames, start, split) for r in RULES}
    simple = _attempt("simple", panel, baskets, frames, start, split)
    ace = _reference(panel, start, split)
    return {"dates": dates[start:split+1], "start": start, "split": split, "end": dates[-1],
            "reserved": len(dates)-1-split, "trials": trials, "simple": simple, "ace": ace,
            "stats": _stats(trials, ace), "failed": sum(t["status"] == "failed" for t in trials.values())}


def validate(panel, baskets, train_result, rule):
    """Continue the fixed method without resetting either positions or the rebalance clock."""
    split, start, stop = train_result["split"], train_result["start"], len(panel["dates"])-1
    output = {"dates": panel["dates"][split:], "ace": _reference(panel, split, stop)}
    for key, code, saved in (("selected", rule, train_result["trials"][rule]),
                             ("simple", "simple", train_result["simple"])):
        output[key] = (saved if saved["status"] == "failed" else
                       _attempt(code, panel, baskets, {}, split, stop, resume=saved["closing"], offset=split-start))
    return output
