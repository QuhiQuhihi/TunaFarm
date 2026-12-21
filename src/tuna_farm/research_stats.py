"""Selection diagnostics on aligned TRAIN net excess returns. See docs/research-statistics.md."""

from bisect import bisect_left, bisect_right
from itertools import combinations, pairwise
from math import ceil, e, erfc, fsum, isclose, isfinite, log, sqrt
from statistics import NormalDist, fmean, stdev

_NORMAL = NormalDist()
_MIN_OBS = 30
_MIN_TRL_CONFIDENCE = 0.95
_LARGE_N = 10
_BLOCKS = 8


def _finite(value):
    try:
        return type(value) in (float, int) and isfinite(value)
    except OverflowError:
        return False


def _scaled(values):
    scale = max(map(abs, values), default=0) or 1
    return [x / scale for x in values]


def _sharpe(values):
    if len(values) < 2 or min(values) == max(values):
        return None
    mean = fmean(values)
    variance = fsum((x - mean) ** 2 for x in values) / (len(values) - 1)
    return mean / sqrt(variance) if variance > 0 else None


def _variance_factor(sr, skew, kurtosis):
    return 1 - skew * sr + (kurtosis - 1) * sr**2 / 4


def _psr(sr, reference, observations, skew, kurtosis):
    # Both Sharpe ratios are periodic. Kurtosis is Pearson, not excess.
    variance = _variance_factor(sr, skew, kurtosis)
    if variance <= 0:
        return None
    z = (sr - reference) * sqrt(observations - 1) / sqrt(variance)
    return erfc(-z / sqrt(2)) / 2


def _min_trl(sr, skew, kurtosis):
    """Invert PSR(0), holding the observed moments fixed. Count total periods."""
    variance = _variance_factor(sr, skew, kurtosis)
    if sr <= 0 or variance <= 0:
        return None
    ratio = _NORMAL.inv_cdf(_MIN_TRL_CONFIDENCE) * sqrt(variance) / sr
    return 1 + ceil(ratio * ratio) if isfinite(ratio * ratio) else None


def _expected_max(n):
    """Standard-normal maximum under the null, with a separate small-N diagnostic."""
    if n < 2:
        return None
    if n < _LARGE_N:
        # Simpson integration of P(max > x) - P(max < -x) on [0, 8].
        def integrand(x):
            p = _NORMAL.cdf(x)
            return 1 - p**n - (1 - p)**n

        step = 8 / 512
        interior = fsum((4 if i % 2 else 2) * integrand(i * step) for i in range(1, 512))
        return step * (integrand(0) + interior + integrand(8)) / 3
    gamma = 0.5772156649015329
    return ((1 - gamma) * _NORMAL.inv_cdf(1 - 1 / n)
            + gamma * _NORMAL.inv_cdf(1 - 1 / (n * e)))


def _average_correlation(standardized):
    # Squared norm of the sum of standardized columns gives all cross-products in O(MT).
    m = len(standardized)
    t = len(standardized[0])
    total = fsum(fsum(row) ** 2 for row in zip(*standardized, strict=True)) / t
    rho = (total - m) / (m * (m - 1))
    if abs(rho) < 1e-14:
        return 0.0
    return max(-1.0, min(1.0, rho))


def _deflate(result, standardized):
    trials = result["trials"]
    m, t = len(trials), result["n_observations"]
    if not m:
        return "비교할 시행이 없습니다."
    if t < _MIN_OBS:
        return f"PSR·DSR 보류. 학습 관측치가 {_MIN_OBS}개 미만입니다."
    if len(standardized) != m:
        return "변동성이 없는 시행이 있어 전체 시행의 DSR을 보류합니다."
    if m == 1:
        result["n_effective"] = 1
        return "시행이 하나여서 DSR을 추정할 수 없습니다."
    if t > m:
        rho = _average_correlation(standardized)
        result["mean_correlation"] = rho
        result["n_effective"] = 1 + (m - 1) * (1 - max(0.0, rho))

    ratios = [trial["periodic_sharpe"] for trial in trials.values()]
    spread = result["sharpe_std_periodic"] = stdev(ratios)
    if isclose(min(ratios), max(ratios), rel_tol=1e-12, abs_tol=1e-12):
        return "시행별 샤프 비율의 차이가 없어 DSR을 보류합니다."
    n = result["n_effective"]
    thresholds = {"dsr_independent": spread * _expected_max(m)}
    if n is None:
        reason = "학습 관측치가 시행 수 이하여서 상관 조정 DSR을 보류합니다."
    elif n < 2:
        reason = "유효 시행 수가 2 미만이어서 상관 조정 DSR을 보류합니다."
    elif n < _LARGE_N:
        reason = "유효 시행 수가 10 미만입니다. 소표본 DSR은 참고용 근사치입니다."
        thresholds["dsr_small_n"] = spread * _expected_max(n)
    else:
        reason = ""
        thresholds["dsr"] = spread * _expected_max(n)
    result["thresholds_periodic"] = thresholds
    for trial in trials.values():
        for key, threshold in thresholds.items():
            trial[key] = _psr(trial["periodic_sharpe"], threshold, t,
                              trial["skewness"], trial["kurtosis"])
    return reason


