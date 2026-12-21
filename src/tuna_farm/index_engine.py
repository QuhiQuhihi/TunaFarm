"""Deterministic long-only index proposals and point-in-time paper portfolios."""

from collections import defaultdict
from math import fsum, isclose, isfinite
from re import fullmatch

from .analysis import identity, instant

FACTORS = ("quality", "momentum", "value")
_LIMITS = {
    "max_days", "max_stress_days", "max_turnover", "max_cost_bps",
    "max_issuer_weight", "max_sector_weight", "min_signal", "max_age_days",
}


def _text(record, key):
    value = record.get(key)
    if not isinstance(value, str) or not value or value.strip() != value:
        raise ValueError(f"{key} 문자열 누락 또는 공백")
    return value


def _number(value, name, lower=-float("inf"), upper=float("inf")):
    try:
        valid = type(value) in (int, float) and isfinite(value) and lower <= value <= upper
    except OverflowError:
        valid = False
    if not valid:
        raise ValueError(f"{name} 유효 범위의 유한한 수 필요")
    return value


def _integer(record, key, minimum=1):
    value = record.get(key)
    if type(value) is not int or value < minimum:
        raise ValueError(f"{key} 최소 {minimum}인 정수 필요")
    return value


def _time(record, key):
    try:
        return instant(record.get(key))
    except ValueError as exc:
        raise ValueError(f"{key} ISO 8601 시각과 UTC 오프셋 필요") from exc


def _settings(idea):
    if not isinstance(idea, dict) or idea.get("signal") not in FACTORS:
        raise ValueError(f"signal 선택 범위 {FACTORS}")
    settings = {key: _text(idea, key) for key in (
        "theme", "signal", "currency", "benchmark_id", "peer_id", "hedge_policy", "data_kind",
    )}
    for key in ("basis", "idea_id", "limits_ref"):
        if key in idea:
            settings[key] = _text(idea, key)
    if not fullmatch("[A-Z]{3}", settings["currency"]):
        raise ValueError("currency 영문 대문자 3자 필요")
    if settings["data_kind"] not in ("synthetic", "historical", "live"):
        raise ValueError("data_kind 구분 오류")
    _time(idea, "as_of")
    settings["periods_per_year"] = _integer(idea, "periods_per_year")
    settings["aum"] = _number(idea.get("aum"), "aum", 0)
    settings["participation"] = _number(idea.get("participation", .1), "participation", 0, 1)
    settings["cost_bps"] = _number(idea.get("cost_bps", 10), "cost_bps", 0)
    if not settings["aum"] or not settings["participation"]:
        raise ValueError("aum, participation 양수 필요")
    limits = idea.get("limits", {})
    if not isinstance(limits, dict) or limits.keys() - _LIMITS:
        raise ValueError("limits에 지원하지 않는 한도 항목 포함")
    for key, limit in limits.items():
        fraction = key in ("max_issuer_weight", "max_sector_weight", "max_turnover")
        _number(limit, key, -float("inf") if key == "min_signal" else 0,
                1 if fraction else float("inf"))
    return {**settings, "limits": limits.copy()}


def generate(idea: dict) -> list[dict]:
    """Predeclare a finite family without looking at constituents or returns."""
    settings = _settings(idea)
    signal = settings["signal"]
    methods = []
    for count, tight_cap in ((4, 20), (6, 20), (9, 15)):
        # Include paired changes to the base rank rule, including infeasible caps.
        variants = [
            ("equal", 30, 0, 1, 0), ("equal", 30, 2, 1, 0), ("equal", 30, 0, 3, 0),
            ("rank", 30, 0, 1, 0), ("rank", 30, 2, 1, 0), ("rank", 30, 0, 3, 0),
            ("rank", 30, 2, 3, 0), ("rank", tight_cap, 0, 1, 0), ("rank", 30, 0, 1, 2),
        ]
        for weighting, cap, buffer, interval, multiple in variants:
            methods.append({
                "method_id": f"{signal}-{count}-{weighting}-c{cap}-b{buffer}-r{interval}-a{multiple}",
                "signal": signal, "count": count, "weighting": weighting,
                "cap": cap / 100, "buffer": buffer, "rebalance": interval,
                "min_adv": _number(multiple * settings["aum"], "min_adv", 0),
            })
    return methods


def _validate_method(method, signal):
    if not isinstance(method, dict) or method.get("signal") != signal:
        raise ValueError("방법론과 아이디어의 signal 불일치")
    if method.keys() - {"method_id", "signal", "count", "cap", "weighting",
                        "buffer", "rebalance", "min_adv"}:
        raise ValueError("방법론에 지원하지 않는 항목 포함")
    identity(method.get("method_id"))
    if method.get("weighting") not in ("equal", "rank"):
        raise ValueError("weighting은 equal 또는 rank 필요")
    _integer(method, "buffer", 0)
    _integer(method, "rebalance")
    _number(method.get("min_adv"), "min_adv", 0)
    count = _integer(method, "count")
    cap = _number(method.get("cap"), "cap", 0, 1)
    if count * cap < 1:
        raise ValueError(f"완전투자 불가 (count {count} × cap {cap:g} < 1)")


