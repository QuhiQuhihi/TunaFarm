"""Deterministic synthetic data. No provider connection, actual fund or approved limit."""
from datetime import datetime, timedelta, timezone
from math import cos, fsum, sin
from random import Random

ORIGIN = datetime(2026, 3, 2, 16, tzinfo=timezone(timedelta(hours=9)))
TRAIN = 120
OOS = 24
DEMO_REF = "synthetic-lab-1"


def close(i):
    return (ORIGIN + timedelta(days=i)).isoformat()


def period(i):
    rng = Random(7200 + i)
    market = rng.gauss(.0001, .007)
    stocks = []
    for j in range(12):
        quality = sin(.091*i + j*2.2)
        momentum = cos(.24*i - j*1.5)
        value = sin(.04*i + j*4.8)
        stocks.append({
            "security_id": f"S{j:02}", "issuer_id": f"I{j:02}",
            "sector": ("소재", "산업재", "IT", "금융")[j % 4],
            "adv": round(1e9 * (1.7 + j*.7 + .6*sin(.13*i+j))),
            "quality": quality, "momentum": momentum, "value": value,
            "available_at": close(i),
            "return": market + rng.gauss(0, .023) + .002*quality + .001*momentum,
        })
    return {"start_at": close(i), "at": close(i+1), "available_at": close(i+1),
            "source_ref": f"{DEMO_REF}-{i}", "rf": .000075, "stocks": stocks,
            "benchmark": fsum((j+1)*s["return"] for j, s in enumerate(stocks))/78,
            "peer": fsum(s["return"] for s in stocks[:8])/8 - .00015}


def study(exp, theme, signal, aum=1_000_000_000, *, idea_id=None, hypothesis=None):
    return {"action": "study", "experiment_id": exp,
            "idea": {"idea_id": idea_id or exp, "theme": theme,
                     "hypothesis": hypothesis or f"{signal} 상위군의 비용 차감 성과가 모지수를 웃돈다.",
                     "counterargument": "회전율과 업종 편중으로 차이가 사라질 수 있다.",
                     "next_check": "미사용 구간 및 거래대금 감소 시나리오 확인",
                     "as_of": close(TRAIN), "signal": signal, "aum": aum, "periods_per_year": 365,
                     "currency": "KRW", "benchmark_id": "DEMO-PARENT-TR",
                     "peer_id": "DEMO-PEER-NET", "hedge_policy": "해당 없음",
                     "basis": "합성 일별 총수익률 · 현지 16시 · 배당 재투자",
                     "data_kind": "synthetic", "input_ref": DEMO_REF,
                     "limits": {"max_sector_weight": .85, "max_stress_days": 4.0},
                     "limits_ref": "synthetic-scenario-only", "cost_bps": 10, "participation": .1},
            "periods": [period(i) for i in range(TRAIN)]}


def sample_step(exp, action, begin, n):
    return {"action": action, "experiment_id": exp, "as_of": close(begin+n),
            "periods": [period(i) for i in range(begin, begin+n)]}


def market(as_of):
    return {"cohort": "demo-kr-1", "source": DEMO_REF, "observed_at": as_of,
            "available_at": as_of, "target_aum": 5e9, "peer_flow_rate": .03,
            "momentum": .04, "volatility": .2, "competitors": 5, "cost_bps": 12,
            "delays": [{"months": 3, "peer_flow_rate": .01, "momentum": .02,
                        "volatility": .25, "competitors": 6, "cost_bps": 15}]}
