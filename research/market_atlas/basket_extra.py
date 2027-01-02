"""Batch Atlas SVD neighbors for every quarterly group (run from TunaFarm root).

From the repository root with PYTHONPATH=src:
    python -B research/market_atlas/basket_extra.py
Needs basket.py, quarterly.json and the same authorized US delivery. The seed
portfolio is reconstructed separately for each observation using the group's
first three members in centrality order. This is a retrospective diagnostic.
"""

import json
import math

# Set BLAS thread limits before NumPy import. No files in the checkout are written.
from basket import SNAPSHOT, WINDOWS, compact, research_engine

# isort: split

import numpy as np
from config import DATA as base
from config import prepare_data

from tuna_farm import theme_neighbors, theme_rebalance, timing_data, timing_stocks

LAYERS = ("upper", "fixed", "dynamic")
LIMIT = 4


def snapshot_groups(snapshot, symbols):
    groups = {}
    by_layer = {}
    for layer in LAYERS:
        by_layer[layer] = []
        for g in snapshot[layer]:
            key = str(g["track"])
            if key in groups:
                raise ValueError("중복된 군집 식별자")
            members = [symbols[i] for i in g["m"][:3]]
            groups[key] = {"seeds": [s[0] for s in members], "dates": {}}
            by_layer[layer].append((key, members))
    return groups, by_layer


def check_sample(panel, day, window, seeds, record, *, engine):
    """Verify ranking, residual correlation and individual-addition TE via the public API."""
    original = engine.analyze(panel, day, window, seeds, seeds)
    if (
        original["start"] != record["start"]
        or original["eligible"] != record["eligible"]
    ):
        raise ValueError("기준일 또는 모집단 불일치")
    for a, b in zip(original["rows"][:LIMIT], record["rows"], strict=True):
        if a["symbol"] != b["symbol"] or not all(
            math.isclose(a[f], b[f], rel_tol=0, abs_tol=5.01e-9)
            for f in ("corr", "after_te")
        ):
            raise ValueError(
                f"후보 검증 불일치 · {day}, {window}, {seeds}, {a['symbol']}"
            )


