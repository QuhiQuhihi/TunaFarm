"""Compare five hypothetical entries on the same completed paths, in local memory.

These are descriptive market scenarios, not estimates of product demand or approval.
In the combined view the outcome is always the basket's. The other series only
affect which historical regimes resemble the one on the decision date.
"""

from bisect import bisect_right
from datetime import date
from typing import NamedTuple

import numpy as np

from . import timing_outlook as outlook

DELAYS = (0, 1, 3, 6, 12)
HOLD = 6


class _Path(NamedTuple):
    origin: int
    due: date
    starts: list[int]
    ends: list[int]


def _paths(days):
    """One monthly origin. Calendar anniversaries are measured from that origin."""
    for i, _, due in outlook._pairs(days, DELAYS[-1] + HOLD):
        starts = [bisect_right(days, outlook._shift(days[i], d)) - 1 for d in DELAYS]
        ends = [bisect_right(days, outlook._shift(days[i], d + HOLD)) - 1 for d in DELAYS]
        if all(a < b for a, b in zip(starts, ends, strict=True)):
            yield _Path(i, due, starts, ends)


def _blocks(paths, days):
    available = date.min
    count = 0
    for p in paths:
        if days[p.origin] >= available:
            count += 1
            available = p.due
    return count


def _outcomes(paths, close, trend, benchmark):
    """All entries share the entire observation window, including the wait."""
    samples, results = [], []
    for p in paths:
        if trend[p.origin] < 0 or not np.isfinite(close[p.origin:p.ends[-1]+1]).all():
            continue
        start = close[p.starts]
        gain = close[p.ends] / start - 1
        waiting = start / close[p.origin] - 1
        drawdown = []
        excess = np.full(len(DELAYS), np.nan)
        for j, (a, b) in enumerate(zip(p.starts, p.ends, strict=True)):
            path = close[a:b+1]
            drawdown.append(1 - (path / np.maximum.accumulate(path)).min())
            if benchmark is not None and np.isfinite(benchmark[a:b+1]).all():
                excess[j] = gain[j] - (benchmark[b] / benchmark[a] - 1)
        if not np.isfinite([gain, waiting, drawdown]).all():
            continue
        samples.append(p)
        results.append(np.stack((gain, gain < 0, drawdown, waiting, excess), axis=1))
    return samples, np.asarray(results)


def _weights(features, origins, at):
    """Ignore unavailable layers at the decision time; unknown past states are neutral."""
    # Each layer contributes a trend (double weight) and volatility. Breadth
    # and credit are shared and enter once, regardless of portfolio size.
    active = [key for key, states in features.items() if states[at, 0] >= 0]
    states = next(iter(features.values()))
    common = states[:, 2:]

    def mismatch(x):
        a, b = x[origins], x[at]
        return np.where((a < 0) | (b < 0), .5, a != b)

    distance = mismatch(common).sum(axis=1)
    for key in active:
        diff = mismatch(features[key][:, :2])
        distance += (2 * diff[:, 0] + diff[:, 1]) / len(active)
    weights = np.exp2(-distance)
    return weights / weights.sum(), active


def _ranks(scores):
    # Do not pick a winner on differences invisible at 0.01 percentage point.
    shown = np.round(scores, 4)
    return [1 + int((shown > value).sum()) for value in shown]


def _validate(days, samples, scores, features):
    """Sequential replay vs immediate launch. Never train on an immature outcome."""
    due = [p.due for p in samples]
    tested, edge = [], []
    for i, p in enumerate(samples):
        n = bisect_right(due, days[p.origin], 0, i)
        if n < outlook.MIN_PAIRS:
            continue
        weights, _ = _weights(features, [s.origin for s in samples[:n]], p.origin)
        ranks = _ranks(weights @ scores[:n])
        if ranks.count(1) == 1:
            tested.append(p)
            edge.append(scores[i, ranks.index(1)] - scores[i, 0])
    return dict(n=len(tested), blocks=_blocks(tested, days), edge=float(np.mean(edge)) if edge else None)


