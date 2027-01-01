"""Build reproducible monitor runs from issuer disclosures and separately supplied account records."""

import hashlib
import json
import math
import sqlite3
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import __version__, finos_shortcut
from .ace_disclosure import read_ace
from .analysis import identity, instant
from .history import DEFAULT_HOME as HISTORY_HOME
from .history import _accepted_report, _run_id, _save, _state
from .history_source import exchange_date, snapshot
from .workspace import load

DEFAULT_HOME = Path("runs/funds")
PILOT_HOME = Path("runs/ace-ai")
PILOT = ("469150", "446770", "0279G0", "0252V0",
         "483340", "483320", "483330", "0127P0", "494330", "0221Z0")
ARCHIVED_PILOT = ("0155M0", "0087F0", "435040")
SCHEMA = "fund-monitor-v1"
_KST = timezone(timedelta(hours=9))


def _digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def _chart(folder, fund):
    """Retain rounded issuer displays as source observations, never tracking inputs."""
    info = load((folder / "supplement.json").read_text(encoding="utf-8-sig"))["graph.json"]
    content = (folder / "graph.json").read_bytes()
    query = urlsplit(info["url"])
    fields = parse_qs(query.query, strict_parsing=True)
    url_path = f"/api/funds/{fund['issuer_fund_id']}/performance/graph"
    if (query.scheme != "https" or query.netloc != "papi.aceetf.co.kr" or query.path != url_path
            or query.fragment or set(fields) != {"baseIndexCodes", "fromDate", "toDate"}
            or fields["baseIndexCodes"] != ["B"] or hashlib.sha256(content).hexdigest() != info["sha256"]
            or instant(info["retrieved_at"]) > instant(fund["as_of"])
            or instant(info["retrieved_at"]).astimezone(_KST).date().isoformat()
            < fund["snapshot_date"]):
        raise ValueError("ACE issuer chart provenance mismatch")
    chart = load(content.decode("utf-8-sig"))
    labels = chart["dateLabel"]
    series = {line["indexLabel"]: line["rateTick"] for line in chart["graphPrices"]}
    if (not labels or labels != sorted(set(labels)) or len(series) != 2 or len(chart["graphPrices"]) != 2
            or fields["toDate"] != [fund["snapshot_date"].replace("-", "")]
            or labels[-1] != fund["snapshot_date"] or labels[0] < fund["listing_date"]
            or fields["fromDate"] != [labels[0].replace("-", "")]
            or any(len(ticks) != len(labels) for ticks in series.values())):
        raise ValueError("ACE chart ranges or labels differ")
    by_day = {}
    for stamp, nav, index in zip(labels, series["기준가격(NAV)"], series["기초지수"], strict=True):
        if any(v is not None and (type(v) not in (float, int) or not math.isfinite(v) or v < -100)
               for v in (nav, index)):
            raise ValueError("invalid ACE reported chart value")
        by_day[exchange_date(stamp)] = nav, index
    for row in fund["nav"]:
        pair = by_day.get(row["date"], (None, None))
        row.update(issuer_nav_pct=pair[0], issuer_index_pct=pair[1])
    fund["chart_start"] = labels[0]
    fund["sources"].append({"role": "issuer_chart", **{k: info[k] for k in ("url", "sha256", "retrieved_at")}})


