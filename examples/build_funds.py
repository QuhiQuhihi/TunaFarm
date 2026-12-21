"""Regenerate the two synthetic KRW equity ETF cases. No external data or calendars."""

import json
from datetime import date, timedelta
from math import isclose, prod
from pathlib import Path

ROOT = Path(__file__).parent
BENCHMARK = "KOREA 100 TR"
BASIS = "원화 총수익률 · 동일 종가 기준 · 기간 중 분배금 없음"
DAYS = [date(2026, 10, 30) + timedelta(days=i) for i in range(47)]
DAYS = [day.isoformat() for day in DAYS if day.weekday() < 5]

# Synthetic index levels and cumulative differences in KRW per 10,000 starting NAV.
INDEX = (
    10000, 10042, 9982, 10029, 10110, 10090, 10152, 10120, 10192, 10231, 10193,
    10102, 10145, 10071, 10084, 10168, 10276, 10212, 10240, 10291, 10317, 10264,
    10215, 10238, 10312, 10274, 10379, 10401, 10366, 10313, 10379, 10334, 10356,
)
GAPS = {
    "passive": (0, -0.4, -0.6, -0.1, -0.3, -1, -0.7, -1.3, -1.6, -1.4, -2, -1.6, -1.4,
                -1.5, -2, -1.9, -2.5, -2.9, -2.7, -2.2, -2.6, -3, -2.6, -2.8, -3.2,
                -3.6, -3.1, -3.2, -3.8, -3.5, -4, -4.6, -5),
    "active": (0, -12, -4, 11, 31, 17, 23, 14, -1, 32, 44, 21, 37, 26, 49, 63, 50,
               44, 70, 65, 81, 57, 51, 42, 61, 90, 86, 112, 93, 99, 126, 103, 119),
}

# Security ID, fictional name, sector, full-period return in bp, proposed active rationale.
ASSETS = (
    ("K101", "다온반도체", "정보기술", 900, "현금흐름 개선 기대를 유지하되 단일 종목 집중도를 낮춘다."),
    ("K102", "새빛전기", "정보기술", 400, "수주 잔고가 매출로 전환되는지 확인하며 비중을 유지한다."),
    ("K103", "한울모빌리티", "경기소비재", 100, "판촉비 증가에 따른 수익성 하락 위험을 반영한다."),
    ("K104", "누리금융", "금융", -200, "대손비용 증가 가능성을 반영해 비중 축소를 검토한다."),
    ("K105", "온결바이오", "헬스케어", 600, "반복 매출 비중 확대를 가정해 추가 편입을 검토한다."),
    ("K106", "이음소프트", "정보기술", 800, "구독 갱신율 상승이 이어지면 영업이익률 개선을 기대한다."),
    ("K107", "해솔에너지", "에너지", -400, "원재료 가격 민감도를 줄이기 위해 낮은 비중을 유지한다."),
    ("K108", "가람신소재", "소재", -300, "원가 부담이 완화될 때까지 재편입을 보류한다."),
    ("K109", "온샘로보틱스", "산업재", 950, "자동화 수요 증가를 가정하되 신규 수주 추이를 확인한다."),
    ("CASH", "원화 현금", "현금", 15, "환매 대응을 위한 현금 비중을 유지한다."),
)
STOCKS = [row[0] for row in ASSETS[:-1]]

# Each weight vector is in bp. Attribution uses starting positions, never ending weights.
START = {
    "index":   (2200, 1600, 1400, 1300, 1200, 1000, 700, 600,   0,   0),
    "passive": (2197, 1598, 1402, 1298, 1196,  998, 698, 601,   0,  12),
    "active":  (2600, 1800,  900, 1000, 1400, 1200, 400, 200, 300, 200),
}
END = {
    "index":   (2200, 1650, 1365, 1230, 1228, 1043, 649,   0, 635,   0),
    "passive": (2197, 1648, 1367, 1228, 1224, 1041, 647,   0, 636,  12),
    "active":  (2500, 1700,  800, 1000, 1500, 1200, 300,   0, 800, 200),
    "target":  (2400, 1700,  800,  900, 1600, 1300, 300,   0, 800, 200),
}
PRIOR = (2316, 1607, 1365, 1230, 1228, 1043, 649, 562, 0)


def stamp(day, hour="15:30"):
    return f"{day}T{hour}:00+09:00"


