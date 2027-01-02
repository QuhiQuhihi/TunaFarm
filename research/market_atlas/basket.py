"""Precompute the four Atlas basket examples on Tuna Farm's pinned US delivery.

From the repository root with PYTHONPATH=src:
    python -B research/market_atlas/basket.py

Uses only the existing local delivery (TUNA_FARM_DELIVERY or project default).
The static seed choices reflect a retrospective review. Replaying earlier
dates does not establish that a cluster or its persistence was known then.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
import os
import sys
from importlib.util import module_from_spec
from pathlib import Path

sys.dont_write_bytecode = True
for key in (
    "OPENBLAS_NUM_THREADS",
    "OMP_NUM_THREADS",
    "MKL_NUM_THREADS",
    "BLIS_NUM_THREADS",
):
    os.environ[key] = "1"

import numpy as np
from config import DATA as base
from config import prepare_data

from tuna_farm import theme_neighbors, theme_rebalance, timing_data, timing_stocks

SNAPSHOT = "8009bc3eafb0d070d24a34a224e109eeaa6261cfb89c64d42140498bf1037bab"
WINDOWS = (40, 120, 252, 504)
LIMIT = 8
OUT = base / "basket.json"
# Each fixed trio belongs to the corresponding original Dynamic Tree Cut group.
CASES = {
    "power": ("2025-06-30", ("VRT", "ETN", "VST")),
    "semi": ("2024-09-30", ("AMAT", "KLAC", "ONTO")),
    "gold": ("2025-03-31", ("NEM", "CDE", "HL")),
    "grid": ("2025-12-31", ("PWR", "EME", "MTZ")),
}
# Names for display only. Never map observations by name or repair identifier gaps.
NAMES = {
    "US92537N1081": "버티브",
    "IE00B8KQN827": "이튼",
    "US92840M1027": "비스트라",
    "US21037T1097": "콘스텔레이션 에너지",
    "US36828A1016": "GE 버노바",
    "IE00BDVJJQ56": "엔벤트 일렉트릭",
    "US6293775085": "NRG 에너지",
    "US0320951017": "암페놀",
    "US6078281002": "모딘 매뉴팩처링",
    "US4435106079": "허벨",
    "US0382221051": "어플라이드 머티어리얼즈",
    "US4824801009": "KLA",
    "US6833441057": "온토 이노베이션",
    "US5128071082": "램리서치",
    "US5128073062": "램리서치",
    "US8807701029": "테라다인",
    "US55306N1046": "MKS 인스트루먼츠",
    "US6516391066": "뉴몬트",
    "US1921085049": "코어 마이닝",
    "US4227041062": "헤클라 마이닝",
    "US74762E1029": "퀀타 서비스",
    "US29084Q1004": "엠코 그룹",
    "US5763231090": "마스텍",
    "US1999081045": "컴포트 시스템즈 USA",
    "US8592411016": "스털링 인프라스트럭처",
    "US04010E1091": "아르간",
    "US55405W1045": "MYR 그룹",
}


def research_engine():
    """Use the historical Atlas windows only in the offline CLI.

    c345f76's stock engine accepts only 252/504 sessions, although its math
    uses the requested window throughout. Load a private instance for those
    checkouts. Never replace the application's module or its supported windows.
    """
    if set(WINDOWS).issubset(theme_neighbors.WINDOWS):
        return theme_neighbors
    if theme_neighbors.WINDOWS != (252, 504):
        raise ValueError("40·120·252·504일을 지원하는 종목 발굴 모듈이 필요합니다.")
    spec = theme_neighbors.__spec__
    engine = module_from_spec(spec)
    spec.loader.exec_module(engine)
    engine.WINDOWS = WINDOWS
    return engine


def quarter_ends(dates):
    # Last supplied US session of each complete quarter in the specified range.
    ends = {day[:7]: day for day in dates}
    months = [
        f"{year}-{month:02}"
        for year in (2024, 2025, 2026)
        for month in (3, 6, 9, 12)
        if (year, month) <= (2026, 9)
    ]
    if dates[-1] < "2026-10-01":
        raise ValueError("2026년 9월 말의 전체 자료판을 확인하세요.")
    return [ends[month] for month in months]


def compact(row, candidate=False):
    data = {
        "symbol": row["symbol"],
        "name": NAMES.get(row["isin"], row["name"]),
        "corr": round(row["corr"], 8) if row["corr"] is not None else None,
    }
    if candidate:
        data["after_te"] = round(row["after_te"], 8)
    return data


def validate(panel, day, window, seeds, result, rows):
    """Cross-check each individual addition with a full four-stock replay."""
    end = panel["dates"].index(day) + 1
    dates = tuple(panel["dates"][end - window - 1 : end])
    symbols = [r["symbol"] for r in rows]
    if (
        len(dates) != window + 1
        or dates[0] != result["start"]
        or dates[-1] != day
        or tuple(r["symbol"] for r in result["seeds"]) != seeds
        or result["tracking_error"] != 0
        or result["currency"] != "USD"
        or len(symbols) != len(set(symbols))
        or set(symbols).intersection(seeds)
        or not rows
        or not all(0 < r["corr"] <= 1 for r in rows)
        or any(a["corr"] < b["corr"] for a, b in itertools.pairwise(rows))
    ):
        raise ValueError(f"종목 구성 또는 평가 구간 불일치 · {day} {window}일")
    path, stamp = timing_stocks._source(dates, None, panel["snapshot"])
    _, stocks, prices, _ = timing_stocks._quotes(path, stamp, dates)
    index = {s["isin"]: i for i, s in enumerate(stocks)}
    p = prices[[index[r["isin"]] for r in result["seeds"] + rows]]
    r = p[:, 1:] / p[:, :-1] - 1
    target = theme_rebalance.series(dates, r[:3], np.full(3, 1 / 3)).daily
    for idx, row in enumerate(rows, 3):
        basket = theme_rebalance.series(
            dates, r[[0, 1, 2, idx]], np.full(4, 0.25)
        ).daily
        te = float((basket - target).std(ddof=1) * math.sqrt(252))
        if not math.isclose(te, row["after_te"], abs_tol=1e-11, rel_tol=1e-10):
            raise ValueError(f"추적오차 불일치 · {day} {window}일 {row['symbol']}")


def compare(panel, day, window, seeds, *, engine=theme_neighbors):
    try:
        # Candidate scores and after_te come directly from the current SVD engine.
        result = engine.analyze(panel, day, window, seeds, seeds)
    except ValueError as exc:
        return {"error": str(exc)}
    rows = result["rows"][:LIMIT]
    validate(panel, day, window, seeds, result, rows)
    return {
        "start": result["start"],
        "eligible": result["eligible"],
        "universe": result["universe"],
        "seeds": [compact(s) for s in result["seeds"]],
        "rows": [compact(r, True) for r in rows],
    }


def main():
    prepare_data()
    engine = research_engine()
    panel = timing_data.load_panel()
    if (
        panel["snapshot"] != SNAPSHOT
        or not panel["retrospective_only"]
        or panel["currency"] != "USD"
    ):
        raise ValueError("미국 달러 시세 자료판과 사후 연구 기준을 확인하세요.")
    dates = quarter_ends(panel["dates"])
    source = {
        m.__name__: hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest()
        for m in (engine, theme_rebalance, timing_stocks, timing_data)
    }
    meta = {
        "snapshot": SNAPSHOT,
        "dates": dates,
        "windows": WINDOWS,
        "limit": LIMIT,
        "currency": "USD",
        "retrospective": True,
        "engine": source,
        "corr": "미국 주식의 시장 1요인을 제거한 일수익률 잔차 상관. 양수인 후보 중 상위 8개.",
        "after_te": "대표 3종목에 후보 한 종목만 추가한 동일비중 바스켓의 연환산 추적오차. "
        "기준은 대표 3종목 동일비중. 양쪽 모두 분기 조정, 표본 표준편차 × √252, 비용 차감 전, 소수 단위.",
    }
    cases = {
        k: {"formed": formed, "seeds": seeds, "dates": {}}
        for k, (formed, seeds) in CASES.items()
    }
    withheld = 0
    for day in dates:
        for case in cases.values():
            case["dates"][day] = {}
        # Share the engine's public matrix cache across seeds, never across dates.
        for window in WINDOWS:
            for key, case in cases.items():
                record = compare(panel, day, window, case["seeds"], engine=engine)
                case["dates"][day][str(window)] = record
                if "error" in record:
                    withheld += 1
                    print(day, window, key, record["error"], flush=True)
        print(day, "complete", flush=True)
    if any("error" in case["dates"][case["formed"]]["252"] for case in cases.values()):
        raise ValueError("테마가 형성된 분기의 252일 결과를 확인하세요.")
    output = json.dumps(
        {"meta": meta, "cases": cases},
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )
    tmp = OUT.with_suffix(".json.tmp")
    try:
        tmp.write_text(output, encoding="utf-8")
        tmp.replace(OUT)
    finally:
        tmp.unlink(missing_ok=True)
    print(
        len(dates) * len(WINDOWS) * len(cases),
        "cases;",
        withheld,
        "withheld;",
        OUT.stat().st_size,
        "bytes",
    )


if __name__ == "__main__":
    main()
