"""Build a dated research result. No network, input mutation or live order actions."""
import hashlib
import json
import math
import re
from datetime import datetime
from itertools import pairwise
from statistics import stdev

from . import __version__
from .attribution import attribute
from .etf import analyze_etf
from .execution import evaluate_execution
from .market import compare_market
from .portfolio import analyze_portfolio


def identity(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", value):
        raise ValueError("expected an identifier of 1–96 letters, digits, underscores or hyphens")
    return value


def required(data, fields):
    for key in fields.split():
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise ValueError(f"missing or blank {key}")


def instant(text):
    if not isinstance(text, str) or "T" not in text:
        raise ValueError("ISO 8601 timestamp with time zone required")
    stamp = datetime.fromisoformat(text)
    if stamp.utcoffset() is None:
        raise ValueError("timestamp lacks time zone")
    return stamp


def number(value, lower, upper=math.inf):
    if type(value) not in (int, float) or not math.isfinite(value) or not lower <= value <= upper:
        raise ValueError(f"expected finite number between {lower} and {upper}")
    return value


def _tracking(data, as_of):
    """Equal-length observation periods must already use the mandated valuation calendar."""
    required(data, "frequency basis source_ref")
    periods = number(data["periods_per_year"], 1)

    def series(rows):
        observations = {}
        for row in rows:
            start, end = instant(row["start_at"]), instant(row["end_at"])
            known = instant(row["available_at"])
            if not start < end <= known <= as_of:
                raise ValueError("invalid or unavailable tracking interval")
            if (start, end) in observations:
                raise ValueError("duplicate tracking interval")
            observations[start, end] = number(row["return"], -1)
        return observations

    nav, benchmark = series(data["nav_returns"]), series(data["index_returns"])
    if not nav or nav.keys() != benchmark.keys():
        raise ValueError("NAV and benchmark intervals missing or misaligned")
    dates = sorted(nav)
    if any(a[1] != b[0] for a, b in pairwise(dates)):
        raise ValueError("tracking intervals have gaps or overlaps")
    diffs = [nav[d] - benchmark[d] for d in dates]
    fund = index = 1
    series_points = [{"at": dates[0][0].isoformat(), "fund": 0, "benchmark": 0}]
    for d in dates:
        fund *= 1 + nav[d]
        index *= 1 + benchmark[d]
        series_points.append({"at": d[1].isoformat(), "fund": fund - 1, "benchmark": index - 1})
    fund -= 1
    index -= 1
    return {
        "basis": data["basis"], "source_ref": data["source_ref"],
        "frequency": data["frequency"], "periods_per_year": periods, "count": len(dates),
        "start_at": dates[0][0].isoformat(), "end_at": dates[-1][1].isoformat(),
        "nav_return": fund, "index_return": index, "series": series_points,
        "difference_bps": (fund - index) * 10000,
        "annual_error_bps": stdev(diffs) * math.sqrt(periods) * 10000 if len(diffs) > 1 else None,
    }


def _index(data, as_of, announcement, effective):
    """Compare like-for-like snapshots on an explicit union, including confirmed zeros."""
    required(data, "valuation_basis")
    files = {}
    for name in ("prior_drifted", "forecast", "announced", "corrected", "effective"):
        if name not in data:
            continue
        item = data[name]
        required(item, "source_ref")
        available = instant(item["available_at"])
        if available > as_of or (name == "effective" and effective > as_of):
            continue
        if name == "forecast" and available >= announcement:
            raise ValueError("forecast must be frozen before announcement")
        if name in ("announced", "corrected") and available < announcement:
            raise ValueError(f"{name} file predates announcement")
        weights = item["weights"]
        if not isinstance(weights, dict) or not weights or any(not k.strip() for k in weights):
            raise ValueError(f"{name} requires a security-to-weight mapping")
        if not math.isclose(math.fsum(number(v, 0, 1) for v in weights.values()), 1,
                            abs_tol=1e-9, rel_tol=0):
            raise ValueError(f"{name} weights do not sum to one")
        if files and weights.keys() != next(iter(files.values()))["weights"].keys():
            raise ValueError(f"{name} missing identifiers. Require verified zero for nonmembers")
        files[name] = item
    if "prior_drifted" not in files or len(files) < 2:
        raise ValueError("need prior_drifted and at least one available target")
    if "corrected" in files:
        corrected = instant(files["corrected"]["available_at"])
        if "announced" in files and corrected < instant(files["announced"]["available_at"]):
            raise ValueError("correction precedes announced file")
        if "effective" in files and corrected > instant(files["effective"]["available_at"]):
            raise ValueError("later correction requires reconciliation with effective version")
    prior = files["prior_drifted"]["weights"]
    target_name = next(reversed(files))
    target = files[target_name]["weights"]
    rows = []
    for security in sorted(prior):
        old, new = prior[security], target[security]
        action = ("addition" if old == 0 < new else "deletion" if new == 0 < old
                  else "reweight" if old != new else "unchanged")
        rows.append({"security_id": security, "action": action, "change": new - old,
                     "weights": {k: v["weights"][security] for k, v in files.items()}})
    return {
        "valuation_basis": data["valuation_basis"], "target": target_name,
        "sources": {k: {"ref": v["source_ref"], "available_at": v["available_at"]}
                    for k, v in files.items()},
        "rows": rows, "one_way_turnover": math.fsum(abs(r["change"]) for r in rows) / 2,
    }


def _context(data):
    ctx = dict(data["context"])
    ctx.setdefault("phase", "monitor")
    # v0.1 event files only described index mandates.
    if ctx["phase"] != "monitor" and not {"portfolio", "etf", "attribution"}.intersection(data):
        ctx.setdefault("strategy", "passive")
    if ctx.get("strategy") not in ("passive", "active"):
        raise ValueError("specify strategy as passive or active")
    if "fund_name" in ctx:
        required(ctx, "fund_name")
    text_fields = "fund_id benchmark_id currency mandate hedge_policy owner reviewer input_ref"
    required(ctx, text_fields)
    allowed = set(text_fields.split()) | {"as_of", "data_kind", "phase", "effective_at",
                                         "announcement_at", "evidence", "strategy", "fund_name"}
    if ctx.keys() - allowed:
        raise ValueError("unexpected context fields")
    if not re.fullmatch("[A-Z]{3}", ctx["currency"]):
        raise ValueError("expected three-letter reporting currency")
    if ctx.get("data_kind") not in ("synthetic", "historical", "live"):
        raise ValueError("specify synthetic, historical or live data")
    cutoff = instant(ctx["as_of"])
    for source in ctx.get("evidence", []):
        if not isinstance(source, dict) or set(source) != {"source_ref", "observed_at", "available_at"}:
            raise ValueError("expected a dated source reference without raw evidence")
        required(source, "source_ref")
        if not instant(source["observed_at"]) <= instant(source["available_at"]) <= cutoff:
            raise ValueError("invalid or unavailable evidence")
    if ctx["phase"] == "monitor":
        if "announcement_at" in ctx or "effective_at" in ctx:
            raise ValueError("set an event phase when supplying an index calendar")
        return ctx
    if ctx["phase"] not in ("forecast", "announcement", "implementation", "post"):
        raise ValueError("specify monitor, forecast, announcement, implementation or post phase")
    effective = instant(ctx["effective_at"])
    announcement = instant(ctx["announcement_at"])
    if announcement > effective:
        raise ValueError("announcement follows effective time")
    if (ctx["phase"] == "forecast") != (cutoff < announcement):
        raise ValueError("phase conflicts with announcement time")
    if ctx["phase"] == "post" and cutoff < effective:
        raise ValueError("post review precedes effective time")
    if ctx["phase"] == "forecast" and ("execution" in data or "tracking" in data):
        raise ValueError("keep retrospective sections outside forecasts")
    if ctx["phase"] == "forecast" and any(k in data.get("index", {}) for k in
                                         ("announced", "corrected", "effective")):
        raise ValueError("freeze forecasts before loading official files")
    return ctx


def _compare_attribution(output, tracking):
    if (instant(output["start_at"]) != instant(tracking["start_at"])
            or instant(output["end_at"]) != instant(tracking["end_at"])
            or output["basis"] != tracking["basis"]):
        raise ValueError("attribution and tracking need the same period and return convention")
    for key, other in (("nav_return", "nav_return"), ("benchmark_return", "index_return")):
        if not math.isclose(output["summary"][key], tracking[other], rel_tol=0, abs_tol=1e-10):
            raise ValueError(f"attribution disagrees with compounded {key}")


def analyze(data):
    if not isinstance(data, dict) or not isinstance(data.get("context"), dict):
        raise ValueError("expected a case with context")
    ctx = _context(data)
    cutoff = instant(ctx["as_of"])
    digest = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
                                       allow_nan=False).encode()).hexdigest()
    result = {"case_id": identity(data["case_id"]), "run_id": identity(data["run_id"]),
              "context": ctx, "version": __version__, "input_sha256": digest,
              "checks_failed": {}, "warnings": [], "review_status": "pending"}
    modules = {
        "portfolio": lambda d, t: analyze_portfolio(d, t, ctx["strategy"]),
        "etf": analyze_etf, "tracking": _tracking, "attribution": attribute,
        "index": lambda d, t: _index(d, t, instant(ctx["announcement_at"]), instant(ctx["effective_at"])),
        "market": compare_market, "execution": evaluate_execution,
    }
    if not modules.keys() & data.keys():
        raise ValueError("no analysis supplied")
    for name, calculate in modules.items():
        if name not in data:
            continue
        section = data[name]
        try:
            if not isinstance(section, dict):
                raise ValueError("expected object")
            if name == "index" and ctx["phase"] == "monitor":
                raise ValueError("index version comparison needs announcement and effective dates")
            if name != "index" and section["currency"] != ctx["currency"]:
                raise ValueError("reporting currency mismatch")
            if name in ("portfolio", "tracking", "attribution") and section["benchmark_id"] != ctx["benchmark_id"]:
                raise ValueError("different benchmark variant")
            if name == "market" and instant(section["basket_available_at"]) > instant(section["current_at"]):
                raise ValueError("basket not available at market comparison cutoff")
            output = calculate(section, cutoff)
            if name == "attribution" and "tracking" in result:
                _compare_attribution(output, result["tracking"])
            if name == "market":
                output["basket_available_at"] = section["basket_available_at"]
            json.dumps(output, allow_nan=False)
            result[name] = output
            result["warnings"].extend(output.get("warnings", []))
        except (KeyError, ValueError, TypeError, AttributeError, ArithmeticError) as exc:
            result["checks_failed"][name] = str(exc)
    if "market" in result:
        result["warnings"].extend(result["market"]["exceptions"])
    if ("index" in result and cutoff >= instant(ctx["effective_at"])
            and result["index"]["target"] != "effective"):
        result["warnings"].append("Effective version unavailable. Only a provisional comparison is shown.")
    if "execution" in result and result["execution"]["status"] != "complete":
        result["warnings"].append("Execution incomplete. Withhold full-order conclusions.")
    if "tracking" in result and result["tracking"]["count"] < 2:
        label = "realized active risk" if ctx["strategy"] == "active" else "tracking error"
        result["warnings"].append(f"Too few observations for annualized {label}.")
    return result
