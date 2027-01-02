"""Contemporaneous stock similarity for a user-selected equity theme.

Only the public point-in-time stock matrix and PC1 projection are cached. Seed
choices and basket edits stay request-local. All comparisons are in-sample.
"""

import math
import re
import sqlite3
from functools import lru_cache

import numpy as np

from . import theme_markets, theme_rebalance, theme_weights, timing_data, timing_stocks
from .history_source import exchange_date
from .periods import THEME_PRESETS, THEME_WINDOWS as WINDOWS, basket_label

_MAX_SIZE = 30
_EPS = 1e-12


def _symbols(values, *, seed=False):
    if (not isinstance(values, (list, tuple))
            or not (3 <= len(values) <= 5 if seed else len(values) <= _MAX_SIZE)):
        raise ValueError("대표 종목은 3~5개를 선택하세요." if seed else "바스켓은 최대 30종목입니다.")
    if not all(isinstance(s, str) and s.isascii()
               and re.fullmatch("[A-Za-z0-9]{1,8}([./-][A-Za-z0-9]{1,3})?", s.strip()) for s in values):
        raise ValueError("상장 주식의 종목 코드를 확인하세요.")
    tickers = [s.strip().upper() for s in values]
    if len(set(tickers)) != len(tickers):
        raise ValueError("중복된 종목은 한 번만 선택하세요.")
    return tickers


def _basis(returns, spy, label="미국 대형주(SPY)"):
    """Columns of the time-space Gram matrix span the left singular vectors.

    Each stock is centered and unit length, equivalent to z-scoring then
    dividing by sqrt(T-1). The reference ETF orients PC1 but is not in the fit.
    """
    z = returns - returns.mean(axis=1, keepdims=True)
    z /= np.linalg.norm(z, axis=1, keepdims=True)
    eigenvalues, vectors = np.linalg.eigh(z.T @ z)
    if eigenvalues[-1] - eigenvalues[-2] <= 1e-8 * eigenvalues[-1]:
        raise ValueError("첫 번째 요인을 분리할 수 없습니다. 비교 기간을 바꿔 보세요.")
    axis = vectors[:, -1]
    proxy = spy - spy.mean()
    size = np.linalg.norm(proxy)
    if size <= _EPS or not np.isfinite(size):
        raise ValueError(f"{label}의 변동을 확인할 수 없습니다.")
    corr = float(axis @ (proxy / size))
    if not math.isfinite(corr) or abs(corr) <= _EPS:
        raise ValueError(f"첫 번째 요인과 {label}의 관계를 확인할 수 없습니다.")
    if corr < 0:
        axis = -axis
    z -= np.outer(z @ axis, axis)
    norm = np.linalg.norm(z, axis=1)
    # Perfect alignment with PC1 leaves no residual correlation to report.
    z /= np.where(norm > _EPS, norm, np.nan)[:, None]
    return axis, z, min(abs(corr), 1.)


@lru_cache(maxsize=2)
def _fit(path, stamp, days, spy_prices):
    universe, stocks, prices, _ = timing_stocks._quotes(path, stamp, days)
    return _project(universe, stocks, prices, spy_prices, "미국 대형주(SPY)")


@lru_cache(maxsize=3)
def _regional_fit(path, stamp, days, pairs):
    return _project(*theme_markets.quotes(path, stamp, days, pairs), "KODEX 200 (069500)")


def _project(universe, stocks, prices, reference, label):
    valid = np.isfinite(prices).all(axis=1) & (prices > 0).all(axis=1)
    with np.errstate(invalid="ignore", divide="ignore", over="ignore"):
        raw = prices[:, 1:] / prices[:, :-1] - 1
        valid &= np.isfinite(raw).all(axis=1) & (raw.std(axis=1) > _EPS)
    members = [s for s, ok in zip(stocks, valid, strict=True) if ok]
    if len(members) < 3:
        raise ValueError("전체 기간의 유효한 주식 시세가 부족합니다.")
    x = raw[valid]
    proxy = np.asarray(reference, dtype=float)
    if proxy.shape != (prices.shape[1],) or not np.isfinite(proxy).all() or (proxy <= 0).any():
        raise ValueError(f"{label}의 시세가 빠진 날짜가 있습니다.")
    axis, residual, market_corr = _basis(x, proxy[1:] / proxy[:-1] - 1, label)
    for a in (axis, residual, x):
        a.flags.writeable = False
    return universe, members, x, axis, residual, market_corr


def _comparison(days, x, selected, target, indices):
    """Quarterly equal-weight comparisons, including a single add/remove."""
    before, after = theme_rebalance.relative_prices(days, x[indices])
    positions = {asset: i for i, asset in enumerate(indices)}
    held = set(selected)
    scale = math.sqrt(252)

    def compare(members):
        if not 1 <= len(members) <= _MAX_SIZE:
            return None
        keep = [positions[i] for i in sorted(members)]
        daily = after[keep].sum(axis=0) / before[keep].sum(axis=0) - 1
        te = float(np.std(daily - target, ddof=1) * scale)
        if not math.isfinite(te):
            raise ValueError("바스켓의 추적오차를 계산할 수 없습니다.")
        return te

    return compare(held), {i: compare(held ^ {i}) for i in indices}


