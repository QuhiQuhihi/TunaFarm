"""Point-in-time equity ETF launch research. No scheduling, approvals or order actions."""

from calendar import monthrange
from collections import Counter
from datetime import UTC, timedelta
from math import isclose, sqrt
from re import fullmatch
from statistics import fmean

from .analysis import instant, number, required

MODEL = "launch-neighbors-v1"
HORIZONS = ("3", "6", "12")
FEATURES = ("peer_flow_rate", "momentum", "volatility", "competitors", "cost_bps")
METRICS = ("net_flow", "aum", "target_probability", "excess_return", "risk", "max_drawdown")
# Research sample requirements, not fund constraints.
K, MIN_TRAIN_MONTHS, MIN_TEST_MONTHS = 5, 10, 5


def _anniversary(start, months):
    year, month = divmod(start.month - 1 + months, 12)
    year += start.year
    day = min(start.day, monthrange(year, month + 1)[1])
    return start.replace(year=year, month=month + 1, day=day)


def _features(row):
    if type(row.get("competitors")) is not int:
        raise ValueError("competitors must be an integer")
    lower = (-float("inf"), -1, 0, 0, 0)
    return {k: number(row.get(k), bound) for k, bound in zip(FEATURES, lower, strict=True)}


def _fresh(market, cutoff):
    required(market, "cohort source observed_at available_at")
    observed, known = instant(market["observed_at"]), instant(market["available_at"])
    return observed <= known <= cutoff and cutoff - observed <= timedelta(days=31)


def _scenarios(market, cutoff):
    conditions = {0: _features(market)}
    for delay in market.get("delays", []):
        months = delay.get("months")
        if type(months) is not int or months <= 0 or months in conditions:
            raise ValueError("expected distinct positive delay months")
        # All delay assumptions must belong to the same frozen source and cutoff.
        if set(delay) != {"months", *FEATURES}:
            raise ValueError("provide only months and the five assumed market features")
        conditions[months] = _features(delay)
    return [{"timing": f"delay_{n}m" if n else "now", "months": n,
             "launch_at": _anniversary(cutoff, n).isoformat(),
             "features": conditions[n], "forecasts": {}} for n in sorted(conditions)]


def _cohort(history, candidate, cutoff):
    peers, excluded = {}, Counter()
    for row in history:
        required(row, "launch_id launched_at currency")
        start = instant(row["launched_at"])
        key = row["launch_id"]
        if start > cutoff:
            excluded["future_launch"] += 1
        elif key == candidate["idea_id"] or row.get("idea_id") == candidate["idea_id"]:
            excluded["own_launch"] += 1
        elif (row["currency"] != candidate["currency"]
              or row["market"]["cohort"] != candidate["market"]["cohort"]):
            excluded["different_basis"] += 1
        elif not _fresh(row["market"], start):
            excluded["stale_or_unavailable"] += 1
        elif key in peers:
            raise ValueError(f"duplicate launch_id {key}")
        else:
            peers[key] = {"id": key, "start": start, "month": start.astimezone(UTC).strftime("%Y-%m"),
                          "features": _features(row["market"]), "row": row}
    return sorted(peers.values(), key=lambda p: (p["start"], p["id"])), dict(excluded)


def _outcome(row, h, cutoff, target):
    """Use a single dated vintage per horizon. Never infer liquidation proceeds."""
    end = _anniversary(instant(row["launched_at"]), int(h))
    record = row.get("outcomes", {}).get(h)
    if end > cutoff or record is None:
        return None
    known = instant(record.get("available_at"))
    if known > cutoff:
        return None
    required(record, "source")
    if known < end or ("observed_at" in record and instant(record["observed_at"]) != end):
        raise ValueError(f"{row['launch_id']} {h}m outcome dates do not match the horizon")
    if type(record.get("closed")) is not bool:
        raise ValueError("each published outcome requires a closure indicator")
    values = {}
    for field, floor in (("net_flow", -float("inf")), ("aum", 0), ("excess_return", -float("inf")),
                         ("risk", 0), ("max_drawdown", -1)):
        value = record.get(field)
        if value is not None:
            values[field] = number(value, floor, 0 if field == "max_drawdown" else float("inf"))
    if record["closed"] and values.get("aum") != 0:
        raise ValueError("closed funds require confirmed zero AUM")
    if "aum" in values:
        values["target_probability"] = int(values["aum"] >= target)
    return {"known": known, "source": record["source"], "closed": record["closed"], "values": values}