def series(values, hour):
    assert len(values) == len(DAYS)
    return [
        {"start_at": stamp(DAYS[i - 1]), "end_at": stamp(DAYS[i]),
         "available_at": stamp(DAYS[i], hour), "return": round(values[i] / values[i - 1] - 1, 14)}
        for i in range(1, len(DAYS))
    ]


def snapshots(strategy, navs):
    # Unit counts vary in creation-unit increments. The passive example has 20m
    # units on the effective date and no changes across the rebalance close.
    active = strategy == "active"
    units = (0, 2, 3, 1, 4, 3, 5, 6, 4, 5, 7, 3, 2, 4, 6, 7, 9, 6, 7, 8, 10, 8, 7,
             9, 8, 10, 11, 12, 10, 8, 8, 9, 11)
    rows = []
    for i, (day, nav) in enumerate(zip(DAYS, navs, strict=True)):
        shares = (19_800_000 if active else 19_600_000) + units[i] * 50_000
        price = 5 * round((nav + ((i * 7 + 3) % 15 - 7) * (2 if active else 1)) / 5)
        width = 5 * (1 + int(active) + int(i % 7 == 1))
        rows.append({
            "observed_at": stamp(day), "available_at": stamp(day, "17:45"),
            "nav_per_share": nav, "market_price": price, "bid": price - width, "ask": price + width,
            "shares_outstanding": shares, "daily_value": price * (410_000 + (i * 97531) % 680_000),
        })
    return rows


def rebalance(snap):
    """Match trade notionals to drifted-to-effective weight changes at the close."""
    event = json.loads((ROOT / "rebalance.json").read_text(encoding="utf-8"))
    index, market, execution = (event[k] for k in ("index", "market", "execution"))
    weights = {
        "prior_drifted": PRIOR,
        "forecast":  (2230, 1640, 1365, 1230, 1228, 1043, 649, 0, 615),
        "announced": (2180, 1650, 1365, 1230, 1228, 1043, 649, 0, 655),
        "corrected": END["index"][:-1], "effective": END["index"][:-1],
    }
    for version, values in weights.items():
        assert sum(values) == 10_000
        index[version]["weights"] = dict(zip(STOCKS, (v / 10_000 for v in values), strict=True))
        index[version]["source_ref"] = f"core-{version}-v1"

    nav = snap["nav_per_share"] * snap["shares_outstanding"]
    execution.update(nav=nav, orders=[], fills=[])
    market.update(basket=[], observations=[])
    # Prices, daily value in billions of KRW, quoted half-spreads and annual volatility.
    quotes = [
        (49_000, 50_000, 480, 530, 50, 50, .22, .23),
        (25_800, 25_000, 320, 290, 50, 50, .28, .31),
        (78_000, 79_000, 245, 260, 100, 100, .21, .21),
        (37_200, 36_400, 152, 138, 50, 50, .16, .18),
        (81_400, 85_800, 188, 227, 100, 100, .32, .35),
        (43_500, 44_100, 183, 196, 50, 50, .27, .28),
        (55_200, 54_000, 124, 115, 100, 100, .24, .22),
        (21_000, 20_000, 125, 148, 20, 50, .27, .33),
        (58_000, 62_500, 176,  79, 100, 200, .33, .44),
    ]
    # Estimated all-in cost in bp and actual signed price move versus close in KRW.
    prices = {"K101": (6, -50), "K102": (6, 0), "K108": (12, 0), "K109": (14, 100)}
    for i, (sid, quote) in enumerate(zip(STOCKS, quotes, strict=True)):
        amount = nav * (END["index"][i] - PRIOR[i]) // 10_000
        market["basket"].append({"security_id": sid, "weight": END["index"][i] / 10_000,
                                 "trade_value": amount})
        for col, day in enumerate(("2026-12-04", "2026-12-11")):
            price, value, half, vol = quote[col::2]
            market["observations"].append({
                "security_id": sid, "observed_at": stamp(day), "available_at": stamp(day, "15:35"),
                "source_ref": f"core-quotes-{day}", "price": price, "daily_value": value * 10**9,
                "bid": price - half, "ask": price + half, "volatility": vol,
                "auction_value": value * (150_000_000 if col else 100_000_000),
            })
        if not amount:
            continue
        reference = quote[1]
        quantity, remainder = divmod(abs(amount), reference)
        assert not remainder
        cost, delta = prices[sid]
        execution["orders"].append({
            "order_id": f"o{i}", "security_id": sid, "side": "buy" if amount > 0 else "sell",
            "quantity": quantity, "reference_price": reference, "estimated_cost_bps": cost,
        })
        execution["fills"].append({
            "fill_id": f"f{i}", "order_id": f"o{i}", "quantity": quantity, "price": reference + delta,
            "fees": round(abs(amount) * .00015), "executed_at": stamp("2026-12-11", f"15:0{i}"),
            "available_at": stamp("2026-12-11", "15:15"),
        })
    assert sum(r["trade_value"] for r in market["basket"]) == 0
    return {"index": index, "market": market, "execution": execution}


