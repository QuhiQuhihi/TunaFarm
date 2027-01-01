"""Return comovement, independent of the choice of basket or the regime model."""

from bisect import bisect_right
from calendar import monthrange
from datetime import date
from math import ceil

import numpy as np

from .periods import SVD_WINDOWS as WINDOWS
from .timing_data import EQUITY, SECTORS, _NAMES

# Research quality checks. Never fill a missing daily return.
_MIN_COVERAGE = .80


def anniversary(day, months):
    start = date.fromisoformat(day)
    year, month = divmod(start.year * 12 + start.month - 1 + months, 12)
    return date(year, month + 1, min(start.day, monthrange(year, month + 1)[1])).isoformat()


def _change(levels):
    if not np.isfinite(levels).all() or (levels <= 0).any():
        return None
    return float(levels[-1] / levels[0] - 1)


def _fit(x, symbols, previous):
    """Column correlations with unit-variance PCs, signed without future data."""
    std = x.std(axis=0, ddof=1)
    if np.any(std < 1e-12):
        raise ValueError("변동이 없는 계열이 있어 표준화할 수 없습니다.")
    z = (x - x.mean(axis=0)) / std
    u, s, v = np.linalg.svd(z, full_matrices=False)
    shares = s**2 / (s @ s)
    scores = u[:, :3] * np.sqrt(len(x) - 1)
    loads = v[:3] * (s[:3, None] / np.sqrt(len(x) - 1))
    factors = []
    for i, vec in enumerate(loads):
        component = dict(share=float(shares[i]), loadings={}, move=None, anchor=None)
        # Near-degenerate axes are not individually identifiable.
        if s[i] < 1e-10 or any(abs(s[i] - s[j]) < s[i] * 1e-6
                              for j in (i - 1, i + 1) if 0 <= j < len(s)):
            factors.append(component)
            continue
        anchor = int(np.argmax(np.abs(vec)))
        if i == 0 and "SPY" in symbols and abs(vec[symbols.index("SPY")]) >= .5:
            anchor = symbols.index("SPY")
        reference = vec[anchor]
        prior = previous[i]["loadings"] if previous else {}
        if prior and i and set(prior) == set(symbols):
            old = np.array([prior[k] for k in symbols])
            agreement = float(old @ vec / (np.linalg.norm(old) * np.linalg.norm(vec)))
            if abs(agreement) >= .7:
                reference = agreement
                component["aligned"] = True
        if reference < 0:
            vec *= -1
            scores[:, i] *= -1
        component.update(loadings=dict(zip(symbols, vec.tolist(), strict=True)),
                         anchor=symbols[anchor], move=float(scores[-20:, i].mean()))
        factors.append(component)
    return factors, scores


def _exposure(basket, sessions, valid, scores, factors):
    if not basket or not basket.get("levels"):
        return {}
    if basket.get("data_kind") == "synthetic":
        return {"reason": "합성 바스켓과 시장 시세의 요인 상관은 표시하지 않습니다."}
    if basket.get("currency") != "USD":
        return {"reason": "달러 시세와 바스켓 통화가 달라 요인 상관을 보류합니다."}
    dated = dict(zip(basket["dates"], basket["levels"], strict=True))
    levels = np.array([dated.get(d) for d in sessions], dtype=float)
    pairs = np.isfinite(levels) & (levels > 0)
    use = pairs[1:][valid] & pairs[:-1][valid]
    n = int(use.sum())
    if n < ceil(len(scores) * _MIN_COVERAGE) or not pairs[-1]:
        return {"n": n, "reason": "같은 날의 달러 바스켓 수익률이 부족합니다."}
    changes = levels[1:][valid][use] / levels[:-1][valid][use] - 1
    if changes.std() < 1e-12:
        return {"n": n, "reason": "바스켓 변동이 없어 상관을 보류합니다."}
    return {"n": n, "correlations": [
        float(np.corrcoef(changes, scores[use, i])[0, 1])
        if p["loadings"] and scores[use, i].std() > 1e-12 else None for i, p in enumerate(factors)]}


def _panel(values, window):
    # A weekly exploratory fit requires five complete returns for each included ETF.
    # Use the same fixed columns throughout the stock regression and display omissions.
    if window == 5:
        keep = np.isfinite(values[-6:]).all(axis=0)
        if keep[:4].all() and keep.sum() >= 13:
            return values[:, keep], tuple(k for k, ok in zip(EQUITY, keep) if ok)
    return values, EQUITY