def _snapshot(period, settings, start):
    rows = period.get("stocks")
    if not isinstance(rows, list) or not rows:
        raise ValueError("stocks 유니버스 누락")
    stocks = {}
    age_limit = settings["limits"].get("max_age_days")
    for stock in rows:
        if not isinstance(stock, dict) or not stock:
            raise ValueError("stocks 종목 행 오류")
        sid = _text(stock, "security_id")
        if sid in stocks:
            raise ValueError(f"{sid} security_id 중복")
        _text(stock, "issuer_id")
        _text(stock, "sector")
        if stock.get("currency", settings["currency"]) != settings["currency"]:
            raise ValueError(f"{sid} currency 불일치")
        known = _time(stock, "available_at")
        observed = _time(stock, "observed_at") if "observed_at" in stock else known
        if not observed <= known <= start:
            raise ValueError(f"{sid} 종목 정보 시점 오류 (observed_at ≤ available_at ≤ start_at 필요)")
        if age_limit is not None and (start - observed).total_seconds() > age_limit * 86400:
            raise ValueError(f"{sid} max_age_days 초과")
        if not _number(stock.get("adv"), f"{sid} adv", 0):
            raise ValueError(f"{sid} adv 양수 필요")
        for factor in FACTORS:
            _number(stock.get(factor), f"{sid} {factor}")
        stocks[sid] = stock
    return stocks


def _check_weights(weights, stocks):
    if not isinstance(weights, dict) or not weights:
        raise ValueError("비중 누락")
    for sid, weight in weights.items():
        if sid not in stocks:
            raise ValueError(f"기존 보유 {sid} ({weight}) 자료 누락, 매도 추정 보류")
        _number(weight, f"{sid} weight", 0, 1)
    if not isclose(fsum(weights.values()), 1, rel_tol=0, abs_tol=1e-9):
        raise ValueError("비중 합계 1 불일치")


def _target(stocks, method, prior):
    count, cap = method["count"], method["cap"]
    # One line per issuer. Liquidity breaks signal ties, then the stable security ID.
    ranked = sorted((s for s in stocks if stocks[s]["adv"] >= method["min_adv"]),
                    key=lambda s: (-stocks[s][method["signal"]], -stocks[s]["adv"], s))
    issuers = {}
    for sid in ranked:
        issuers.setdefault(stocks[sid]["issuer_id"], sid)
    if len(issuers) < count:
        raise ValueError(f"min_adv 적용 후 적격 발행사 {len(issuers)}개, count {count}개 필요")
    eligible = list(issuers.values())
    retained = {s for s in eligible[:count + method["buffer"]] if s in prior}
    additions = [s for s in eligible if s not in retained][:count - len(retained)]
    chosen = retained.union(additions)
    selected = [s for s in eligible if s in chosen]
    scores = {s: count - i if method["weighting"] == "rank" else 1
              for i, s in enumerate(selected)}
    weights = {}
    while scores:
        scale = (1 - fsum(weights.values())) / sum(scores.values())
        capped = [s for s, score in scores.items() if score * scale > cap]
        if not capped:
            weights.update({s: score * scale for s, score in scores.items()})
            break
        for sid in capped:
            weights[sid] = cap
            del scores[sid]
    return weights


def _evaluate(settings, stocks, prior, weights):
    """Price the paper trades and roll invested weights forward after total returns."""
    _check_weights(weights, stocks)
    trades = {sid: abs(weights.get(sid, 0) - prior.get(sid, 0))
              for sid in sorted(weights.keys() | prior.keys())}
    traded = fsum(trades.values())
    cost = traded * settings["cost_bps"]
    durations = {s: trade * settings["aum"] / stocks[s]["adv"] / settings["participation"]
                 for s, trade in trades.items()}
    slowest = max(durations, key=durations.get)
    days = durations[slowest]
    gross = fsum(w * stocks[s]["return"] for s, w in weights.items())
    net = gross - cost / 10000
    if net <= -1 or not isfinite(net) or not isfinite(days * 2):
        raise ValueError("수익률 또는 소요 일수 계산 불가, 순자산 양수 필요")
    closing = {s: w * (1 + stocks[s]["return"]) for s, w in weights.items()}
    total = fsum(closing.values())
    drifted = {s: v / total for s, v in closing.items() if v > 0}
    _check_weights(drifted, stocks)
    return {
        "net": net, "gross": gross, "turnover": traded / 2 if prior else 1.0,
        "cost_bps": cost, "days": days, "stress_days": days * 2,
        "bottleneck": slowest if traded else None,
    }, drifted


