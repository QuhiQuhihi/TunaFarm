"""Validate a chronological, frozen ACE case before using the existing ETF engines."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta, timezone
from fractions import Fraction
from math import fsum, isclose

from .analysis import analyze, identity, instant, number, required

PHASES = ("forecast", "announcement", "implementation", "post")
_VERSIONS = ("prior_drifted", "forecast", "announced", "corrected", "effective")
_MATCH = ("fund_id", "isin", "strategy", "currency", "benchmark_id")
_KST = timezone(timedelta(hours=9))


def _index_files(run, phase, cutoff, previous):
    ctx, index = run["context"], run["index"]
    start, end = instant(ctx["announcement_at"]), instant(ctx["effective_at"])
    if start >= end or (phase == "announcement" and cutoff >= end):
        raise ValueError("Separate the forecast, announcement and index effective time")
    keys = set(index) - {"valuation_basis"}
    if keys - set(_VERSIONS) or not {"prior_drifted", "forecast"} <= keys:
        raise ValueError("Expected a fixed prior and forecast on the event benchmark")
    if phase != "forecast" and "announced" not in keys:
        raise ValueError("Announcement file required after forecast")
    if "effective" in keys and (phase in {"forecast", "announcement"} or cutoff < end
                                or instant(index["effective"]["available_at"]) < end):
        raise ValueError("Premature effective file")
    if previous and any(index.get(k) != v for k, v in previous.items()):
        raise ValueError("Prior, valuation basis and previously seen versions are frozen")
    sources = set()
    for key in keys:
        item = index[key]
        if set(item) != {"weights", "available_at", "source_ref"} or instant(item["available_at"]) > cutoff:
            raise ValueError("Invalid or later index evidence")
        if item["source_ref"] in sources:
            raise ValueError("Each index version requires a distinct source reference")
        sources.add(item["source_ref"])
        weights = item["weights"]
        if (not isinstance(weights, dict) or "CASH" not in weights
                or len({sid.casefold() for sid in weights}) != len(weights)
                or any(sid != sid.strip() for sid in weights)
                or sum(Fraction(str(number(w, 0, 1))) for w in weights.values()) != 1):
            raise ValueError("Reconcile each index vector including explicit cash before comparing")
    if "corrected" in keys and "announced" not in keys:
        raise ValueError("Correction without an announcement")


def _book(run, result):
    if "portfolio" not in result:
        result["warnings"].append("No opening account book. Index moves do not imply trades.")
        return
    book = result["portfolio"]
    rows = {row["security_id"]: row for row in book["rows"]}
    if (len({k.casefold() for k in rows}) != len(rows) or "CASH" not in rows
            or any(row["is_cash"] != (sid == "CASH") for sid, row in rows.items())):
        raise ValueError("Ambiguous opening book or cash ID")
    if "index" in result:
        prior = run["index"]["prior_drifted"]["weights"]
        if prior.keys() != rows.keys() or any(r["benchmark_weight"] != prior[s] for s, r in rows.items()):
            raise ValueError("Opening benchmark and prior file must match on the full union")
    if book["strategy"] == "passive":
        result["unexplained_drift"] = [sid for sid, row in rows.items()
                                       if row["active_weight"] and not row.get("rationale", "").strip()]
    elif book["summary"]["target_turnover"] is None:
        result["warnings"].append("No manager target. Proposed turnover is unknown.")


def _market_orders(run, result):
    market, orders = result.get("market"), result.get("execution")
    if not market:
        if orders:
            raise ValueError("Execution requires the fixed comparison trade list")
        return
    raw = run["market"]
    frozen = instant(raw["basket_available_at"])
    if frozen > instant(raw["baseline_at"]):
        result["warnings"].append("Retrospective sizing. Basket became available after the first quote cutoff.")
    if any(instant(r["available_at"]) > instant(raw["current_at"]) for r in raw["observations"]):
        raise ValueError("Later quotes must stay outside the frozen market file")
    trades = {r["security_id"]: Fraction(str(r["trade_value"])) for r in market["rows"]}
    gross = sum(abs(v) for v in trades.values())
    if not gross or "CASH" in trades or len({k.casefold() for k in trades}) != len(trades):
        raise ValueError("Use a nonempty identified equity trade list")
    known = result.get("portfolio") or result.get("index")
    if known and trades.keys() - {r["security_id"] for r in known["rows"]}:
        raise ValueError("Trade outside the explicit security union")
    for row in market["rows"]:
        if not isclose(row["weight"], float(abs(trades[row["security_id"]]) / gross), abs_tol=1e-12, rel_tol=0):
            raise ValueError("Use weights by gross absolute trade value for the fixed trade list")
    if not orders:
        return
    signed = defaultdict(Fraction)
    for order in run["execution"]["orders"]:
        amount = Fraction(str(order["quantity"])) * Fraction(str(order["reference_price"]))
        signed[order["security_id"]] += amount if order["side"] == "buy" else -amount
    if signed != trades or sum(Fraction(str(o["quantity"])) * Fraction(str(o["reference_price"]))
                               for o in run["execution"]["orders"]) != gross:
        raise ValueError("Signed reference notionals or gross value differ from the fixed basket")
    for fill in run["execution"]["fills"]:
        if instant(fill["executed_at"]) < frozen:
            raise ValueError("Fill predates the trade list")


def _clock(run, previous, phase):
    if phase == "monitor":
        if "index" in run:
            raise ValueError("Manager-only reviews have no index versions")
        return
    if phase in {"forecast", "announcement"} and {"market", "execution", "tracking", "attribution"} & run.keys():
        raise ValueError("Keep trading and return records outside early stages")
    if phase == "implementation":
        ex = run.get("execution", {})
        if ex.get("fills") or ex.get("fills_complete") or {"tracking", "attribution"} & run.keys():
            raise ValueError("Freeze orders before fills and period results")
    if phase == "post":
        if run.get("market") != previous.get("market"):
            raise ValueError("Market cutoffs, notionals and participation are frozen")
        def plan(stage):
            return {k: v for k, v in stage.get("execution", {}).items() if k not in {"fills", "fills_complete"}}
        if plan(run) != plan(previous):
            raise ValueError("Orders, estimate, NAV and reference terms changed after implementation")
        if any(instant(f["executed_at"]) <= instant(previous["context"]["as_of"])
               for f in run.get("execution", {}).get("fills", [])):
            raise ValueError("Freeze implementation before the first fill")


def _performance(result):
    if "tracking" not in result:
        if "attribution" in result:
            raise ValueError("Attribution needs an aligned return record")
        return
    track, ctx = result["tracking"], result["context"]
    if track["basis"] != "price" or track["frequency"] != "daily":
        raise ValueError("ACE comparisons require the exact daily KRW price index")
    number(track["periods_per_year"], 2, 366)
    if ctx["phase"] == "post" and not instant(track["start_at"]) <= instant(ctx["effective_at"]) < instant(track["end_at"]):
        raise ValueError("Performance window must span the effective time")
    marks = [instant(p["at"]).astimezone(_KST) for p in track["series"]]
    if len({p.time() for p in marks}) != 1 or len({p.date() for p in marks}) != len(marks):
        raise ValueError("Expected one consistent daily valuation clock")


def _flags(result):
    needed = []
    ctx = result["context"]
    if "portfolio" not in result:
        needed.append("운용지원 · 현금 포함 기초 잔고")
    elif ctx["strategy"] == "active" and result["portfolio"]["summary"]["target_turnover"] is None:
        needed.append("액티브 PM · 명시적 목표 비중")
    elif result.get("unexplained_drift"):
        needed.append("패시브 PM · 미설명 차이 근거")
    if ctx["phase"] in {"implementation", "post"}:
        if result["index"]["target"] != "effective" and instant(ctx["as_of"]) >= instant(ctx["effective_at"]):
            needed.append("지수 담당 · 최종 효력 파일")
        market = result.get("market", {}).get("summary", {})
        if market.get("trade_coverage") != 1 or market.get("days_trade_coverage") != 1:
            needed.append("트레이딩 · 동일 주문 기준 양 시점 호가와 거래대금")
        if "execution" not in result:
            needed.append("운용지원 · 확정된 거래 목록과 사전 비용")
    if ctx["phase"] == "post":
        if result.get("execution", {}).get("status") != "complete":
            needed.append("트레이딩 · 체결 원장 및 미체결 잔량")
        if "tracking" not in result:
            needed.append("성과 담당 · 동일 시점의 NAV와 지수 수익률")
    result["pending_checks"] = needed


def _replay(bundle, fund):
    required(bundle, "question horizon")
    if (bundle["schema"] != "ace-rebalance-v1" or bundle["data_kind"] not in {"synthetic", "historical"}
            or any(bundle[k] != fund[k] for k in _MATCH) or bundle["currency"] != "KRW"):
        raise ValueError("Case identity, mandate or reporting currency differs from ACE")
    case = identity(bundle["case_id"])
    runs = bundle["runs"]
    if not isinstance(runs, list) or not runs or len(runs) > len(PHASES):
        raise ValueError("Expected a chronological case")
    contexts = [r["context"] for r in runs]
    phases = tuple(c["phase"] for c in contexts)
    if phases not in (("monitor",), PHASES[:len(runs)]):
        raise ValueError("Expected monitor alone or consecutive event stages starting with forecast")
    if len({r["run_id"].casefold() for r in runs}) != len(runs):
        raise ValueError("Distinct stage run IDs required")
    output = []
    for i, (run, ctx) in enumerate(zip(runs, contexts, strict=True)):
        if set(run) - {"case_id", "run_id", "context", "index", "portfolio", "execution", "market", "tracking", "attribution"}:
            raise ValueError("Unknown section in rebalance input")
        if (run["case_id"] != case or any(ctx[k] != bundle[k] for k in
                                       ("data_kind", "strategy", "fund_id", "benchmark_id", "currency"))
                or any(ctx.get(k) != contexts[0].get(k) for k in
                       ("announcement_at", "effective_at", "mandate", "hedge_policy"))
                or ctx.get("fund_name", fund["fund_name"]) != fund["fund_name"]
                or ctx["owner"].strip().casefold() == ctx["reviewer"].strip().casefold()):
            raise ValueError("Case, mandate, calendar or independent reviewer mismatch")
        cutoff = instant(ctx["as_of"])
        if ((i and instant(contexts[i-1]["as_of"]) >= cutoff)
                or (bundle["data_kind"] == "historical" and cutoff > datetime.now(UTC))):
            raise ValueError("Invalid stage cutoff")
        previous = runs[i-1] if i else {}
        phase = ctx["phase"]
        _clock(run, previous, phase)
        if phase != "monitor":
            _index_files(run, phase, cutoff, previous.get("index"))
        if previous.get("portfolio") and run.get("portfolio") != previous["portfolio"]:
            raise ValueError("Keep the same opening book and manager scenario throughout the replay")
        result = analyze(run)
        if result["checks_failed"]:
            raise ValueError("Invalid stage sections: " + ", ".join(result["checks_failed"]))
        if "index" in result:
            idx = result["index"]
            idx["forecast_distance"] = (fsum(abs(r["weights"][idx["target"]] - r["weights"]["forecast"])
                                              for r in idx["rows"]) / 2 if idx["target"] != "forecast" else None)
        _book(run, result)
        _market_orders(run, result)
        _performance(result)
        _flags(result)
        output.append(result)
    return output


def modeled_weights(result):
    """Signed order and fill effects at fixed reference marks, excluding flows, price moves and costs."""
    book, execution = result.get("portfolio"), result.get("execution")
    if not book or not execution or not execution["orders"]:
        return None
    active = book["strategy"] == "active"
    index = result.get("index", {})
    effective = {r["security_id"]: r["weights"].get("effective") for r in index.get("rows", [])}
    opening = {r["security_id"]: Fraction(str(r["fund_weight"])) for r in book["rows"]}
    nav = Fraction(str(execution["nav"]))

    def project(key):
        weights = opening.copy()
        for order in execution["orders"]:
            value = Fraction(str(order[key])) / nav
            signed = value if order["side"] == "buy" else -value
            weights[order["security_id"]] += signed
            weights["CASH"] -= signed
        if any(w < 0 or w > 1 for w in weights.values()):
            return {}
        return {k: float(w) for k, w in weights.items()}

    plan = project("reference_notional")
    filled = project("filled_reference_notional") if execution["fills_complete"] else {}
    rows = []
    for row in book["rows"]:
        sid = row["security_id"]
        target = row.get("target_weight") if active else effective.get(sid)
        gap = None if target is None or not filled else float(Fraction(str(filled[sid])) - Fraction(str(target)))
        rows.append({"security_id": sid, "opening": row["fund_weight"], "planned": plan.get(sid),
                     "filled": filled.get(sid), "comparator": target, "filled_minus_comparator": gap})
    return {"basis": "fixed_reference_no_flows_before_costs", "plan_in_range": bool(plan),
            "fills_in_range": bool(filled) if execution["fills_complete"] else None,
            "comparator": "manager" if active else "effective", "rows": rows}


def replay(bundle, fund):
    """Compute each stage only from its own evidence. Reject changed history as a whole."""
    try:
        return _replay(bundle, fund)
    except (KeyError, TypeError, AttributeError, ArithmeticError) as exc:
        raise ValueError("Malformed rebalance input or missing stage evidence") from exc