def _neighbors(rows, features):
    """Equal-weight, range-scaled distances. Include every tie at the fifth distance."""
    scores = [0.0] * len(rows)
    for field, x in features.items():
        values = [r["features"][field] for r in rows]
        low, high = min(values), max(values)
        if not low <= x <= high:
            return []
        if high > low:
            for i, value in enumerate(values):
                scores[i] += ((x - value) / (high - low)) ** 2
    limit = sorted(scores)[K - 1]
    return [r for d, r in zip(scores, rows, strict=True) if d <= limit or isclose(d, limit)]


def _months(rows):
    return sorted({r["month"] for r in rows})


def _validate(rows, matured):
    """Freeze a single model before the last third of launch months."""
    months = _months(rows)
    split = months[2 * len(months) // 3] if months else None
    test = [r for r in rows if r["month"] >= split]
    # Exclude overlapping outcomes and late corrections from model fitting.
    train = [r for r in rows if r["month"] < split and r["known"] < test[0]["start"]]
    ready = len(_months(train)) >= MIN_TRAIN_MONTHS
    held = [(r, _neighbors(train, r["features"])) for r in test] if ready else []
    scored = [(r, group) for r, group in held if group]
    test_months = len(_months(r for r, _ in scored))
    metrics = {}
    for field in METRICS:
        binary = field == "target_probability"
        count = sum(field in r["values"] for r in rows)
        check = {"available": count, "loss": "brier" if binary else "mae", "validated": False}
        metrics[field] = check
        if len(rows) != matured:
            check["reason"] = "incomplete_cohort"
        elif count != len(rows):
            check["reason"] = "incomplete_metric"
        elif not ready or test_months < MIN_TEST_MONTHS:
            check["reason"] = "insufficient_sample"
        else:
            baseline = fmean(r["values"][field] for r in train)
            errors, naive = [], []
            for row, group in scored:
                prediction = fmean(r["values"][field] for r in group)
                actual = row["values"][field]
                errors.append(abs(actual - prediction) ** (2 if binary else 1))
                naive.append(abs(actual - baseline) ** (2 if binary else 1))
            loss, reference = fmean(errors), fmean(naive)
            check.update(model_error=loss, baseline_error=reference)
            if loss < reference and not isclose(loss, reference, abs_tol=1e-15):
                check["validated"] = True
            else:
                check["reason"] = "no_improvement"
    support = {k: [min(r["features"][k] for r in train), max(r["features"][k] for r in train)]
               for k in FEATURES} if ready else {}
    return {"split_month_utc": split, "train": len(train), "train_months": len(_months(train)),
            "support": support, "holdout_from": test[0]["start"].isoformat() if test else None,
            "holdout": len(test), "scored": len(scored), "scored_months": test_months,
            "purged": len(rows) - len(train) - len(test), "metrics": metrics}


def _forecast(rows, validation, scenario):
    result = dict.fromkeys(METRICS)
    if not any(item["validated"] for item in validation["metrics"].values()):
        return {**result, "reason": "unvalidated"}
    if any(not lo <= scenario["features"][k] <= hi
           for k, (lo, hi) in validation["support"].items()):
        return {**result, "reason": "outside_sample"}
    group = _neighbors(rows, scenario["features"])
    result["neighbors"] = [r["id"] for r in group]
    result["ranges"] = {}
    for field, check in validation["metrics"].items():
        if not check["validated"]:
            continue
        values = [r["values"][field] for r in group]
        result[field] = p = fmean(values)
        if field == "target_probability":
            # Wilson score bounds are a sensitivity check. Launches can be dependent.
            n, z = len(values), 1.96
            center = p + z*z / (2*n)
            width = z * sqrt(p * (1 - p) / n + z*z / (4*n*n))
            result["ranges"][field] = [max(0, (center - width) / (1 + z*z/n)),
                                       min(1, (center + width) / (1 + z*z/n))]
        else:
            result["ranges"][field] = [min(values), max(values)]
    return result


def _decision(result):
    if not result["portfolio"]["ready"]:
        return
    scenarios = result["scenarios"]
    if len(scenarios) < 2:
        result["reason"] = "비교할 연기 시나리오가 없습니다."
        return
    validation = result["validation"]["12"]
    if validation["available"] != validation["matured"]:
        result["reason"] = "출시 후 12개월이 지난 비교 상품의 결과가 누락됐습니다. 청산 상품을 포함해 확인하세요."
        return
    forecasts = [s["forecasts"]["12"] for s in scenarios]
    if any(f["target_probability"] is None for f in forecasts):
        result["reason"] = "12개월 목표 순자산 도달률을 비교할 표본이나 검증 근거가 부족합니다."
        return
    best = max(range(len(forecasts)), key=lambda i: forecasts[i]["target_probability"])
    lower = forecasts[best]["ranges"]["target_probability"][0]
    if any(f["ranges"]["target_probability"][1] >= lower
           for i, f in enumerate(forecasts) if i != best):
        result["reason"] = "12개월 목표 순자산 도달률의 불확실성 범위가 겹칩니다."
        return
    if any(f["excess_return"] is None or f["risk"] is None for f in forecasts):
        result["reason"] = "수요 외에 12개월 초과수익률과 위험을 검증해야 합니다."
        return
    dsr = result["portfolio"]["dsr"]
    if dsr is None:
        result["reason"] = "백테스트 DSR을 계산할 근거가 부족해 시점 순위를 보류합니다."
        return
    winner = forecasts[best]
    tradeoffs = []
    if any(f["excess_return"] > winner["excess_return"] for f in forecasts):
        tradeoffs.append("초과수익률이 더 낮습니다.")
    if any(f["risk"] < winner["risk"] for f in forecasts):
        tradeoffs.append("위험이 더 높습니다.")
    review = ("다른 시점에 비해 " + " ".join(tradeoffs) if tradeoffs else
              "투자자 성과와 위험을 별도 검토하세요.")
    result.update(status="review", timing=scenarios[best]["timing"],
                  priority=winner["target_probability"],
                  reason=f"12개월 목표 순자산 도달률 기준 검토안입니다. {review} "
                         f"백테스트 DSR({dsr:.1%})은 선택 편향을 점검하는 지표입니다.")


def assess(candidate: dict, history: list[dict]) -> dict:
    """Compare as-of market conditions with explicit delay assumptions. See docs/launch-research.md."""
    required(candidate, "idea_id currency as_of")
    cutoff = instant(candidate["as_of"])
    if not fullmatch("[A-Z]{3}", candidate["currency"]):
        raise ValueError("expected a three-letter currency")
    n = candidate["observations"]
    violations = candidate["violations"]
    if type(n) is not int or n < 0 or not isinstance(violations, list) or any(
            not isinstance(v, str) or not v.strip() for v in violations):
        raise ValueError("invalid observation count or violation list")
    if type(candidate["reviewed_limits"]) is not bool:
        raise ValueError("reviewed_limits must be boolean")
    dsr = candidate.get("dsr")
    if dsr is not None:
        number(dsr, 0, 1)
    net = number(candidate["net_return"], -1) if n else None
    parent = number(candidate["benchmark_return"], -1) if n else None
    ready = bool(n and candidate["reviewed_limits"] and not violations)
    portfolio = {"observations": n, "net_return": net, "benchmark_return": parent,
                 "excess_return": net - parent if n else None, "dsr": dsr,
                 "reviewed_limits": candidate["reviewed_limits"], "violations": list(violations),
                 "ready": ready}
    result = {"model": MODEL, "idea_id": candidate["idea_id"], "as_of": candidate["as_of"],
              "currency": candidate["currency"], "portfolio": portfolio, "review_status": "pending",
              "status": "watch" if ready else "hold", "timing": None, "priority": None,
              "reason": ("시장 자료가 없거나 기준 시점에 유효하지 않습니다." if ready else
                         "모의 운용 이력, 한도 근거와 위반 내역을 확인해야 합니다."),
              "scenarios": [], "validation": {}}
    market = candidate.get("market")
    if not market or not _fresh(market, cutoff):
        return result
    target = number(market.get("target_aum"), 0)
    if not target:
        raise ValueError("target_aum must be positive")
    peers, excluded = _cohort(history, candidate, cutoff)
    result.update(cohort=market["cohort"], target_aum=target, excluded=excluded,
                  market_source={k: market[k] for k in ("source", "observed_at", "available_at")},
                  scenarios=_scenarios(market, cutoff), comparable=len(peers))
    closed = set()
    for h in HORIZONS:
        rows, matured = [], 0
        for peer in peers:
            matured += _anniversary(peer["start"], int(h)) <= cutoff
            label = _outcome(peer["row"], h, cutoff, target)
            if label:
                if label["closed"]:
                    closed.add(peer["id"])
                elif peer["id"] in closed:
                    raise ValueError("inconsistent closure status")
                rows.append({**peer, **label})
        validation = _validate(rows, matured)
        validation.update(matured=matured, available=len(rows), closed=sum(r["closed"] for r in rows),
                          sources=[{"launch_id": r["id"], "launched_at": r["row"]["launched_at"],
                                    "market": r["row"]["market"]["source"],
                                    "market_observed_at": r["row"]["market"]["observed_at"],
                                    "market_available_at": r["row"]["market"]["available_at"],
                                    "outcome": r["source"],
                                    "available_at": r["known"].isoformat()} for r in rows])
        result["validation"][h] = validation
        for scenario in result["scenarios"]:
            scenario["forecasts"][h] = _forecast(rows, validation, scenario)
    _decision(result)
    return result


def review_launch(frozen: dict, actual: dict, as_of: str, timing: str = "now") -> dict:
    """Score only published outcomes against a saved scenario, without refitting."""
    cutoff, launched = instant(as_of), instant(actual["launched_at"])
    required(actual, "launch_id currency")
    if (not instant(frozen["as_of"]) <= launched <= cutoff
            or actual.get("idea_id", actual["launch_id"]) != frozen["idea_id"]
            or actual["currency"] != frozen["currency"]
            or actual["market"]["cohort"] != frozen["cohort"]):
        raise ValueError("actual launch does not match the dated assessment")
    scenario = next((s for s in frozen["scenarios"] if s["timing"] == timing), None)
    if not scenario:
        raise ValueError("unknown frozen scenario")
    results = {}
    closed = False
    for h in HORIZONS:
        predicted = scenario["forecasts"][h]
        outcome = _outcome(actual, h, cutoff, frozen["target_aum"])
        if outcome:
            if closed and not outcome["closed"]:
                raise ValueError("inconsistent closure status")
            closed = outcome["closed"]
            errors = {k: v - predicted[k] for k, v in outcome["values"].items()
                      if predicted.get(k) is not None}
            results[h] = {"actual": outcome["values"], "actual_minus_forecast": errors,
                          "closed": outcome["closed"], "source": outcome["source"],
                          "available_at": outcome["known"].isoformat()}
    return {"as_of": as_of, "forecast_as_of": frozen["as_of"], "timing": timing,
            "idea_id": frozen["idea_id"], "currency": frozen["currency"], "model": frozen["model"],
            "schedule_shift_days": (launched - instant(scenario["launch_at"])) / timedelta(days=1),
            "planned_at": scenario["launch_at"], "launched_at": actual["launched_at"],
            "launch_id": actual["launch_id"], "results": results, "review_status": "pending"}