def compute(panel, snapshot, groups, by_layer, window, *, engine=theme_neighbors):
    day = snapshot["d"]
    end = panel["dates"].index(day) + 1
    dates = tuple(panel["dates"][end - window - 1 : end])
    key = str(window)
    if len(dates) != window + 1 or dates[-1] != day:
        raise ValueError(f"시세 자료판의 거래일 부족 · {day} {window}")
    path, stamp = timing_stocks._source(dates, None, SNAPSHOT)
    spy = tuple(panel["prices"]["SPY"][end - window - 1 : end])
    universe, stocks, x, axis, residual, _ = engine._fit(path, stamp, dates, spy)
    if window == 252 and (
        len(stocks) != len(snapshot["keys"])
        or universe != snapshot["total"]
        or dates[0] != snapshot["start"]
    ):
        raise ValueError("SVD와 시장 지형도의 252일 모집단 또는 시점 불일치")
    pos = {s["symbol"]: i for i, s in enumerate(stocks)}
    valid, indices, sample = [], [], []
    for layer_groups in by_layer.values():
        sampled = False
        for track, members in layer_groups:
            entry = groups[track]
            seeds = entry["seeds"]
            if len(set(seeds)) != 3:
                entry["dates"][key] = {"error": "대표 종목이 3개 미만입니다."}
                continue
            missing = []
            for ticker, _, listing, period, mic, isin, cusip in members:
                s = stocks[pos[ticker]] if ticker in pos else {}
                if (listing, period, mic, isin, cusip) != tuple(
                    s.get(k)
                    for k in ("listing_id", "period_id", "mic", "isin", "cusip")
                ):
                    missing.append(ticker)
            if missing:
                entry["dates"][key] = {
                    "error": f"{', '.join(missing)} · {window + 1}개 유효 종가 또는 식별 정보 부족"
                }
                continue
            if not sampled:
                sample.append(track)
                sampled = True
            valid.append(track)
            indices.append(sorted(pos[s] for s in seeds))
    if not valid:
        return 0, 0

    # Equal target weights cancel in the ratio between consecutive basket marks.
    # These same marks account for drift and quarterly resets in the stock engine.
    before, after = theme_rebalance.relative_prices(dates, x)
    ix = np.asarray(indices)
    b0, b1 = before[ix].sum(1), after[ix].sum(1)
    target = b1 / b0 - 1
    y = target - target.mean(axis=1, keepdims=True)
    y -= (y @ axis)[:, None] * axis
    norm = np.linalg.norm(y, axis=1)
    usable = np.isfinite(norm) & (norm > 1e-12)
    y /= np.where(usable, norm, 1)[:, None]
    scores = np.clip(y @ residual.T, -1.0, 1.0)
    scores[~np.isfinite(scores)] = -np.inf
    scores[np.arange(len(valid))[:, None], ix] = -np.inf
    top = np.argsort(-scores, axis=1, kind="stable")[:, :LIMIT]
    # Each suggestion adds just that one name. Never report a joint portfolio TE.
    added = (b1[:, None, :] + after[top]) / (b0[:, None, :] + before[top]) - 1
    te = (added - target[:, None, :]).std(axis=2, ddof=1) * math.sqrt(252)
    if not np.isfinite(te).all():
        raise ValueError("추적오차 검증 실패")
    successful = 0
    for row, track in enumerate(valid):
        side = groups[track]["dates"]
        if not usable[row]:
            side[key] = {"error": "대표 종목의 잔차 변동이 부족합니다."}
            continue
        rows = []
        for rank, j in enumerate(top[row]):
            if scores[row, j] <= 0:
                break
            s = stocks[j]
            rows.append(
                compact(
                    dict(s, corr=float(scores[row, j]), after_te=float(te[row, rank])),
                    True,
                )
            )
        if not rows:
            side[key] = {"error": "양의 잔차 상관 후보가 없습니다."}
            continue
        successful += 1
        side[key] = {"start": dates[0], "eligible": len(stocks), "rows": rows}
    checked = 0
    for track in sample:
        record = groups[track]["dates"][key]
        if "error" not in record:
            check_sample(
                panel, day, window, groups[track]["seeds"], record, engine=engine
            )
            checked += 1
    if timing_data._stamp(path) != stamp:
        raise ValueError("미국 시세 자료판 변경")
    return successful, checked


def main():
    prepare_data()
    engine = research_engine()
    panel = timing_data.load_panel()
    q = json.loads((base / "quarterly.json").read_text(encoding="utf-8"))
    if (
        not panel["retrospective_only"]
        or panel["currency"] != "USD"
        or q["snapshot"] != SNAPSHOT
        or panel["snapshot"] != SNAPSHOT
    ):
        raise ValueError("미국 시세 자료판, 관측 기간 또는 조사 기준 불일치")
    result = {}
    success = {w: 0 for w in WINDOWS}
    checks = count = 0
    for snapshot in q["snap"]:
        day = snapshot["d"]
        groups, by_layer = snapshot_groups(snapshot, q["symbols"])
        count += len(groups)
        result[day] = groups
        for window in WINDOWS:
            successes, checked = compute(
                panel, snapshot, groups, by_layer, window, engine=engine
            )
            success[window] += successes
            checks += checked
        print(day, len(groups), "groups;", checks, "cumulative checks", flush=True)
    out = base / "extra.json"
    tmp = out.with_suffix(".json.tmp")
    try:
        tmp.write_text(
            json.dumps(
                result, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            ),
            encoding="utf-8",
        )
        tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)
    print(
        count,
        "groups;",
        success,
        "valid windows;",
        checks,
        "API checks;",
        out.stat().st_size,
        "bytes",
    )


if __name__ == "__main__":
    main()