def _held(reason, cases=0, blocks=0):
    return dict(best=None, cases=cases, blocks=blocks, reason=reason, rows=[], context=[],
                validation=dict(n=0, blocks=0, edge=None))


def _report(days, target, features, samples, outcomes):
    if features[target][-1, 0] < 0:
        return _held("기준일 추세 산출에 필요한 3개월 연속 시세 부족")
    n, blocks = len(samples), _blocks(samples, days)
    if n < outlook.MIN_PAIRS:
        return _held(f"18개월을 관측한 월별 사례 부족 · {n}/{outlook.MIN_PAIRS}건", n, blocks)
    weights, context = _weights(features, [p.origin for p in samples], -1)
    # A missing benchmark leaves only the corresponding excess return blank.
    gain, loss, drawdown, waiting, excess = np.einsum("i,ijk->kj", weights, outcomes)
    scores = gain - drawdown
    ranks = _ranks(scores)
    best = DELAYS[ranks.index(1)] if ranks.count(1) == 1 else None
    reasons = [] if best is not None else ["최고 점수 동률"]
    for name, label in (("market", "시장"), ("sector", "비교 ETF")):
        if name in features and name not in context:
            reasons.append(f"{label} 국면 제외 · 기준일 시세 부족")
    rows = [dict(delay=d, gain=float(gain[i]), loss=float(np.clip(loss[i], 0, 1)),
                 drawdown=float(drawdown[i]), waiting=float(waiting[i]),
                 excess=float(excess[i]) if np.isfinite(excess[i]) else None,
                 score=float(scores[i]), rank=ranks[i]) for i, d in enumerate(DELAYS)]
    validation = _validate(days, samples, outcomes[:, :, 0] - outcomes[:, :, 2], features)
    return dict(best=best, cases=n, blocks=blocks, reason=" · ".join(reasons), rows=rows,
                context=context, validation=validation)


def _basket_prices(dates, basket):
    """Keep the dated US axis. Never bridge a missing basket close."""
    stamps, values = basket.get("dates", []), basket.get("levels", [])
    if (not len(stamps) or len(stamps) != len(values) or stamps[-1] != dates[-1]
            or any(a >= b for a, b in zip(stamps, stamps[1:]))):
        return None
    prices = dict(zip(stamps, values, strict=True))
    return [prices.get(day) for day in dates]


def compare(dates, prices, symbol, breadth, spreads, basket, *, requested):
    """Compute all scenarios as of the last supplied US session, without persistence."""
    days = [date.fromisoformat(day) for day in dates]
    if not days or any(a >= b for a, b in zip(days, days[1:])):
        raise ValueError("출시 시점 비교에 사용할 거래일을 확인하세요.")
    windows = [dict(delay=d, start=outlook._shift(days[-1], d).isoformat(),
                    end=outlook._shift(days[-1], d+HOLD).isoformat()) for d in DELAYS]
    paths = list(_paths(days))
    participation = np.asarray(breadth, dtype=float)
    credit = np.asarray(spreads, dtype=float)
    sources = dict(market=prices["SPY"], sector=prices[symbol])
    if requested:
        levels = _basket_prices(dates, basket)
        if levels is not None:
            sources["basket"] = levels
    reports, features = {}, {}
    benchmark = None
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        for key, values in sources.items():
            close, states, _ = outlook._signals(values, participation, credit)
            features[key] = states
            if key == "market":
                benchmark = close
            elif key == "basket" and not (
                basket.get("currency") == "USD" and basket.get("basis") == "수정종가 · 비용 차감 전"
                and basket.get("hedge_policy") == "환노출" and not basket.get("experiment_id")
            ):
                benchmark = None
            samples, results = _outcomes(paths, close, states[:, 0], benchmark)
            reports[key] = _report(days, key, {key: states}, samples, results)
            if key == "basket":
                if symbol == "SPY":
                    features.pop("sector")
                reports["combined"] = _report(days, key, features, samples, results)
    if "basket" not in reports:
        reason = "선택한 바스켓의 기준일 시세 미확인" if requested else "바스켓 미선택"
        reports.update(basket=_held(reason), combined=_held(reason))
    return dict(focus="combined" if requested else "market", dates=windows, levels=reports)