def _statement(folder, fund):
    """A dated balance sheet is separate from the current cash ledger."""
    path = folder / "filing.json"
    if not path.exists():
        return None
    data = load(path.read_text(encoding="utf-8-sig"))
    doc = (folder / "prospectus.pdf").read_bytes()
    if (data["isin"] != fund["isin"] or data["currency"] != fund["currency"]
            or data["fund_id"] != fund["fund_id"] or data["issuer_fund_id"] != fund["issuer_fund_id"]
            or hashlib.sha256(doc).hexdigest() != data["sha256"]
            or instant(data["retrieved_at"]) > instant(fund["as_of"])
            or not exchange_date(data["document_date"]) <=
            instant(data["retrieved_at"]).astimezone(_KST).date().isoformat()
            or data["document_date"] > fund["snapshot_date"] or data["hedge_policy"] != "unhedged_intent"
            or type(data["hedge_page"]) is not int or data["hedge_page"] < 1):
        raise ValueError("invalid filing identity, timing or digest")
    fund["sources"].append({"role": "prospectus", "url": f"https://www.aceetf.co.kr/fund/{fund['issuer_fund_id']}",
                            "retrieved_at": data["retrieved_at"], "sha256": data["sha256"]})
    fund.update(hedge_policy=data["hedge_policy"], hedge_page=data["hedge_page"], document_date=data["document_date"])
    if "date" not in data:
        return None
    if exchange_date(data["date"]) > data["document_date"]:
        raise ValueError("accounts dated later than prospectus")
    assets = ("securities", "derivatives", "cash_and_deposits", "other_assets")
    amounts = (*assets, "total_assets", "liabilities", "net_assets")
    if (any(type(data[k]) is not int or data[k] < 0 for k in amounts)
            or sum(data[k] for k in assets) != data["total_assets"] or data["net_assets"] <= 0
            or data["total_assets"] - data["liabilities"] != data["net_assets"]
            or type(data["page"]) is not int or data["page"] < 1):
        raise ValueError("filing balance sheet does not reconcile in KRW")
    return {k: data[k] for k in (*amounts, "date", "document_date", "page")}


def _market_check(db, release, fund):
    listing = db.execute("""
        SELECT listing_id, isin, management_flag FROM etf_master
        WHERE country='KR' AND symbol=? AND isin=? AND currency='KRW'
    """, (fund["fund_id"], fund["isin"])).fetchall()
    if len(listing) != 1 or listing[0]["management_flag"] != fund["strategy"]:
        raise ValueError("history fund ID, ISIN or mandate mismatch")
    lid = listing[0]["listing_id"]
    start, day = fund["listing_date"], fund["snapshot_date"]
    bars = dict(db.execute("""
        SELECT c.trade_date, CASE WHEN (p.flags & 67)=0 THEN p.close END
        FROM trading_calendar c LEFT JOIN prices p ON p.listing_id=? AND p.trade_date=c.trade_date
        WHERE c.country='KR' AND c.trade_date BETWEEN ? AND ? ORDER BY c.trade_date
    """, (lid, start, day)))
    nav = {r["date"]: r for r in fund["nav"]}
    comparable = {d for d in nav if bars.get(d) is not None and nav[d]["market_price"] is not None}
    mismatches = sorted(d for d in comparable if nav[d]["market_price"] != bars[d])
    for d, row in nav.items():
        row["verified_close"] = bars[d] if d in comparable and d not in mismatches else None
        row["premium_bps"] = (row["verified_close"] / row["nav"] - 1) * 10000 if row["verified_close"] else None
    return {"audit_id": release["audit_id"], "market_snapshot_id": release["release"]["snapshot_id"],
            "listing_id": lid, "sessions": len(bars), "through": release["release"]["through"]["KR"],
            "matched": len(comparable)-len(mismatches), "mismatches": mismatches,
            "unconfirmed_closes": sorted(nav.keys() - comparable), "missing_nav": sorted(bars.keys() - nav.keys()),
            "off_calendar": sorted(nav.keys() - bars.keys())}