def market_scores(dates, prices, window, *, baseline=126):
    """Freeze PC1 before the stock test interval, then project every valid pair with that fit."""
    if window not in WINDOWS or len(dates) < window + baseline + 1:
        return {}
    start = len(dates) - window - baseline - 1
    values = np.column_stack([prices[k][start:] for k in EQUITY]).astype(float)
    values[~np.isfinite(values) | (values <= 0)] = np.nan
    values, symbols = _panel(values, window)
    x = values[1:] / values[:-1] - 1
    valid = np.isfinite(x).all(axis=1)
    base = x[:baseline][valid[:baseline]]
    if len(base) < ceil(baseline * _MIN_COVERAGE):
        return {}
    factors, _ = _fit(base, symbols, None)
    first = factors[0]
    if not first["loadings"]:
        return {}
    # L = sqrt(lambda) v.  Z L / lambda expresses scores in training standard deviations.
    loadings = np.array([first["loadings"][k] for k in symbols])
    z = (x[valid] - base.mean(axis=0)) / base.std(axis=0, ddof=1)
    scores = z @ loadings / (loadings @ loadings)
    return {dates[start+1+i]: float(v) for i, v in zip(np.flatnonzero(valid), scores, strict=True)}


def _residuals(x, first, scores):
    """Last 20 common daily innovations after subtracting the mean and first PC, in bp/day."""
    if not first["loadings"] or len(x) <= 21:
        return {}
    slopes = x.std(axis=0, ddof=1) * [first["loadings"][k] for k in EQUITY]
    residual = x[-20:] - x.mean(axis=0) - scores[-20:, :1] * slopes
    return dict(zip(EQUITY, (residual.mean(axis=0) * 10_000).tolist(), strict=True))


def analyze(dates, prices, window=126, basket=None):
    """Fit each as-of independently. Preserve the US session axis even around gaps."""
    if window not in WINDOWS or not dates or dates != sorted(set(dates)):
        raise ValueError("미국 거래일과 SVD 분석 기간을 확인하세요.")
    values = np.column_stack([prices[k] for k in EQUITY]).astype(float)
    if len(values) != len(dates):
        raise ValueError("시세 기간이 일치하지 않습니다.")
    values[~np.isfinite(values) | (values <= 0)] = np.nan
    results, previous = [], None
    for offset in (-3, -1, 0):
        end = bisect_right(dates, anniversary(dates[-1], offset))
        start = end - window - 1
        point = dict(month=offset, date=dates[end-1] if end else None, n=0, window=window, factors=[])
        results.append(point)
        if start < 0:
            point["reason"] = "분석에 필요한 과거 구간이 부족합니다."
            continue
        levels = values[start:end]
        chosen, symbols = _panel(levels, window)
        point["excluded"] = [k for k in EQUITY if k not in symbols]
        returns = chosen[1:] / chosen[:-1] - 1
        valid = np.isfinite(returns).all(axis=1)
        point.update(n=int(valid.sum()), start=dates[start])
        if not valid[-1]:
            missing = [f"{_NAMES[s]} ({s}) {dates[end+j]}"
                       for j in (-2, -1) for i, s in enumerate(EQUITY) if not np.isfinite(levels[j, i])]
            point["reason"] = "SVD 보류 · 기준일 수익률에 필요한 시세 미확인 · " + ", ".join(missing)
            continue
        if point["n"] < (3 if window == 5 else ceil(window * _MIN_COVERAGE)):
            point["reason"] = f'SVD 보류 · 공통 수익률 {point["n"]}/{window}개로 구간의 80% 미만입니다.'
            continue
        x = returns[valid]
        try:
            factors, scores = _fit(x, symbols, previous)
            sector_factors, _ = _fit(x[:, 4:], symbols[4:], None)
        except (ValueError, np.linalg.LinAlgError):
            point["reason"] = "변동이 없거나 수치 계산에 실패해 요인 분석을 보류합니다."
            continue
        previous = factors
        if len(x) <= 21:
            for factor in factors:
                factor["move"] = None
        recent = min(20, window)
        changes = {k: _change(levels[-recent-1:, i]) for i, k in enumerate(EQUITY)}
        spy, rsp = changes["SPY"], changes["RSP"]
        usable = [s for s in SECTORS if changes[s] is not None]
        point.update(factors=factors, sector_share=sector_factors[0]["share"],
                     residual_bp=_residuals(x, factors[0], scores),
                     changes=changes, change_from=dates[end-recent-1],
                     move_from=dates[start + int(np.flatnonzero(valid)[-min(20, len(x))])],
                     cap_gap=spy - rsp if None not in (spy, rsp) else None,
                     leaders=sorted(usable, key=lambda s: -changes[s]),
                     positive=sum(changes[s] > 0 for s in usable),
                     exposure=_exposure(basket, dates[start:end], valid, scores, factors) if offset == 0 else {})
    return results
