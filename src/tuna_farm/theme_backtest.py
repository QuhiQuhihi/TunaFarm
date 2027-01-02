"""In-sample gross attribution of a saved stock-PC1 basket, without refitting."""

import math
import sqlite3

import numpy as np

from . import theme_markets, theme_rebalance, timing_data, timing_stocks, timing_theme

_ANNUAL = math.sqrt(252)


def _regional_inputs(basket, members, region, home):
    panel = theme_markets.panel(region, home, saved=basket["snapshot"])
    days, pairs = theme_markets.sample(panel, basket["as_of"], basket["window"])
    if days[0] != basket["start"] or theme_markets.for_seeds(basket["seeds"]) != region:
        raise ValueError("선정 시장과 공통 거래일이 저장 당시와 다릅니다.")
    _, stocks, prices, proxy = theme_markets.quotes(panel["path"], panel["stamp"], days, pairs)
    if timing_data._stamp(panel["path"]) != panel["stamp"]:
        raise ValueError("원화 시세 자료판이 변경됐습니다.")
    position = {s["symbol"]: i for i, s in enumerate(stocks)}
    held = [position[m["symbol"]] for m in members]
    seeds = [position[s] for s in basket["seeds"]]
    for i, m in zip(held, members, strict=True):
        if timing_theme._identity(m) != timing_theme._identity(stocks[i]):
            raise ValueError("선정 당시 종목 식별자와 시세가 일치하지 않습니다.")
    selected = prices[held + seeds]
    daily = selected[:, 1:] / selected[:, :-1] - 1
    if not np.isfinite(daily).all() or (daily.std(axis=1) <= 1e-12).any():
        raise ValueError("원화 수익률을 재현할 수 없습니다.")
    names = {stocks[i]["symbol"]: stocks[i]["name"] for i in seeds}
    return days, daily[:len(held)], daily[len(held):], proxy[1:] / proxy[:-1] - 1, names


def _inputs(basket, home):
    from .workflow_research import _STOCK_METHODS, _basket_members

    if not isinstance(basket, dict) or basket.get("method") not in _STOCK_METHODS:
        raise ValueError("대표 종목과 선정 기간을 저장한 종목 SVD 바스켓이 필요합니다.")
    members = _basket_members(basket)
    snapshot = basket["snapshot"]
    region = theme_markets.market(snapshot)
    if region != "us":
        return _regional_inputs(basket, members, region, home)
    panel = timing_data.load_panel(home)
    if snapshot != panel["snapshot"]:
        raise ValueError("선정 당시 미국 시세 자료판과 일치하지 않습니다.")
    calendar = panel["dates"]
    if basket["as_of"] not in calendar:
        raise ValueError("선정일의 미국 종가를 확인하세요.")
    end = calendar.index(basket["as_of"])
    start = end - basket["window"]
    if start < 0 or calendar[start] != basket["start"]:
        raise ValueError("저장된 선정 기간과 시세의 거래일이 다릅니다.")
    days = tuple(calendar[start:end+1])

    # All selected names, including zero-weight ones, are needed for the
    # equal-weight comparator. The full seed set is independent of membership.
    stocks = timing_theme._resolve(days, len(days)-1, members, home, snapshot)
    held = {s["symbol"] for s in stocks}
    extra = [s for s in basket["seeds"] if s not in held]
    if extra:
        stocks.extend(timing_stocks.resolve(days, extra, home=home, snapshot=snapshot))
    columns = timing_theme._prices(days, stocks, home, snapshot)
    if any(len(c) != len(days) for c in columns):
        raise ValueError("선정 기간의 종목 시세가 빠졌습니다. 종목별 식별 기간과 기업행사를 확인하세요.")
    prices = np.array([[c[d] for d in days] for c in columns])
    daily = prices[:, 1:] / prices[:, :-1] - 1
    if not np.isfinite(daily).all() or (daily.std(axis=1) <= 1e-12).any():
        raise ValueError("선정 당시의 종목별 수익률을 재현할 수 없습니다.")
    spy = np.asarray(panel["prices"]["SPY"][start:end+1], dtype=float)
    if spy.shape != (len(days),) or not np.isfinite(spy).all() or (spy <= 0).any():
        raise ValueError("선정 기간의 미국 대형주(SPY) 시세를 확인하세요.")
    positions = {s["symbol"]: i for i, s in enumerate(stocks)}
    seed_rows = [positions[s] for s in basket["seeds"]]
    seed_names = {stocks[i]["symbol"]: stocks[i]["name"] for i in seed_rows}
    return days, daily[:len(members)], daily[seed_rows], spy[1:] / spy[:-1] - 1, seed_names