def _one_fund(folder, stamp, db, release, filings, records):
    from .fund_records import review_records

    fund = read_ace(folder, stamp)
    ticker = fund["fund_id"]
    if folder.name != ticker:
        raise ValueError("issuer directory and ticker disagree")
    _chart(folder, fund)
    fund["statement"] = _statement(filings / ticker, fund) if filings else None
    fund["market_check"] = _market_check(db, release, fund)
    approval = None
    if records and (path := records / (ticker + ".json")).exists():
        content = path.read_bytes()
        approval = load(content.decode("utf-8-sig"))
        if not isinstance(approval, dict) or not approval:
            raise ValueError("expected a populated fund records object")
        fund["records_sha256"] = hashlib.sha256(content).hexdigest()
    fund["review"] = review_records(fund, approval)
    check, review = fund["market_check"], fund["review"]
    if review["tracking"] and (check["missing_nav"] or check["off_calendar"]):
        # Only a gap inside the actual comparison window can block it.
        start, end = (instant(review["tracking"][k]).astimezone(_KST).date().isoformat()
                      for k in ("start_at", "end_at"))
        if any(start <= d <= end for d in check["missing_nav"] + check["off_calendar"]):
            review["tracking"] = review["attribution"] = None
            review["issues"].append("Incomplete KRX sessions in the comparison period")
    fund["case_id"] = "ACE-" + ticker
    fund["status"] = "review" if review["positions"] and review["tracking"] else "unresolved"
    return fund


def _publish(home, state, attempt):
    temp = home / (attempt + ".tmp")
    _save(temp, state)
    temp.replace(home / "state.json")


def read_run(home, run_id=None):
    home = Path(home)
    state = _state(home)
    chosen = run_id or state.get("current")
    if not chosen:
        raise ValueError("No current fund monitor. Import a dated ACE capture first.")
    data = load((home / "runs" / (identity(chosen) + ".json")).read_text(encoding="utf-8"))
    digest = data.pop("sha256")
    if data["run_id"] != chosen or data["schema"] != SCHEMA or _digest(data) != digest:
        raise ValueError("fund report integrity check failed")
    data.update(sha256=digest, pinned=chosen != state["current"], stale=state["current"] != state["last_attempt"])
    return data


def _validate_refresh(previous, funds):
    for ticker, old in previous["funds"].items():
        if ticker not in funds or funds[ticker]["snapshot_date"] < old["snapshot_date"]:
            raise ValueError("fund refresh lost a mandate or moved backwards")
        new = funds[ticker]
        if {row["date"] for row in old["nav"]} - {row["date"] for row in new["nav"]}:
            raise ValueError("refresh would discard NAV history")
        if old.get("statement") and not new.get("statement"):
            raise ValueError("refresh would discard historical statements, specify --filings")
        if old.get("records_sha256") and not new.get("records_sha256"):
            raise ValueError("cannot replace account evidence with public data")
        if any(old["review"].get(key) and not new["review"].get(key) for key in ("holdings", "benchmark")):
            raise ValueError("refresh would discard portfolio evidence")
        if old["review"].get("cash") is not None and new["review"].get("cash") is None:
            raise ValueError("refresh would discard cash evidence")
        prior_manager, manager = old["review"]["manager"], new["review"]["manager"]
        if prior_manager and not manager:
            raise ValueError("refresh would discard manager evidence")
        if any("target_weight" in row for row in prior_manager) and not any("target_weight" in row for row in manager):
            raise ValueError("refresh would discard manager targets")
        for section in ("positions", "tracking", "attribution"):
            if old["review"].get(section) and not new["review"].get(section):
                raise ValueError(f"refresh would discard the previous {section} review")


