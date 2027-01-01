"""Local, retrospective HMM replay for market timing. No launch or trade decisions.

The cross-asset features follow QuhiQuhihi/regime_model (7dd5aec). The equity
fallback, single-series model, horizon scenarios and evaluation are local research.
All labels refer to relative levels of risk, never to the sign of future returns.
"""

from bisect import bisect_right
from calendar import monthrange
from datetime import date
from statistics import NormalDist

import numpy as np


MONTHS = (-3, -1, 0, 1, 3, 6, 12)
LABELS = ("저변동", "중변동", "고변동")
ASSETS = ("SPY", "EFA", "EEM", "IEF", "TLT", "LQD", "GLD", "DBC")
WARMUP, WINDOW = 63, 504
# Exploratory checks, not limits. Monthly test dates overlap at longer horizons.
MIN_TESTS, MIN_BLOCKS = 12, 8
_Q90 = NormalDist().inv_cdf(.9)


def _shift(day, months):
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return day.replace(year=year, month=month+1, day=min(day.day, monthrange(year, month+1)[1]))


def _returns(prices, names, size):
    levels = np.asarray([prices.get(key, [None] * size) for key in names], dtype=float).T
    if levels.shape != (size, len(names)):
        raise ValueError("국면 분석의 시세 길이와 거래일 수가 다릅니다.")
    good = np.isfinite(levels).all(axis=1) & (levels > 0).all(axis=1)
    indices = np.flatnonzero(good[1:] & good[:-1]) + 1
    with np.errstate(over="ignore"):
        values = levels[indices] / levels[indices-1] - 1
    valid = np.isfinite(values).all(axis=1) & (values > -1).all(axis=1)
    return indices[valid], values[valid]


def _features(r):
    """Warm up on 63 qualified pairs. A gap supplies no return or EWMA update."""
    fast = slow = r[:WARMUP].T @ r[:WARMUP] / WARMUP
    result = []
    for row in r[WARMUP:]:
        moment = np.outer(row, row)
        fast = .90 * fast + .10 * moment
        risk = fast.diagonal()
        if len(row) == 8:
            slow = .97 * slow + .03 * moment
            corr = slow[0, 4] / np.sqrt(max(slow[0, 0] * slow[4, 4], 1e-24))
            risk = [risk[:3].mean(), risk[3:5].mean(), risk[5], risk[6:].mean()]
            logs = .5 * np.log(np.maximum(risk, 1e-12))
            result.append([*logs, np.arctanh(np.clip(corr, -.95, .95))])
        else:
            result.append(.5 * np.log(np.maximum(risk, 1e-12)))
    return np.array(result)


def _unit(p):
    return p / p.sum(axis=-1, keepdims=True)


