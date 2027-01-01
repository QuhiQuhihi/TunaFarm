"""Direct horizon forecasts of observable regimes, scored on previously matured pairs only."""
from bisect import bisect_right
from calendar import monthrange
from datetime import date

import numpy as np

from . import timing_data

MONTHS = (-3, -1, 0, 1, 3, 6, 12)
STATES = {"trend": ("상승", "횡보", "하락"), "vol": ("저변동", "고변동"),
          "breadth": ("참여 우세", "참여 부진"), "credit": ("리스크 온", "리스크 오프")}
MIN_PAIRS = 6
BAND_FLOOR, BAND_CAP = .03, .10
MIN_TESTS, MIN_BLOCKS = 12, 8
_AXIS = tuple(STATES)


def _shift(day, months):
    year, index = divmod(day.year*12 + day.month - 1 + months, 12)
    return day.replace(year=year, month=index+1, day=min(day.day, monthrange(year, index+1)[1]))


def _rolling(x, length):
    return np.lib.stride_tricks.sliding_window_view(x, length)


def breadth(prices, n):
    """Participation in the US equity opportunity set. Never shrink the denominator."""
    result = np.full((n, 2), np.nan)
    if n < 22:
        return result
    sectors = timing_data.SECTORS
    a = np.array([prices[k] if len(prices.get(k, ())) == n else [None]*n for k in sectors], dtype=float)
    valid = np.lib.stride_tricks.sliding_window_view(np.isfinite(a) & (a > 0), 22, axis=1).all(axis=2)
    up = (valid & (a[:, 21:] > a[:, :-21])).sum(axis=0)
    result[21:, 0] = up
    result[21:, 1] = up + len(sectors) - valid.sum(axis=0)
    return result


def _signals(levels, participation, spread):
    n = len(levels)
    close = np.asarray(levels, dtype=float)
    if close.shape != (n,) or participation.shape != (n, 2) or spread.shape != (n,):
        raise ValueError("국면 지표와 거래일의 길이를 확인하세요.")
    close = np.where(np.isfinite(close) & (close > 0), close, np.nan)
    returns = np.diff(np.log(close), prepend=np.nan)
    features = np.full((n, 4), -1, dtype=int)  # missing, never a neutral state
    move, vol = np.full(n, np.nan), np.full(n, np.nan)
    if n >= 64:
        window = _rolling(returns[1:], 63)
        # Treat only meaningful moves as trends, while keeping a volatility
        # spike from making a double-digit quarterly drawdown look range-bound.
        move[63:] = np.expm1(window.sum(axis=1))
        width = np.clip(.75 * window.std(axis=1, ddof=1) * np.sqrt(63), BAND_FLOOR, BAND_CAP)
        gain = move[63:]
        features[63:, 0] = np.select(
            [~np.isfinite(gain), gain > width + 1e-12, gain < -width - 1e-12], [-1, 0, 2], default=1)
    if n >= 22:
        vol[21:] = _rolling(returns[1:], 21).std(axis=1, ddof=1) * np.sqrt(252)
    if n >= 274:
        baseline = np.median(_rolling(vol[21:-1], 252), axis=1)
        today = vol[273:]
        features[273:, 1] = np.where(np.isfinite(today + baseline), (today > baseline).astype(int), -1)
    # Publish only if every assignment to missing sectors gives the same majority.
    lower, upper = participation.T
    features[:, 2] = np.select([lower >= 6, upper < 6], [0, 1], default=-1)
    features[:, 3] = np.where(np.isfinite(spread) & (spread != 0), (spread < 0).astype(int), -1)
    return close, features, (move, vol, lower, spread, upper)


def _pairs(days, months):
    """One origin per calendar month. Wait for the anniversary before using its outcome."""
    rows = []
    for i, day in enumerate(days):
        if i and days[i-1].month == day.month:
            continue
        maturity = _shift(day, months)
        if maturity > days[-1]:
            break
        j = bisect_right(days, maturity) - 1
        if j > i:
            rows.append((i, j, maturity))
    return rows


def _quantiles(outcomes, weights):
    order = outcomes.argsort()
    mass = weights[order]
    midpoint = (mass.cumsum() - .5*mass) / mass.sum()
    return np.interp([.1, .9], midpoint, outcomes[order])


def _estimate(features, close, pairs, index, axis, count):
    """Condition on current states, doubling the importance of the forecast dimension."""
    if features[index, axis] < 0 or len(pairs) < MIN_PAIRS:
        return None
    start, end = np.array(pairs, dtype=int).T
    a, b = features[start], features[end, axis]
    mask = (a[:, axis] >= 0) & (b >= 0)
    if mask.sum() < MIN_PAIRS:
        return None
    a, b, start, end = a[mask], b[mask], start[mask], end[mask]
    # Unknown contextual features are uninformative, not evidence of an exact match.
    now = features[index]
    mismatch = np.where((a < 0) | (now < 0), .5, a != now)
    distance = mismatch.sum(axis=1) + mismatch[:, axis]
    weights = np.exp2(-distance)
    y = np.eye(count)[b]
    base = (y.sum(axis=0) + .5) / (len(y) + .5*count)
    prob = (weights @ y + 4*base) / (weights.sum() + 4)
    bounds = None
    if axis == 0:
        # Never evaluate a holding-period range across a gap in the price path.
        missing = np.cumsum(~np.isfinite(close))
        ok = missing[end] == missing[start]
        if ok.sum() >= MIN_PAIRS:
            gains = close[end[ok]] / close[start[ok]] - 1
            bounds = np.stack([_quantiles(gains, weights[ok]), _quantiles(gains, np.ones(len(gains)))])
    return prob, base, bounds, len(b)