def _split_summary(in_sample, out_sample):
    # Share each split's weight equally among co-winners. Use OOS midranks.
    peak = max(in_sample)
    selected = [out_sample[i] for i, score in enumerate(in_sample) if score == peak]
    ordered = sorted(out_sample)
    ranks = [(bisect_left(ordered, s) + bisect_right(ordered, s) + 1) / 2
             for s in selected]
    relative = [r / (len(ordered) + 1) for r in ranks]
    return {
        "pbo": fmean(w < 0.5 for w in relative),
        "median_tie_rate": fmean(w == 0.5 for w in relative),
        "mean_logit": fmean(log(w / (1 - w)) for w in relative),
        "mean_is_sharpe": peak, "mean_oos_sharpe": fmean(selected),
        "oos_loss_rate": fmean(s < 0 for s in selected),
    }


def _walk_forward(series, annualizer):
    """Four chronological, nonoverlapping test blocks inside TRAIN only."""
    half = _BLOCKS // 2
    result = {"scope": "TRAIN", "planned_splits": half, "splits": 0, "coverage": 0.0,
              "mean_is_sharpe": None, "mean_oos_sharpe": None, "oos_loss_rate": None,
              "below_median_rate": None, "folds": [], "reason": ""}
    t = len(next(iter(series.values()), []))
    if len(series) < 2 or t < 64:
        result["reason"] = "시간순 검증 보류. 비교 시행 2개와 학습 관측치 64개 이상이 필요합니다."
        return result
    for i in range(half, _BLOCKS):
        start, end = i * t // _BLOCKS, (i + 1) * t // _BLOCKS
        fold = {"train_n": start, "test_n": end - start}
        result["folds"].append(fold)
        # Rescale each slice independently so future extremes cannot affect past ranks.
        train = [_sharpe(_scaled(values[:start])) for values in series.values()]
        test = [_sharpe(_scaled(values[start:end])) for values in series.values()]
        if None in train or None in test:
            fold["reason"] = "일부 시행의 구간 변동성 0"
            continue
        train = [round(s, 12) for s in train]
        summary = _split_summary(train, [round(s, 12) for s in test])
        peak = max(train)
        fold.update(winners=sorted(k for k, v in zip(series, train, strict=True) if v == peak),
                    mean_is_sharpe=peak * annualizer,
                    mean_oos_sharpe=summary["mean_oos_sharpe"] * annualizer,
                    oos_loss_rate=summary["oos_loss_rate"],
                    below_median_rate=summary["pbo"])
        result["splits"] += 1
    result["coverage"] = result["splits"] / half
    if result["splits"] < half:
        result["reason"] = "시간순 검증에 계산 불가 구간이 있어 전체 평균을 보류합니다."
    else:
        for key in ("mean_is_sharpe", "mean_oos_sharpe", "oos_loss_rate", "below_median_rate"):
            result[key] = fmean(fold[key] for fold in result["folds"])
    return result