def build(strategy):
    active = strategy == "active"
    navs = [level + gap for level, gap in zip(INDEX, GAPS[strategy], strict=True)]
    marks = snapshots(strategy, navs)
    common = {"currency": "KRW", "benchmark_id": BENCHMARK}
    context = {
        **common, "fund_id": "KR-A100" if active else "KR-P100",
        "fund_name": "코리아 퀄리티 액티브" if active else "코리아 코어 100",
        "strategy": strategy, "data_kind": "synthetic", "phase": "monitor" if active else "post",
        "mandate": ("수익성·현금흐름이 우수한 국내 주식으로 비교지수 초과수익 추구"
                    if active else "국내 주식 총수익지수 추종 및 리밸런싱 비용 관리"),
        "hedge_policy": "없음", "owner": f"demo-{strategy}", "reviewer": "demo-reviewer",
        "as_of": stamp(DAYS[-1], "18:00"), "input_ref": f"synthetic-{strategy}-v1",
    }
    portfolio, attribution = [], []
    for i, (sid, name, sector, performance, rationale) in enumerate(ASSETS):
        identity = {"security_id": sid, "name": name, "sector": sector}
        row = {**identity, "issuer_id": f"issuer-{sid}", "is_cash": sid == "CASH",
               "fund_weight": END[strategy][i] / 10_000, "benchmark_weight": END["index"][i] / 10_000}
        if active:
            row.update(target_weight=END["target"][i] / 10_000, rationale=rationale)
        portfolio.append(row)
        attribution.append({**identity, "fund_weight": START[strategy][i] / 10_000,
                            "benchmark_weight": START["index"][i] / 10_000,
                            "total_return": performance / 10_000})
    tracking = {
        **common, "source_ref": f"{strategy}-returns-v1", "basis": BASIS,
        "frequency": "daily", "periods_per_year": 252,
        "nav_returns": series(navs, "17:45"), "index_returns": series(INDEX, "17:00"),
    }
    for key, levels in (("nav_returns", navs), ("index_returns", INDEX)):
        assert isclose(prod(1 + row["return"] for row in tracking[key]), levels[-1] / levels[0],
                       rel_tol=0, abs_tol=1e-11)
    data = {
        "case_id": f"DEMO-{strategy}-202612", "run_id": f"demo-{strategy}-v1",
        "context": context, "portfolio": {
            **common, "source_ref": f"{strategy}-positions-v1", "observed_at": stamp(DAYS[-1]),
            "available_at": context["as_of"], "rows": portfolio,
        },
        "etf": {"currency": "KRW", "source_ref": f"{strategy}-etf-v1",
                "max_age_hours": 4, "snapshots": marks},
        "tracking": tracking,
        "attribution": {
            **common, "source_ref": f"{strategy}-attribution-v1", "basis": BASIS,
            "start_at": stamp(DAYS[0]), "end_at": stamp(DAYS[-1]), "available_at": context["as_of"],
            "nav_return": (navs[-1] - navs[0]) / navs[0],
            "benchmark_return": (INDEX[-1] - INDEX[0]) / INDEX[0], "rows": attribution,
        },
    }
    if not active:
        context.update(announcement_at=stamp("2026-12-04", "16:00"), effective_at=stamp("2026-12-11"))
        data.update(rebalance(marks[DAYS.index("2026-12-11")]))
    return data


if __name__ == "__main__":
    assert all(sum(weights) == 10_000 for weights in (*START.values(), *END.values()))
    for mandate in ("passive", "active"):
        output = json.dumps(build(mandate), ensure_ascii=False, indent=2, allow_nan=False)
        (ROOT / f"{mandate}.json").write_text(output + "\n", encoding="utf-8", newline="\n")
