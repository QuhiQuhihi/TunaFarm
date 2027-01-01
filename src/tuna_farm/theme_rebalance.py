"""Quarterly USD stock replay shared by selection, strategy and market timing."""

from datetime import date
from typing import NamedTuple

import numpy as np


class Series(NamedTuple):
    daily: np.ndarray
    levels: np.ndarray
    contributions: np.ndarray
    turnover: np.ndarray
    dates: tuple[str, ...]


def resets(days):
    """First close of each new quarter, excluding initial and terminal closes.

    Callers supply consecutive, validated exchange sessions. A first trading
    day's own return belongs to the old holdings. Only subsequent returns use
    the new allocation. There is no terminal trade in a finite replay.
    """
    if len(days) < 2:
        raise ValueError("연속된 거래일이 부족합니다.")
    previous = date.fromisoformat(days[0])
    indices = []
    for i, day in enumerate(days[1:], 1):
        current = date.fromisoformat(day)
        if current <= previous:
            raise ValueError("분기 조정 기준일의 순서를 확인하세요.")
        if (i < len(days)-1 and current.month in (1, 4, 7, 10)
                and (previous.year, previous.month) != (current.year, current.month)):
            indices.append(i)
        previous = current
    return tuple(indices)


def _marks(days, r, indices):
    r = np.asarray(r, dtype=float)
    if (r.ndim != 2 or not len(r) or r.shape[1] != len(days)-1
            or not np.isfinite(r).all() or (r <= -1).any()):
        raise ValueError("분기 조정에 필요한 일별 종목 수익률을 확인하세요.")
    before, after = np.empty_like(r), np.empty_like(r)
    start = 0
    for end in (*indices, r.shape[1]):
        after[:, start:end] = np.cumprod(1 + r[:, start:end], axis=1)
        before[:, start] = 1
        before[:, start+1:end] = after[:, start:end-1]
        start = end
    if not np.isfinite(after).all() or (after <= 0).any():
        raise ValueError("분기별 종목 가격을 재현할 수 없습니다.")
    return before, after


def relative_prices(days, r):
    """Return start and end marks for each return, based at the last reset."""
    return _marks(days, r, resets(days))


def periods(r):
    """Trailing simple USD returns and sample volatility, annualized at 252."""
    r = np.asarray(r, dtype=float)
    metrics = [{} for _ in r]
    for months, width in ((1, 21), (3, 63), (6, 126), (12, 252), (None, r.shape[1])):
        change = f"change_{months}m" if months else "change"
        vol = f"vol_{months}m" if months else "volatility"
        if width < 2 or r.shape[1] < width:
            for row in metrics:
                row[change] = row[vol] = None
            continue
        sample = r[:, -width:]
        changes = (1 + sample).prod(axis=1) - 1
        vols = sample.std(axis=1, ddof=1) * np.sqrt(252)
        for row, value, risk in zip(metrics, changes, vols, strict=True):
            row[change] = float(value) if np.isfinite(value) else None
            row[vol] = float(risk) if np.isfinite(risk) else None
    return metrics


def series(days, r, w):
    """Replay fixed target shares between quarterly resets, gross of costs.

    The initial allocation starts at the first close. Contributions are
    changes in position value per dollar of initial portfolio value.
    """
    indices = resets(days)
    before, after = _marks(days, r, indices)
    weights = np.asarray(w, dtype=float)
    if (weights.shape != (len(before),) or not np.isfinite(weights).all()
            or (weights < 0).any() or (weights > 1).any() or abs(weights.sum()-1) > 1e-8):
        raise ValueError("저장한 종목별 목표 비중을 확인하세요.")
    start, end = weights @ before, weights @ after
    daily = end / start - 1
    levels = np.r_[1., np.cumprod(1 + daily)]
    contributions = weights * ((after-before) @ (levels[:-1] / start))
    cols = np.array(indices, dtype=int) - 1
    drifted = weights[:, None] * after[:, cols] / end[cols]
    turnover = .5 * np.abs(drifted - weights[:, None]).sum(axis=0)
    if (not np.isfinite(levels).all() or (levels <= 0).any()
            or not np.isfinite(contributions).all() or not np.isfinite(turnover).all()):
        raise ValueError("분기 조정 모의 성과를 재현할 수 없습니다.")
    return Series(daily, levels, contributions, turnover, tuple(days[i] for i in indices))