def _cscv(columns, annualizer):
    result = {"blocks": _BLOCKS, "splits": 0, "pbo": None, "mean_is_sharpe": None,
              "mean_oos_sharpe": None, "oos_loss_rate": None, "reason": ""}
    if len(columns) < 4 or len(columns[0]) < 64:
        result["reason"] = "PBO 보류. 비교 시행 4개와 학습 관측치 64개 이상이 필요합니다."
        return result
    t = len(columns[0])
    edges = [i * t // _BLOCKS for i in range(_BLOCKS + 1)]
    result["block_sizes"] = [b - a for a, b in pairwise(edges)]
    scores = {}
    for group in combinations(range(_BLOCKS), _BLOCKS // 2):
        subset = []
        for values in columns:
            sr = _sharpe([x for i in group for x in values[edges[i]:edges[i + 1]]])
            if sr is None:
                result["reason"] = "일부 분할에서 변동성이 0이어서 PBO를 보류합니다."
                return result
            subset.append(round(sr, 12))
        scores[frozenset(group)] = subset
    if all(min(row) == max(row) for row in scores.values()):
        result["reason"] = "모든 분할에서 전 시행이 동률이어서 PBO를 보류합니다."
        return result
    blocks = frozenset(range(_BLOCKS))
    pairs = [_split_summary(row, scores[blocks - group]) for group, row in scores.items()]
    result.update({key: fmean(pair[key] for pair in pairs) for key in pairs[0]})
    result["splits"] = len(pairs)
    result["mean_is_sharpe"] *= annualizer
    result["mean_oos_sharpe"] *= annualizer
    return result


def evaluate(series: dict[str, list[float]], periods_per_year: int) -> dict:
    """Score the entire comparable TRAIN family, including rejected trials, without trimming."""
    if type(periods_per_year) is not int or not _finite(periods_per_year) or periods_per_year < 1:
        raise ValueError("연간 관측 횟수는 양의 정수여야 합니다.")
    if not isinstance(series, dict) or any(not isinstance(k, str) or not k.strip() for k in series):
        raise ValueError("시행 ID별 수익률 목록이 필요합니다.")
    lengths = set()
    columns = []
    for key, values in series.items():
        if not isinstance(values, list) or not all(_finite(x) for x in values):
            raise ValueError(f"{key}의 수익률이 누락되었거나 유한한 숫자가 아닙니다.")
        lengths.add(len(values))
        # Positive rescaling preserves ratios while keeping moment calculations in range.
        columns.append(_scaled(values))
    if len(lengths) > 1:
        raise ValueError("시행별 관측치가 일치하지 않습니다. 같은 학습 기간으로 정렬하세요.")

    t = next(iter(lengths), 0)
    annualizer = sqrt(periods_per_year)
    result = {
        "version": "research-stats-v2", "periods_per_year": periods_per_year,
        "min_trl_confidence": _MIN_TRL_CONFIDENCE,
        "n_trials": len(series), "n_observations": t, "mean_correlation": None,
        "n_effective": None, "sharpe_std_periodic": None, "thresholds_periodic": {},
        "trials": {}, "assumptions": "TRAIN 순초과수익률, PSR 기준 0, 시점 간 독립 동일분포 가정. "
        "유효 시행 수는 평균 상관 기반 추정치이며 독립 가정은 민감도 분석용입니다. "
        "CSCV와 시간순 검증 모두 TRAIN 내부입니다.",
    }
    standardized = []
    for key, values in zip(series, columns, strict=True):
        sr = _sharpe(values)
        trial = result["trials"][key] = {
            "sharpe": None if sr is None else sr * annualizer, "periodic_sharpe": sr,
            "psr": None, "dsr": None, "dsr_small_n": None, "dsr_independent": None,
            "min_trl": None, "min_trl_reason": "관측치 또는 변동성 부족",
            "skewness": None, "kurtosis": None, "reason": "",
        }
        if sr is None:
            trial["reason"] = "관측치 부족 또는 변동성 0으로 샤프 비율을 산출할 수 없습니다."
        elif t >= _MIN_OBS:
            mean = fmean(values)
            sd = sqrt(fmean((x - mean) ** 2 for x in values))
            z = [(x - mean) / sd for x in values]
            standardized.append(z)
            skew = trial["skewness"] = fmean(x**3 for x in z)
            kurtosis = trial["kurtosis"] = fmean(x**4 for x in z)
            trial["psr"] = _psr(sr, 0, t, skew, kurtosis)
            trial["min_trl"] = _min_trl(sr, skew, kurtosis)
            trial["min_trl_reason"] = ("" if trial["min_trl"] is not None else
                                       "샤프 비율이 0 이하이거나 추정 범위를 벗어났습니다.")
            if trial["psr"] is None:
                trial["reason"] = "샤프 비율의 추정 분산이 양수가 아니어서 PSR·DSR을 보류합니다."

    dsr_reason = _deflate(result, standardized)
    for trial in result["trials"].values():
        trial["reason"] = trial["reason"] or dsr_reason
    cscv = result["cscv"] = _cscv(columns, annualizer)
    walk = result["walk_forward"] = _walk_forward(series, annualizer)
    result["pbo"] = cscv["pbo"]
    result["reason"] = " ".join(filter(None, [dsr_reason, cscv["reason"], walk["reason"]]))
    return result