def _metrics(replay, target):
    """Mean one-way turnover over the actual quarterly rebalances."""
    daily, growth, turnover = replay.daily, replay.levels, replay.turnover
    metrics = dict(total_return=float(growth[-1] - 1),
                   volatility=float(daily.std(ddof=1) * _ANNUAL),
                   max_drawdown=float(np.max(1 - growth / np.maximum.accumulate(growth))),
                   tracking_error=float((daily - target).std(ddof=1) * _ANNUAL),
                   turnover=float(turnover.mean()) if turnover.size else None,
                   turnover_total=float(turnover.sum()))
    if not all(v is None or math.isfinite(v) for v in metrics.values()):
        raise ValueError("모의 성과와 일별 비중을 확인하세요.")
    return dict(metrics, turnovers=turnover.tolist())


def _check_selection(basket, metrics, stocks, seeds, w):
    """Verify the original selection TE on its own clock, without refitting."""
    quarterly = basket["method"] == "stock_pc1_quarterly"
    for key, saved in (("basket", "tracking_error"), ("equal", "equal_te")):
        if saved not in basket:
            continue
        if quarterly:
            observed = metrics[key]["tracking_error"]
        else:
            daily = w @ stocks if key == "basket" else stocks.mean(axis=0)
            observed = (daily - seeds.mean(axis=0)).std(ddof=1) * _ANNUAL
        if not math.isclose(observed, basket[saved], abs_tol=1e-9, rel_tol=1e-9):
            raise ValueError("선정 당시 추적오차와 재현 결과가 다릅니다. 종목과 비중을 확인하세요.")
    return "quarterly" if quarterly else "daily"


def _report(basket, days, stocks, seeds, spy, seed_names):
    members = basket["members"]
    equal = np.full(len(members), 1 / len(members))
    w = np.asarray(basket.get("weights", equal), dtype=float)
    seed_weights = np.full(len(seeds), 1 / len(seeds))
    paths = dict(basket=theme_rebalance.series(days, stocks, w),
                 seeds=theme_rebalance.series(days, seeds, seed_weights),
                 equal=theme_rebalance.series(days, stocks, equal),
                 spy=theme_rebalance.series(days, spy[None, :], np.ones(1)))
    metrics = {key: _metrics(path, paths["seeds"].daily) for key, path in paths.items()}
    growth = {key: (100 * path.levels).tolist() for key, path in paths.items()}
    growth["dates"] = list(days)
    original = _check_selection(basket, metrics, stocks, seeds, w)
    rebalance_dates = paths["basket"].dates
    linked = paths["basket"].contributions
    periods = theme_rebalance.periods(stocks)
    contributions = [dict(**m, weight=float(w[i]), **periods[i],
                          contribution=float(linked[i]), seed=m["symbol"] in basket["seeds"])
                     for i, m in enumerate(members)]
    residual = metrics["basket"]["total_return"] - math.fsum(linked)
    if (not math.isfinite(residual)
            or abs(residual) > 1e-9 * max(1., abs(metrics["basket"]["total_return"]))):
        raise ValueError("종목별 기여도와 누적 수익률이 일치하지 않습니다.")
    concentration = dict(count=len(w), active=int((w > 0).sum()), top1=float(w.max()),
                         top3=float(np.sort(w)[-3:].sum()), hhi=float(w @ w),
                         seed_weight=math.fsum(r["weight"] for r in contributions if r["seed"]))
    return dict(start=days[0], as_of=days[-1], window=len(days)-1, turnover_days=len(rebalance_dates),
                rebalance="quarterly", rebalance_dates=list(rebalance_dates), selection_rebalance=original,
                weighting=basket.get("weighting", "equal"), snapshot=basket["snapshot"],
                **theme_markets.describe(theme_markets.market(basket["snapshot"])),
                in_sample=True, seeds=list(basket["seeds"]), seed_names=seed_names,
                metrics=metrics, growth=growth,
                concentration=concentration, contributions=contributions, residual=residual)


def analyze(basket, *, home=None):
    """Reproduce the saved sample only. No live returns, re-optimization or writes."""
    try:
        with np.errstate(divide="raise", over="raise", invalid="raise"):
            return _report(basket, *_inputs(basket, home))
    except (KeyError, TypeError, IndexError, sqlite3.Error, OSError, ArithmeticError):
        raise ValueError("저장한 바스켓의 분석 조건과 시세 자료를 확인하세요.") from None