def _prefix(m):
    """All inclusive forward matrix products, scaled to avoid underflow.

    Pair adjacent kernels and recursively compute their prefixes. This batches
    independent monthly fits in NumPy without a Python loop per day per fit.
    """
    n = m.shape[1]
    if n < 2:
        return m
    pairs = m[:, :n-1:2] @ m[:, 1::2]
    pairs /= pairs.sum(axis=(-2, -1), keepdims=True)
    odd = _prefix(pairs)
    out = np.empty_like(m)
    out[:, 0] = m[:, 0]
    out[:, 1::2] = odd
    even = odd[:, :(n-1)//2] @ m[:, 2::2]
    out[:, 2::2] = even / even.sum(axis=(-2, -1), keepdims=True)
    return out


def _emission(x, mean, var):
    logp = -.5 * (np.log(var) + (x[..., None, :] - mean)**2 / var).sum(axis=-1)
    return np.exp(np.maximum(logp - logp.max(axis=-1, keepdims=True), -300))


def _posterior(emit, transition, reset):
    """Scaled forward-backward. A missing pair begins a new sequence."""
    kernels = transition[:, None] * emit[..., None, :]
    kernels[reset] = emit[reset][:, None, :] / 3
    # Each sequence starts from uniform probabilities, so all rows coincide.
    alpha = _unit(_prefix(kernels)[:, :, 0, :])
    backward = _prefix(kernels[:, ::-1].swapaxes(-1, -2))
    beta = np.ones_like(alpha)
    beta[:, :-1] = _unit(backward[:, -2::-1].sum(axis=-2))
    gamma = _unit(alpha * beta)
    # Sum posterior transition counts, excluding every sequence boundary.
    post = emit[:, 1:] * beta[:, 1:]
    z = ((alpha[:, :-1] @ transition) * post).sum(axis=-1, keepdims=True)
    post = np.where(reset[:, 1:, None], 0, post / z)
    counts = transition * (alpha[:, :-1].swapaxes(1, 2) @ post)
    return gamma, counts


def _fit(x, reset):
    """Fit one diagonal Gaussian HMM per window, in parallel (Baum-Welch)."""
    location, scale = x.mean(axis=1), x.std(axis=1)
    valid = (scale > 1e-10).all(axis=1)
    scale = np.maximum(scale, 1e-10)
    z = (x - location[:, None]) / scale[:, None]
    # Deterministic initialization and a small variance floor prevent collapse.
    means = np.quantile(z, [.15, .5, .85], axis=1).swapaxes(0, 1)
    var = np.ones_like(means)
    trans = np.repeat((np.eye(3) * .94 + .02)[None], len(x), axis=0)
    for _ in range(16):
        emit = _emission(z, means[:, None], var[:, None])
        gamma, counts = _posterior(emit, trans, reset)
        weights = _unit(gamma.swapaxes(1, 2))
        means = weights @ z
        var = np.maximum(weights @ (z*z) - means**2, .01)
        trans = _unit(counts + .01)
    gamma, _ = _posterior(_emission(z, means[:, None], var[:, None]), trans, reset)
    # Sort by the level of estimated risk. The dependence feature is excluded.
    rank = means[:, :, :4].mean(axis=2)
    order = rank.argsort(axis=1)
    valid &= (gamma.sum(axis=1).min(axis=1) >= 4)
    valid &= (np.diff(np.sort(rank, axis=1), axis=1).min(axis=1) > 1e-6)
    for i in np.flatnonzero(valid):
        k = order[i]
        yield i, (location[i], scale[i], means[i, k], var[i, k], trans[i][k][:, k], gamma[i][:, k])


def _replay(days, positions, returns, features):
    """Refit at the first eligible close of each month. Never smooth a reported date."""
    months = [days[t].replace(day=1) for t in positions]
    starts = [i for i in range(WINDOW-1, len(positions))
              if i == WINDOW-1 or months[i] != months[i-1]]
    model = {}
    for batch in range(0, len(starts), 48):
        origins = starts[batch:batch+48]
        rows = np.array(origins)[:, None] - np.arange(WINDOW-1, -1, -1)
        reset = np.diff(positions[rows], axis=1, prepend=-1) != 1
        reset[:, 0] = True
        for local, params in _fit(features[rows], reset):
            loc, scale, means, var, trans, gamma = params
            first = origins[local]
            j = batch + local + 1
            last = starts[j] if j < len(starts) else len(positions)
            sample = np.log1p(returns[rows[local], 0])
            # State-weighted volatility, with one common historical drift.
            mu = sample.mean()
            second = _unit(gamma.T) @ ((sample - mu)**2)
            alpha = gamma[-1]
            freq = gamma.mean(axis=0)
            emit = _emission((features[first:last] - loc) / scale, means, var)
            for idx in range(first, last):
                if idx > first:
                    prior = alpha @ trans if positions[idx] == positions[idx-1]+1 else np.ones(3)/3
                    alpha = _unit(prior * emit[idx-first])
                model[int(positions[idx])] = (alpha, trans, freq, mu, second)
    return model


def _forecast(model, months):
    p, transition, freq, mu, second = model
    steps = 21 * months
    # P + ... + P^steps, by exponentiating a block matrix.
    block = np.zeros((6, 6))
    block[:3, :3] = block[:3, 3:] = transition
    block[3:, 3:] = np.eye(3)
    evolution = p @ np.linalg.matrix_power(block, steps)[:3]
    sigma = np.sqrt([evolution[3:] @ second, steps * (freq @ second)])
    endpoints = np.expm1(steps * mu + sigma[:, None] * np.array([-_Q90, _Q90]))
    return _unit(evolution[:3]), endpoints


def _validation(days, positions, returns, model, months):
    """Monthly expanding replay. Score at the last close on/before the anniversary."""
    tests = []
    k = 1
    first = min(model)
    while (cut := _shift(days[-1], -k)) >= days[first]:
        k += 1
        a = bisect_right(days, cut) - 1
        end = _shift(days[a], months)
        if end > days[-1]:
            continue
        b = bisect_right(days, end) - 1
        if a not in model or b not in model or b <= a:
            continue
        lo, hi = np.searchsorted(positions, [a, b])
        if hi - lo != b - a:
            continue  # No fabricated returns across missing prices.
        p, bounds = _forecast(model[a], months)
        outcome = np.eye(3)[model[b][0].argmax()]
        brier = ((np.array([p, model[a][2], model[a][0]]) - outcome)**2).sum(axis=1)
        actual = np.prod(1 + returns[lo+1:hi+1, 0]) - 1
        low, high = bounds.T
        # Central 80% interval score. Lower is better; misses cost 2/0.2 per unit.
        loss = high - low + 10 * np.maximum(0, np.maximum(low - actual, actual - high))
        tests.append((a, b, [*brier, *loss, low[0] <= actual <= high[0]]))
    n, blocks, last = len(tests), 0, -1
    for a, b, _ in reversed(tests):
        if a >= last:
            blocks += 1
            last = b
    keys = ("error", "baseline", "persistence", "range_error", "range_baseline", "coverage")
    scores = np.mean([t[2] for t in tests], axis=0).tolist() if n else [None]*len(keys)
    return dict(zip(keys, scores, strict=True), n=n, independent=blocks, range_n=n)


def _project(point, model, stats):
    p, bounds = _forecast(model, point["month"])
    point.update(status="scenario", probs=p.tolist(), label=LABELS[p.argmax()],
                 horizon_steps=point["month"]*21, validation=stats)
    enough = stats["n"] >= MIN_TESTS and stats["independent"] >= MIN_BLOCKS
    if not enough:
        point["reason"] = "검증 구간 부족 · 국면은 모형 시나리오, 수익률 범위 보류"
        return
    reasons = []
    if stats["error"] < min(stats["baseline"], stats["persistence"]):
        point["status"] = "validated"
    else:
        reasons.append("단순 기준보다 국면 오차가 작지 않아 시나리오만 표시")
    if stats["range_error"] < stats["range_baseline"] and stats["coverage"] >= .70:
        point["range"] = bounds[0].tolist()
    else:
        reasons.append("수익률 범위 보류 · 구간 오차 또는 포함률 미충족")
    point["reason"] = " · ".join(reasons)


def analyze(dates, prices, target="SPY", *, market=False):
    """Return JSON-compatible points for three replay closes and four future dates.

    Input dates are the complete local session calendar. A missing observation
    must be None, never removed from that calendar. In market mode the return
    series is the US equity proxy (SPY). Otherwise only target levels are used.
    """
    days = [date.fromisoformat(d) for d in dates]
    if any(a >= b for a, b in zip(days, days[1:])):
        raise ValueError("거래일은 중복 없이 시간순으로 입력하세요.")
    issues = []
    if market:
        names = ASSETS
        method = "8개 자산 · 위험 4개와 주식·국채 상관"
        if not all(any(v is not None for v in prices.get(s, ())) for s in ASSETS[3:]):
            names = ASSETS[:3]
            method = "주식 3개 시장 · 미국·미국 외 선진국·신흥국"
            issues.append("비주식 자산 시세를 모두 확인할 수 없어 주식 전용 모형을 적용했습니다.")
    else:
        names = (target,)
        method = "개별 대상 · 지수가중 변동성"
    method += " · 3상태 HMM · 24개월 추정"
    result = dict(method=method, as_of=dates[-1] if days else "", observations=0,
                  issues=issues, points=[], symbols=list(names), history=[])
    if not days:
        issues.append("거래일 자료가 없습니다.")
        return result
    positions, r = _returns(prices, names, len(days))
    result["observations"] = len(r)
    if len(r) < len(days)-1:
        issues.append(f"연속한 두 시세를 확인할 수 없는 {len(days)-1-len(r)}개 구간을 제외했습니다.")
    model = {}
    if len(r) >= WINDOW + WARMUP:
        model = _replay(days, positions[WARMUP:], r[WARMUP:], _features(r))
    if not model:
        issues.append("유효 일별 수익률 567개와 서로 구분되는 위험 상태가 필요합니다.")
    else:
        # A single rebased price index, with gaps retained. Each band uses its own day's filter.
        first = min(model)
        origin = prices[target][first]
        for i in range(first, len(days)):
            if i not in model:
                result["history"].append([dates[i], None, None, None])
            else:
                prob = model[i][0]
                result["history"].append([dates[i], round(100 * prices[target][i] / origin, 6),
                                          int(prob.argmax()), [round(float(v), 8) for v in prob]])
    for m in MONTHS:
        cut = _shift(days[-1], m)
        idx = bisect_right(days, cut)-1
        stamp = days[idx] if m <= 0 and idx >= 0 else cut
        point = dict(month=m, date=stamp.isoformat(), status="held", label=None,
                     probs=None, range=None, reason="", validation={})
        if idx not in model:
            point["reason"] = "해당 시점의 시세 또는 국면 학습 근거 부족"
        elif m <= 0:
            p = model[idx][0]
            point.update(status="observed", probs=p.tolist(), label=LABELS[p.argmax()])
        else:
            _project(point, model[idx], _validation(days, positions, r, model, m))
        result["points"].append(point)
    return result
