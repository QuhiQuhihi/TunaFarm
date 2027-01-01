"""Tracking-error optimization with one or two budgets at each rebalance."""

import math

import numpy as np

from . import theme_rebalance

_FAIL = "목표 비중과 추적오차의 최적화 결과를 확인할 수 없습니다."
_TOL = 1e-11
_STATIONARY_TOL = math.sqrt(np.finfo(float).eps)


def _solve(excess, groups):
    """Constrained least squares by a primal active set, with a dual gap check.

    excess has shape (days, names). Center before fitting: the objective is
    tracking-error variance, so a constant difference in returns is excluded.
    """
    w = np.zeros(excess.shape[1])
    for idx, budget in groups:
        w[idx] = budget / len(idx)
    free = w > 0
    a = excess - excess.mean(axis=0)
    scale = np.linalg.norm(a[:, free], axis=0).max()
    if not np.isfinite(scale):
        raise ValueError(_FAIL)
    if not scale:
        return w
    a[:, ~free] = 0.  # Zero-budget names cannot enter the active set.
    a /= scale
    for _ in range(10 * len(w) + 20):
        # Fund each change by an opposite change in its group's anchor. This
        # satisfies both budgets without inverting a singular covariance matrix.
        cols, anchors = [], []
        for idx, _ in groups:
            live = idx[free[idx]]
            cols.extend(live[1:])
            anchors.extend([live[0]] * (len(live) - 1))
        if cols:
            moves = a[:, cols] - a[:, anchors]
            delta = np.linalg.lstsq(moves, -(a @ w), rcond=None)[0]
            step = np.zeros_like(w)
            step[cols] = delta
            np.add.at(step, anchors, -delta)
            blocked = np.flatnonzero(w + step < -_TOL)
            if len(blocked):
                # Stop at the first zero on the line to this face's minimizer.
                hit = blocked[np.argmin(-w[blocked] / step[blocked])]
                w += step * (-w[hit] / step[hit])
                w[hit] = 0.
                free[hit] = False
                continue
            w = np.maximum(0., w + step)

        # The directional derivative to the best feasible vertex gives a
        # global optimality certificate, even for linearly dependent stocks.
        grad = a.T @ (a @ w)
        gap = 0.
        enter, violation = None, 0.
        for idx, budget in groups:
            if abs(w[idx].sum() - budget) > _TOL:
                raise ValueError(_FAIL)
            best = idx[grad[idx].argmin()]
            gap += w[idx] @ grad[idx] - budget * grad[best]
            improvement = grad[idx[free[idx]]].mean() - grad[best]
            if not free[best] and improvement > violation:
                enter, violation = best, improvement
        if math.isfinite(gap) and abs(gap) <= _TOL and np.isfinite(w).all() and (w >= 0).all():
            return w
        if enter is None:
            break
        free[enter] = True
    raise ValueError(_FAIL)


def validate_seed_pct(seed_pct):
    if type(seed_pct) is not int or not 0 <= seed_pct <= 100:
        raise ValueError("대표 종목 비중은 0~100% 사이의 정수로 입력하세요.")


def _residual(before, after, target, w):
    excess = (w @ after) / (w @ before) - 1 - target
    return excess - excess.mean()


def _stationary(w, groups, error, jac, before):
    """First-order conditions on each simplex and curvature on its active face."""
    grad = jac @ error
    gap = sum(w[idx] @ grad[idx] - budget * grad[idx].min() for idx, budget in groups)
    # Scale the stopping threshold down as well for low-volatility returns.
    scale = max(1e-12, error @ error, min(1., float((jac * jac).sum(axis=1).max())))
    if not math.isfinite(gap) or abs(gap) > _STATIONARY_TOL * scale:
        return False
    # The ratio of two portfolio marks is nonlinear. A stationary maximum
    # can also have zero first derivative; check the true variance Hessian.
    anchors, others = [], []
    for idx, _ in groups:
        live = idx[w[idx] > _TOL]
        anchors.extend([live[0]] * (len(live) - 1))
        others.extend(live[1:])
    if others:
        differences = jac[others] - jac[anchors]
        drift = (before[others] - before[anchors]) / (w @ before)
        correction = (differences * error) @ drift.T
        centered = differences - differences.mean(axis=1, keepdims=True)
        eig = np.linalg.eigvalsh(centered @ centered.T - correction - correction.T)
        if eig[0] < -1e-9 * max(1e-12, eig[-1]):
            return False
    return True