def build(*, home=PILOT_HOME / "funds", history=HISTORY_HOME, source=None, filings=None, records=None, cutoff=None,
          tickers=PILOT):
    """Publish the cohort together. Failed attempts cannot replace a good run."""
    home, history = Path(home).resolve(), Path(history).resolve()
    if home == history:
        raise ValueError("Use separate folders for market history and fund runs.")
    if records and home in {DEFAULT_HOME.resolve(), (PILOT_HOME / "funds").resolve()}:
        raise ValueError("Use a separate private --out folder for team inputs.")
    initial = _state(home)
    previous = initial.get("current")
    run_id = _run_id()
    attempt = {"current": previous, "last_attempt": run_id}
    home.mkdir(parents=True, exist_ok=True)
    try:
        if not tickers or len(set(tickers)) != len(tickers) or set(tickers) - set(PILOT + ARCHIVED_PILOT):
            raise ValueError("unknown or duplicate ACE ticker")
        if records:
            records = Path(records).resolve(strict=True)
            supplied = {p.stem for p in records.glob("*.json")}
            if not supplied or supplied - set(tickers):
                raise ValueError("records folder must contain one or more selected ticker JSON files only")
        if source is None:
            from .ace_disclosure import capture_ace
            source = home / "captures" / run_id
            for ticker in tickers:
                capture_ace(ticker, source / ticker)
        if filings:
            filings = Path(filings).resolve(strict=True)
        stamp = cutoff or datetime.now(UTC).isoformat()
        if instant(stamp) > datetime.now(UTC):
            raise ValueError("fund cutoff is in the future")
        history_state = _state(history)
        release = _accepted_report(history, history_state.get("current"))
        manifest = release["release"]
        if instant(stamp) < max(instant(manifest["updated_utc"]), instant(manifest["first_seen_at"])):
            raise ValueError("history vintage unavailable by cutoff")
        with snapshot(manifest["source_file"], manifest["sha256"]) as (db, _, _):
            funds = {ticker: _one_fund(Path(source) / ticker, stamp, db, release, filings, records)
                     for ticker in tickers}
        if previous:
            prior = read_run(home)
            if instant(prior["as_of"]) > instant(stamp):
                raise ValueError("cannot move the current fund cutoff backwards")
            _validate_refresh(prior, funds)
        if _state(history) != history_state or _state(home) != initial:
            raise ValueError("registration changed during import, please retry")
        data = {
            "schema": SCHEMA, "version": __version__, "run_id": run_id, "as_of": stamp, "phase": "monitor",
            "data_kind": "historical", "retrospective_only": True, "previous": previous, "funds": funds,
            "history_stale": history_state.get("last_attempt") != history_state["current"],
            "scope": "accounts" if records else "public", "review": "pending",
        }
        data["sha256"] = _digest(data)
        _save(home / "runs" / (run_id + ".json"), data)
    except (OSError, sqlite3.Error, ValueError, ArithmeticError, KeyError, TypeError, AttributeError, RuntimeError) as error:
        if _state(home) == initial:
            _publish(home, attempt, run_id)
        raise ValueError(f"Fund import failed, prior registration preserved. {error}") from error
    _publish(home, {**attempt, "current": run_id}, run_id)
    return data


def configure(commands):
    cmd = commands.add_parser("funds", help="local ACE disclosure and mandate review")
    operations = cmd.add_subparsers(dest="operation", required=True)
    ingest = operations.add_parser("import", help="read a local disclosure folder or fetch official ACE records")
    source = ingest.add_mutually_exclusive_group(required=True)
    source.add_argument("--source", type=Path, help="captured issuer files in one folder per ticker")
    source.add_argument("--fetch", action="store_true", help="request a fresh copy from ACE")
    ingest.add_argument("--history", type=Path, default=HISTORY_HOME)
    ingest.add_argument("--filings", type=Path, help="local prospectuses with verified statement transcriptions")
    ingest.add_argument("--records", type=Path, help="separate dated holdings and benchmark inputs by ticker")
    ingest.add_argument("--cutoff", help="retrospective information cutoff with timezone")
    ingest.add_argument("--tickers", nargs="+", choices=PILOT + ARCHIVED_PILOT, default=PILOT)
    ingest.add_argument("--out", type=Path, default=PILOT_HOME / "funds")
    finos_shortcut.configure(operations, PILOT_HOME / "funds", "funds")


def command(args):
    if args.operation == "finos":
        return finos_shortcut.command(args)
    data = build(home=args.out, history=args.history, source=args.source, filings=args.filings,
                 records=args.records, cutoff=args.cutoff, tickers=args.tickers)
    for ticker, fund in data["funds"].items():
        print(ticker, fund["snapshot_date"], fund["strategy"], f"{len(fund['nav'])} NAVs",
              f"{len(fund['basket'])} creation rows", fund["status"])
    print(args.out / "runs" / (data["run_id"] + ".json"))
    return 2 if any(f["status"] == "unresolved" for f in data["funds"].values()) else 0