def analyze(panel, as_of, window, seeds, symbols, query="", *, home=None, seed_pct=60):
    """Rank positive PC1-residual correlations. Return decimal annualized TE.

    as_of is an exact common session. The window ends at its close. Neither a
    missing name nor a missing price can shorten the common observation set.
    """
    seed_tickers = _symbols(seeds, seed=True)
    basket = _symbols(symbols)
    theme_weights.validate_seed_pct(seed_pct)
    if type(window) is not int or window not in WINDOWS:
        choices = "·".join(map(basket_label, THEME_PRESETS))
        raise ValueError(f"비교 기간은 {choices} 중에서 선택하세요.")
    if not isinstance(query, str) or len(query) > 96:
        raise ValueError("검색할 종목명이나 티커를 확인하세요.")
    region = theme_markets.for_seeds(seed_tickers)
    if region != panel.get("market", "us"):
        raise ValueError("대표 종목과 선택한 시장의 시세 자료판이 다릅니다.")
    try:
        if region == "us":
            try:
                end = panel["dates"].index(exchange_date(as_of)) + 1
                days = tuple(panel["dates"][end-window-1:end])
                if end <= window or not panel["snapshot"]:
                    raise ValueError
                path, stamp = timing_stocks._source(days, home, panel["snapshot"])
                spy = tuple(panel["prices"]["SPY"][end-window-1:end])
            except (ValueError, KeyError, TypeError, AttributeError, OSError, sqlite3.Error):
                raise ValueError(f"기준일까지 {window}거래일의 수익률을 계산할 미국 종가 {window + 1}개와 시세 자료판을 확인하세요."
                                 + theme_markets.history_hint(window)) from None
            fit = _fit(path, stamp, days, spy)
        else:
            days, pairs = theme_markets.sample(panel, as_of, window)
            path, stamp = panel["path"], panel["stamp"]
            fit = _regional_fit(path, stamp, days, pairs)
        universe, stocks, x, axis, residual, market_corr = fit
        if timing_data._stamp(path) != stamp:
            raise ValueError("분석 중 시세가 바뀌었습니다. 다시 조회하세요.")
    except (sqlite3.Error, OSError, KeyError, TypeError, ArithmeticError, np.linalg.LinAlgError):
        raise ValueError("종목 식별 정보와 종가를 확인하세요.") from None
    position = {s["symbol"]: i for i, s in enumerate(stocks)}
    missing = [s for s in dict.fromkeys(seed_tickers + basket) if s not in position]
    if missing:
        raise ValueError(f"{', '.join(missing)} · 해당 기간의 시세 또는 종목 식별 정보가 부족합니다."
                         + theme_markets.history_hint(window))
    seed_indices = [position[s] for s in seed_tickers]
    selected = [position[s] for s in basket]

    # The same quarterly equal-weight benchmark drives residual correlation,
    # tracking error and the later frozen strategy replay.
    equal = np.full(len(seed_indices), 1 / len(seed_indices))
    target = theme_rebalance.series(days, x[sorted(seed_indices)], equal).daily
    y = target - target.mean()
    y -= (axis @ y) * axis
    norm = np.linalg.norm(y)
    if norm <= _EPS or not math.isfinite(norm):
        raise ValueError("시장 요인을 제외한 대표 종목 바스켓의 변동이 부족합니다.")
    scores = np.clip(residual @ (y / norm), -1., 1.)
    order = np.argsort(-scores, kind="stable")
    leaders = [int(i) for i in order if i not in seed_indices and scores[i] > 0][:100]
    hits = timing_stocks._lookup(stocks, query.strip()) if query.strip() else []
    matches = [i for i in hits if i not in seed_indices][:30]
    indices = list(dict.fromkeys(seed_indices + selected + leaders + matches))
    te, after = _comparison(days, x, selected, target, indices)
    weights, optimized_te, effective_pct, equal_te = theme_weights.optimize(
        x, target, selected, seed_indices, seed_pct, days=days)
    recent = dict(zip(indices, theme_rebalance.periods(x[indices]), strict=True))
    # An exact match to the seed portfolio has zero tracking error.
    difference = set(selected).symmetric_difference(seed_indices)
    if not difference:
        te = 0.
    elif len(difference) == 1:
        after[difference.pop()] = 0.

    def row(i):
        result = {k: stocks[i][k] for k in ("symbol", "name", "isin", "mic", "listing_id")}
        return dict(result, corr=float(scores[i]) if np.isfinite(scores[i]) else None,
                    after_te=after.get(i), **recent[i])

    return dict(**theme_markets.describe(region), method="stock_pc1_quarterly", rebalance="quarterly",
                eligible=len(stocks), universe=universe, start=days[0], market_corr=market_corr,
                weights=weights, optimized_te=optimized_te, group_equal_te=equal_te,
                seed_pct=seed_pct, effective_pct=effective_pct,
                tracking_error=te, rows=[row(i) for i in leaders], matches=[row(i) for i in matches],
                seeds=[row(i) for i in seed_indices], members=[row(i) for i in selected])
