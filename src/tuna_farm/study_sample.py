"""Offline synthetic equity panel. No ACE holdings, estimates or fund limits."""
from datetime import datetime, timedelta, timezone

from .study_panel import VERSION


def sample():
    origin = datetime(2025, 4, 14, 15, 30, tzinfo=timezone(timedelta(hours=9)))
    days = [(origin + timedelta(days=i)).isoformat() for i in range(36) if i % 7 < 5]
    symbols = [f"S{i:02}" for i in range(12)]
    entries, filings, prices = [], [], []
    for i, sid in enumerate(symbols):
        entries.append({"security_id": sid, "issuer_id": "I" + sid, "role": "candidate",
                        "sector": ("산업재", "소재", "IT")[i % 3]})
        filings.append({"issuer_id": "I" + sid, "currency": "KRW", "source_ref": "demo-filing-" + sid,
                        "period_start": "2025-01-01", "period_end": "2025-03-31", "available_at": days[0],
                        "revenue": 1000000000, "operating_income": (i + 1) * 10000000, "net_income": i * 8000000})
    entries.append({"security_id": "omitted", "role": "comparison"})
    for t, at in enumerate(days):
        for j, sid in enumerate(symbols + ["parent", "peer", "rf"]):
            level = 100 + 0.01 * t if sid == "rf" else 100 + 0.02 * j * t + ((t + 2) * (j + 1) % 9) / 5
            quote = {"at": at, "observed_at": at, "available_at": at, "security_id": sid,
                     "source_ref": f"demo-level-{t}", "currency": "KRW", "level": level}
            if sid in symbols:
                quote.update(traded_value=(j + 1) * 1000000000, market_cap=5000000000)
            prices.append(quote)
    data = {"schema": VERSION, "approval_ref": "synthetic-example", "data_kind": "synthetic",
            "identity": {"universe_kind": "equity", "universe_id": "example", "universe_provider": "가상 거래소",
                         "benchmark_provider": "가상 지수사", "peer_issuer": "가상 타사운용"},
            "currency": "KRW", "basis": "total_return", "periods_per_year": 252, "hedge_policy": "해당 없음",
            "benchmark_id": "parent", "peer_id": "peer", "rf_id": "rf", "calendar": days,
            "universes": [{"effective_at": days[0], "available_at": days[0], "source_ref": "demo-universe",
                           "members": entries}], "quarters": filings, "prices": prices}
    return {"data": data, "spec": {"signal": "quality", "start_at": days[5], "as_of": days[-1],
                                  "adv_days": 5, "momentum_days": 4, "aum": 1000000000,
                                  "participation": 0.1, "cost_bps": 10}}