def _quarterly(before, after, target, groups, start):
    """Constrained Gauss-Newton with backtracking on actual quarterly TE.

    The linearized subproblem is convex. The full drift-aware problem is
    not necessarily convex, so convergence certifies stationarity only.
    """
    w = start.copy()
    error = _residual(before, after, target, w)
    for _ in range(100):
        base = w @ before
        gross = (w @ after) / base
        jac = (after - before * gross) / base
        if _stationary(w, groups, error, jac, before):
            return w, error
        # Every feasible vector sums to one, and J(w) @ w = 0. Each column
        # therefore carries the same residual intercept in the local model.
        step = _solve((jac + error).T, groups) - w
        directional = step @ jac
        descent = directional @ error
        if not descent < 0:
            break
        for i in range(32):
            alpha = 2. ** -i
            candidate = w + alpha * step
            # For the ratio of two marks, the exact change in daily return is
            # the directional derivative times step size and old/new notional.
            # Compare changes directly: near convergence recomputing both
            # losses can round away a genuine improvement and stall the search.
            change = alpha * directional * base / (candidate @ before)
            change -= change.mean()
            if change @ (2 * error + change) <= 2e-4 * alpha * descent:
                w = candidate
                error = _residual(before, after, target, w)
                break
        else:
            break
    raise ValueError(_FAIL)


def optimize(x, target, selected, seeds, seed_pct, *, days=None):
    """Compare against within-group equal targets under the same reset budgets.

    Supplying session dates enables quarterly drift. The undated case is the
    original daily model for historical comparisons.
    """
    validate_seed_pct(seed_pct)
    if not selected:
        return [], None, None, None
    order = np.argsort(selected)
    selected = np.asarray(selected)[order]
    retained = np.isin(selected, seeds)
    effective = 100 if retained.all() else seed_pct if retained.any() else 0
    if effective == 100 and int(retained.sum()) == len(seeds):
        # All seed constituents are present, so exact replication is feasible.
        return (retained[np.argsort(order)].astype(float) / len(seeds)).tolist(), 0., effective, 0.
    groups = [(np.flatnonzero(mask), pct / 100)
              for mask, pct in ((retained, effective), (~retained, 100-effective)) if pct]
    returns = x[selected]
    equal = np.zeros(len(selected))
    for idx, budget in groups:
        equal[idx] = budget / len(idx)
    try:
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            if days is None:
                w = _solve(returns.T - target[:, None], groups)
                excess, baseline = w @ returns - target, equal @ returns - target
            else:
                before, after = theme_rebalance.relative_prices(days, returns)
                baseline = _residual(before, after, target, equal)
                w, excess = _quarterly(before, after, target, groups, equal)
            te = float(excess.std(ddof=1) * math.sqrt(252))
            equal_te = float(baseline.std(ddof=1) * math.sqrt(252))
    except (ArithmeticError, np.linalg.LinAlgError):
        raise ValueError(_FAIL) from None
    if (not math.isfinite(te) or not math.isfinite(equal_te) or not np.isfinite(w).all()
            or te > equal_te + _TOL or abs(w.sum() - 1.) > _TOL or (w < 0).any() or (w > 1).any()
            or any(abs(w[idx].sum() - budget) > _TOL for idx, budget in groups)):
        raise ValueError(_FAIL)
    return w[np.argsort(order)].tolist(), te, effective, equal_te