def _score(days, features, close, pairs, axis, count):
    tests, intervals, blocks, last = [], [], 0, -1
    for j, (start, end, _) in enumerate(pairs):
        target = features[end, axis]
        if target < 0:
            continue
        prior = [(a, b) for a, b, due in pairs[:j] if due <= days[start]]
        estimate = _estimate(features, close, prior, start, axis, count)
        if estimate is None:
            continue
        p, base, bounds, _ = estimate
        current = np.eye(count)[features[start, axis]]
        tests.append(((np.array([p, base, current]) - np.eye(count)[target])**2).sum(axis=1))
        if start >= last:
            last = end
            blocks += 1
        if bounds is not None and np.isfinite(close[start:end+1]).all():
            realized = close[end] / close[start] - 1
            low, high = bounds.T
            score = high - low + 10*np.maximum(low-realized, 0) + 10*np.maximum(realized-high, 0)
            intervals.append([*score, low[0] <= realized <= high[0]])
    summary = np.mean(tests, axis=0).tolist() if tests else [None]*3
    ranges = np.mean(intervals, axis=0).tolist() if intervals else [None]*3
    return dict(n=len(tests), independent=blocks, error=summary[0], baseline=summary[1], persistence=summary[2],
                range_n=len(intervals), range_error=ranges[0], range_baseline=ranges[1], coverage=ranges[2])


def _number(v):
    return float(v) if np.isfinite(v) else None


def _points(days, close, features, values, axis, horizons):
    labels = STATES[_AXIS[axis]]
    points = []
    for m in MONTHS:
        date_at = _shift(days[-1], m)
        i = bisect_right(days, date_at) - 1
        stamp = days[i] if m <= 0 and i >= 0 else date_at
        q = dict(month=m, date=stamp.isoformat(), status="held", label=None, rank=None, value=None,
                 probs=None, range=None, reason="관측 이력 부족", validation={}, pairs=0)
        points.append(q)
        if m <= 0 and axis == 2 and i >= 0:
            q.update(value=_number(values[axis][i]), high=_number(values[4][i]))
        if i < 0 or features[i, axis] < 0:
            continue
        if m <= 0:
            rank = int(features[i, axis])
            q.update(label=labels[rank], rank=rank, value=_number(values[axis][i]), status="observed", reason="",
                     probs=np.eye(len(labels))[rank].tolist())
            continue
        pairs = horizons[m]
        estimate = _estimate(features, close, [(a, b) for a, b, _ in pairs], i, axis, len(labels))
        if estimate is None:
            q["reason"] = "결과가 확인된 월별 사례 부족"
            continue
        p, _, bounds, n = estimate
        stats = _score(days, features, close, pairs, axis, len(labels))
        leaders = np.flatnonzero(np.isclose(p, p.max(), atol=1e-10, rtol=0))
        rank = int(leaders[0]) if len(leaders) == 1 else None
        tied = "·".join(labels[k] for k in leaders) + " 경합" if len(leaders) < len(labels) else "경합"
        q.update(label=labels[rank] if rank is not None else tied, rank=rank, probs=p.tolist(),
                 status="scenario", validation=stats, pairs=n, reason="비중첩 검증 구간 부족")
        if stats["n"] >= MIN_TESTS and stats["independent"] >= MIN_BLOCKS:
            if stats["error"] < min(stats["baseline"], stats["persistence"]):
                q.update(status="validated", reason="")
            else:
                q["reason"] = "단순 기준 대비 예측력 미확인"
            if (bounds is not None and stats["range_n"] == stats["n"] and stats["coverage"] >= .70
                    and stats["range_error"] < stats["range_baseline"]):
                q["range"] = bounds[0].tolist()
    return points


def analyze(dates, levels, participation, spread, *, market=False):
    days = [date.fromisoformat(d) for d in dates]
    if not days or len(levels) != len(days) or any(a >= b for a, b in zip(days, days[1:])):
        raise ValueError("분석 대상과 거래일을 확인하세요.")
    close, features, values = _signals(levels, np.asarray(participation, dtype=float), np.asarray(spread, dtype=float))
    horizons = {m: _pairs(days, m) for m in MONTHS if m > 0}
    by_axis = {key: _points(days, close, features, values, i, horizons)
               for i, key in enumerate(_AXIS) if market or i < 2}
    first = next((i for i, r in enumerate(features) if r[0] >= 0), len(days))
    history = []
    for i in range(first, len(days)):
        if features[i, 0] < 0:
            history.append([dates[i], None, None, None])
        else:
            history.append([dates[i], round(float(100*close[i]/close[first]), 6), int(features[i, 0]),
                            [_number(x[i]) for x in values]])
    valid = np.isfinite(close)
    return dict(as_of=dates[-1], method="기간별 유사 국면 전이", observations=int((valid[:-1] & valid[1:]).sum()),
                history=history, points=by_axis.pop("trend"), issues=[], **by_axis)
