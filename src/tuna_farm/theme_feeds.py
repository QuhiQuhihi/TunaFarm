"""Materialize auditable, private research observations. Never create a decision or run."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from . import (
    feed_quality,
    theme_cases,
    theme_dart,
    theme_feed_store,
    theme_financials,
    theme_kr_peers,
    theme_universe,
    theme_us_peers,
)
from .idea_inbox import _private_path
from .theme_universe import archive, read, save


def _now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def latest_quarter(records, currency, *, cutoff=None):
    """Direct quarterly facts from one filing. Date-only cutoffs exclude the day itself.

    This is a retrospective disclosure view. Do not infer availability for simulated trades.
    """
    rows = [
        r
        for r in records
        if r["period_kind"] == "quarter"
        and r["unit"] == currency
        and r["metric"] in ("revenue", "operating_income", "net_income")
        and (not cutoff or r["filed"] < cutoff)
    ]
    if not rows:
        return None
    period = max(r["end"] for r in rows)
    rows = [r for r in rows if r["end"] == period]
    filed = max(r["filed"] for r in rows)
    rows = [r for r in rows if r["filed"] == filed]
    if len({(r["start"], r["accession"]) for r in rows}) != 1:
        return None
    first = rows[0]
    result = {
        k: first[k]
        for k in ("start", "end", "filed", "accession", "source_url", "unit")
    }
    result["conflicts"] = []
    for metric in ("revenue", "operating_income", "net_income"):
        values = {r["value"] for r in rows if r["metric"] == metric}
        result[metric] = next(iter(values)) if len(values) == 1 else None
        if len(values) > 1:
            result["conflicts"].append(metric)
    return result


def _facts(folder, entry):
    path = _private_path(folder / entry["path"])
    if not path.is_relative_to(folder.resolve()):
        raise ValueError("공시 저장 경로")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError("공시 검증 실패")
    doc = json.loads(data)
    if doc["cik"] != entry["cik"] or doc["symbol"] != entry["symbol"]:
        raise ValueError("공시 기업 확인")
    return doc["records"]


def _statements(folder, facts):
    manifest = read(folder / "us_financials" / "manifest.json")
    result = {}
    for sym, item in manifest["issuers"].items():
        if not item.get("path"):
            continue
        rows = _facts(folder / "us_financials", item)
        facts.append(
            (sym, item["cik"], "SEC XBRL", rows, item["retrieved_at"], item["sha256"])
        )
        result[sym] = {
            "q": latest_quarter(rows, "USD"),
            "source": "SEC XBRL",
            "status": item["status"],
            "periods": item["quarterly_periods"],
            "name": item["name"],
            "id": item["cik"],
        }
    supplement = folder / "us_supplement" / "manifest.json"
    if supplement.exists():
        for sym, item in read(supplement)["issuers"].items():
            if (
                not item.get("path")
                or sym not in result
                or item["cik"] != result[sym]["id"]
            ):
                continue
            rows = _facts(supplement.parent, item)
            facts.append(
                (
                    sym,
                    item["cik"],
                    "SEC 6-K",
                    rows,
                    item["retrieved_at"],
                    item["sha256"],
                )
            )
            if result[sym]["q"]:
                continue
            result[sym].update(
                q=latest_quarter(rows, "USD"),
                source="SEC 6-K",
                periods=len({r["end"] for r in rows if r["period_kind"] == "quarter"}),
                status=item["status"],
            )
    for sym, item in read(folder / "kr_financials" / "current.json")["issuers"].items():
        rows = []
        for filing in item["reports"]:
            raw = _private_path(folder / "kr_financials" / filing["path"])
            if (
                not raw.is_relative_to((folder / "kr_financials").resolve())
                or hashlib.sha256(raw.read_bytes()).hexdigest() != filing["sha256"]
            ):
                raise ValueError("공시 원본 대조 실패")
            direct = [
                {
                    **r,
                    "filed": filing["filed"],
                    "accession": filing["accession"],
                    "source_url": filing["source_url"],
                }
                for r in filing["records"]
            ]
            rows.extend(direct)
            facts.append(
                (
                    sym,
                    item["corp"],
                    "DART",
                    direct,
                    filing["acquired_at"],
                    filing["sha256"],
                )
            )
        result[sym] = {
            "q": latest_quarter(rows, "KRW"),
            "source": "DART",
            "id": item["corp"],
            "name": item["name"],
            "periods": len({r["end"] for r in rows if r["period_kind"] == "quarter"}),
            "status": "partial" if item["issues"] else "ok",
        }
    return result


def _korea(item):
    prices = item["prices"]
    baskets = item["baskets"]
    return {
        "name": item["name"],
        "url": item["url"],
        "issues": item["issues"],
        "count": {
            k: sum(v.get(k) is not None for v in prices)
            for k in ("market_price", "nav", "aum_krw", "units")
        },
        "start": prices[0]["date"] if prices else None,
        "last": prices[-1] if prices else None,
        "dates": [
            {"date": b["date"], "basis": b["date_basis"], "rows": len(b["rows"])}
            for b in baskets
        ],
        "latest": baskets[-1] if baskets else None,
    }


def _filings(versions):
    """A mirror may later repeat a filing already transcribed from EDGAR."""
    chosen = {}
    for item in versions:
        key = (item["ticker"], item["accession"])
        previous = chosen.get(key)
        if previous:
            # Keep the official viewer extract when both represent the same filing.
            if previous["as_of"] != item["as_of"] or len(previous["rows"]) != len(
                item["rows"]
            ):
                raise ValueError("동일 공시의 보유 내역 불일치")
            for a, b in zip(
                sorted(r["market_value_usd"] for r in previous["rows"]),
                sorted(r["market_value_usd"] for r in item["rows"]),
                strict=True,
            ):
                if abs(a - b) > 0.01:
                    raise ValueError("공시 금액 불일치")
            if "XSL" in previous["source"]:
                continue
        chosen[key] = item
    return list(chosen.values())


def build(folder, batch, run):
    universe = read(folder / "universe" / "current.json")
    if universe["batch"] != batch["id"]:
        raise ValueError("검토본과 관측 대상 불일치")
    facts = []
    financials = _statements(folder, facts)
    history = {}
    for sym, _, _, rows, _, _ in facts:
        history.setdefault(sym, []).extend(rows)
    kr = read(folder / "kr_peers" / "current.json")
    holdings = _filings(theme_us_peers.snapshots(folder / "us_peers"))
    missing = run.get("missing_versions", [])
    out = {
        "batch": batch["id"],
        "updated_at": _now(),
        "sources": run["sources"],
        "cases": {},
    }
    for code, item in universe["cases"].items():
        roster = []
        for member in item["roster"]:
            sym = member["symbol"]
            before = latest_quarter(
                history.get(sym, []),
                "KRW" if member["country"] == "KR" else "USD",
                cutoff=item["source_date"],
            )
            roster.append(
                {**member, "statement": financials.get(sym), "before": before}
            )
        us = item["us"]
        (case,) = (c for c in batch["cases"] if c["code"] == code)
        versions = sorted(
            (r for r in holdings if r["ticker"] == us),
            key=lambda r: (r["as_of"], r["accepted_at"]),
        )
        out["cases"][code] = {
            **{
                k: item[k]
                for k in (
                    "source_date",
                    "source_url",
                    "source_version",
                    "notion",
                    "us",
                    "observations",
                )
            },
            "roster": roster,
            "us_name": case["us_name"],
            "us_price_count": len(item["us_prices"]),
            "us_last": item["us_prices"][-1] if item["us_prices"] else None,
            "us_dates": [
                {
                    **{
                        k: r[k]
                        for k in ("as_of", "filed_on", "accession", "form", "url")
                    },
                    "count": len(r["rows"]),
                }
                for r in versions
            ],
            "us_latest": versions[-1] if versions else None,
            "missing": [m for m in missing if m["ticker"] == us],
            "kr": {
                p: _korea(kr["funds"][p])
                for p in item["peer_codes"]
                if p != us and p in kr["funds"]
            },
        }
    version = archive(folder / "views", out)
    theme_feed_store.publish(folder, version, out, universe, facts, kr, holdings)
    save(folder / "published.json", {"version": version})


def update(workspace: Path, *, bootstrap=False):
    workspace = Path(workspace).resolve()
    folder = workspace / "feeds"
    batch = theme_cases._batch(SimpleNamespace(personal=False, team_home=workspace))
    if not batch:
        raise ValueError("검토본 없음")
    status = folder / "run.json"
    run = {"started": _now(), "sources": {}}
    save(status, run)
    sources = {
        "universe": theme_universe,
        "kr_financials": theme_dart,
        "us_financials": theme_financials,
        "us_peers": theme_us_peers,
        "kr_peers": theme_kr_peers,
    }
    if (folder / "us_supplement" / "manifest.json").exists():
        from . import theme_supplement

        sources["us_supplement"] = theme_supplement
    for name, component in sources.items():
        try:
            if name == "universe":
                result = component.refresh(folder / name, batch)
                state = (
                    "partial"
                    if any(
                        r["notion"] == "unverified" for r in result["cases"].values()
                    )
                    else "ok"
                )
            else:
                result = component.refresh(folder / name, bootstrap=bootstrap)
                state = result.get("status", "ok")
                if name == "us_peers":
                    run["missing_versions"] = result.get("missing_versions", [])
                    if result["errors"] or not result["counts"]:
                        state = "partial"
                if name == "kr_peers" and any(
                    not v["prices"] or any("이전 검증" in s for s in v["issues"])
                    for v in result["funds"].values()
                ):
                    state = "partial"
            run["sources"][name] = {"status": state, "checked_at": _now()}
        except Exception as exc:  # noqa: BLE001 -- isolate independent feed failures
            # Keep independent sources running and leave private paths, requests and secrets out of the log.
            run["sources"][name] = {
                "status": "failed",
                "error": type(exc).__name__,
                "checked_at": _now(),
            }
        save(status, run)
    try:
        build(folder, batch, run)
        run["published"] = True
    except Exception as exc:
        run.update(published=False, error=type(exc).__name__)
        feed_quality.record_failure(workspace)
        raise
    finally:
        run["finished"] = _now()
        archive(folder / "runs", run)
        save(status, run)
    # The collector is already finished. Keep the research snapshot separate
    # from the dashboard publication and never start a study in this job.
    if feed_quality.sync(workspace)["status"] == "blocked":
        raise ValueError("수집본 보관 보류 · research_inputs/quality.json을 확인하세요.")
    return run