def _exposure(weights, stocks):
    issuers, sectors = defaultdict(float), defaultdict(float)
    for sid in sorted(weights):
        weight = weights[sid]
        issuers[stocks[sid]["issuer_id"]] += weight
        sectors[stocks[sid]["sector"]] += weight
    factors = {f: fsum(w * stocks[s][f] for s, w in weights.items()) for f in FACTORS}
    return {
        "issuer_weights": dict(issuers), "sectors": dict(sectors), "factors": factors,
        "max_issuer_weight": max(issuers.values()), "max_sector_weight": max(sectors.values()),
        "effective_issuers": 1 / fsum(w * w for w in issuers.values()), "coverage": 1.0,
    }


def _violations(row, limits):
    violations = []
    for key, threshold in sorted(limits.items()):
        if key == "max_age_days" or (row["launch"] and key == "max_turnover"):
            continue
        if key == "min_signal":
            value, failed = row["signal_exposure"], row["signal_exposure"] < threshold
        else:
            value = row[key if key.endswith("_weight") else key.removeprefix("max_")]
            failed = value > threshold
        if failed and not isclose(value, threshold, abs_tol=1e-12, rel_tol=0):
            violations.append(f"{row['start_at']} {key} 기준 {threshold:g}, 산출 {value:g}")
    return violations


def advance(idea: dict, method: dict, period: dict, state: dict | None = None) -> dict:
    """Run one completed period, optionally resuming the same frozen rules."""
    settings = _settings(idea)
    _validate_method(method, settings["signal"])
    if not isinstance(period, dict) or not period:
        raise ValueError("구간 입력 오류")
    start, end, known = (_time(period, k) for k in ("start_at", "at", "available_at"))
    if not start < end <= known <= _time(idea, "as_of"):
        raise ValueError("start_at < at ≤ available_at ≤ as_of 필요")
    ref = _text(period, "source_ref")
    for key in ("currency", "hedge_policy", "benchmark_id", "peer_id", "data_kind", "basis"):
        if key in period and period[key] != settings.get(key):
            raise ValueError(f"{ref} {key} 불일치")
    stocks = _snapshot(period, settings, start)
    step, prior, simple_prior = 0, {}, {}
    if state is not None:
        if not isinstance(state, dict) or state.get("settings") != settings or state.get("method") != method:
            raise ValueError("저장된 방법론 또는 가정 불일치")
        if _time(state, "at") != start or _time(state, "available_at") != start:
            raise ValueError("구간 공백·중복 또는 직전 결과 미공개")
        step = _integer(state, "step")
        prior, simple_prior = state.get("weights"), state.get("simple_weights")
        _check_weights(prior, stocks)
        _check_weights(simple_prior, stocks)
        if len(prior) > method["count"] or not prior.keys() <= simple_prior.keys():
            raise ValueError("저장된 보유 종목과 유니버스 또는 count 불일치")

    rebalanced = step % method["rebalance"] == 0
    weights = _target(stocks, method, prior) if rebalanced else prior.copy()
    exposure = _exposure(weights, stocks)
    signal = exposure["factors"][method["signal"]]
    anchor = signal if rebalanced else _number(state.get("anchor_signal"), "anchor_signal")
    simple = {s: 1 / len(stocks) for s in sorted(stocks)}

    # The target, exposures and simple comparator are fixed before reading returns.
    for sid, stock in stocks.items():
        _number(stock.get("return"), f"{sid} return", -1)
    returns = {k: _number(period.get(k), k, -1) for k in ("benchmark", "peer", "rf")}
    metrics, drifted = _evaluate(settings, stocks, prior, weights)
    baseline, simple_drifted = _evaluate(settings, stocks, simple_prior, simple)
    row = {
        "start_at": period["start_at"], "at": period["at"], "available_at": period["available_at"],
        "source_ref": ref, "launch": not step, "rebalanced": rebalanced, "weights": weights,
        **metrics, **returns, **exposure, "excess": metrics["net"] - returns["rf"],
        "signal_exposure": signal, "signal_drift": signal - anchor,
        "simple": baseline["net"], **{f"simple_{k}": v for k, v in baseline.items() if k != "net"},
    }
    next_state = {
        "settings": settings, "method": method.copy(), "step": step + 1,
        "at": period["at"], "available_at": period["available_at"],
        "weights": drifted, "simple_weights": simple_drifted, "anchor_signal": anchor,
    }
    return {"rows": [row], "state": next_state, "violations": _violations(row, settings["limits"])}


def backtest(idea: dict, method: dict, periods: list[dict]) -> dict:
    """Use exactly the same state transitions as a one-period forward update."""
    if not isinstance(periods, list) or not periods:
        raise ValueError("한 구간 이상의 시계열 필요")
    state, rows, violations = None, [], []
    for i, period in enumerate(periods):
        try:
            result = advance(idea, method, period, state)
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"{i + 1}번째 구간 오류 – {exc}") from exc
        rows.extend(result["rows"])
        violations.extend(result["violations"])
        state = result["state"]
    return {"rows": rows, "state": state, "violations": violations}
