"""Prepare a read-only public filing snapshot and query the local Docker stack."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
from tempfile import NamedTemporaryFile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / "src"))
PRICES = "C:/workspace/tuna/stock_etf_history/US_KR_stocks_ETFs_2022-01-01_2026-12-24.sqlite"


def reader(path):
    con = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    con.execute("PRAGMA query_only = ON")
    con.execute("PRAGMA trusted_schema = OFF")
    con.row_factory = sqlite3.Row
    return closing(con)


def snapshot(feeds, market):
    with reader(market) as db:
        start, end, count = db.execute(
            "SELECT min(trade_date),max(trade_date),count(*) FROM prices"
        ).fetchone()
    if not count or date.fromisoformat(start) > date.fromisoformat(end):
        raise ValueError("시세 DB 기간 확인 필요")
    registry = {
        key: json.loads((feeds / folder / "issuers.json").read_bytes())
        for key, folder in [('DART', 'kr_financials'), ('SEC', 'us_financials')]
    }
    with reader(feeds / "current.sqlite") as db:
        db.execute("BEGIN")
        made, = db.execute("SELECT generated_at FROM provenance").fetchone()
        records = {}
        for row in db.execute(
            """SELECT * FROM fact WHERE filed BETWEEN ? AND ?
               ORDER BY accession,period_end,period_start,metric,concept,rowid""", (start, end)
        ):
            r = dict(row)
            fields = json.loads(r.pop("original_fields"), parse_float=Decimal)
            if (any(fields.get(field) != r[field] for field in ("metric","concept","unit","accession"))
                    or fields["start"] != r["period_start"] or fields["end"] != r["period_end"]
                    or Decimal(str(fields["value"])) != Decimal(str(r["value"]))):
                raise ValueError("조회 DB와 보관 수치 불일치")
            source = {"DART":"DART", "SEC XBRL":"SEC", "SEC 6-K":"SEC"}[r['source']]
            company = registry[source][r["symbol"]]
            if company["corp" if source == "DART" else "cik"] != r["issuer_id"]:
                raise ValueError("제출인 식별자 불일치")
            tag = {k:r[k] for k in ("accession","issuer_id","symbol","filed")}
            tag.update(regulator=source, name=company["name"], form=fields.get("form"))
            entry = records.setdefault(r["accession"], {"header":tag,"facts":[]})
            if entry["header"] != tag:
                raise ValueError("중복 접수번호의 기업, 양식 또는 제출일 불일치")
            # Preserve comparative columns but do not silently apply a later
            # filing's narrative to a prior period in the combined search.
            r["current_period"] = (
                source == "DART" or fields.get("column") == "current"
                or (r["source"] == "SEC XBRL" and r["period_end"] == fields.get("report_date"))
            )
            r["value"] = str(fields["value"])
            r["original_fields"] = row["original_fields"]
            entry["facts"].append(r)
        if not records:
            raise ValueError("조회 기간에 재무 자료가 없습니다")
    import kr_facts
    import us_facts

    for v in us_facts.extra(feeds, records):
        records[v["accession"]]["facts"].append(v)
    for v in kr_facts.extra(feeds):
        if not start <= v["filed"] <= end:
            continue
        entry = records[v["accession"]]
        if (any(entry["header"][k] != v[k] for k in ("issuer_id", "symbol", "filed"))
                or entry["facts"][0]["source_version"] != v["source_version"]):
            raise ValueError("수집본이 바뀌었습니다. 공시 버전을 확인하세요.")
        entry["facts"].append(dict(v, current_period=True, value=str(v["value"])))
    return dict(start=start, end=end, price_rows=count, feed_version=made, records=records)


def stage(folder, data):
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True).encode()
    digest = hashlib.sha256(payload).hexdigest()
    out = folder / (digest + ".json")
    if not out.exists():
        with NamedTemporaryFile(dir=folder, delete=False) as tmp:
            tmp.write(payload)
        Path(tmp.name).replace(out)
    return digest


def coverage(plan,counts,errors,failed):
    """Retain one row per listing, including missing and unresolved issuers."""
    records=[]
    per_market=defaultdict(Counter)
    for listing in plan["listings"]:
        job=listing["job"]
        status=listing["reason"]
        n=counts.get(job,{})
        if n:
            status="joint" if n["joint"] else "text_only" if n["text"] else "facts_only"
        elif job:
            status="held" if job in errors else "download_failed" if job in failed else "waiting"
        per_market[listing["country"]][status]+=1
        header={key:listing.get(key) for key in (
            "country","listing_id","symbol","asset_type","issuer_id","issuer_link","is_active_listing")}
        records.append(dict(header,status=status,filings=n.get("filings"),text=n.get("text"),joint=n.get("joint"),
                            issue=errors.get(job) or failed.get(job)))
    return dict(start=plan["start"],end=plan["end"],market=plan["market"],rev=plan["rev"],
                by_listing=per_market,listings=records)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=["start", "sample", "build", "status", "check", "search", "missing",
                                        "market-status", "market-check", "evidence-check", "stop"])
    cli.add_argument("--market", type=Path, default=Path(PRICES))
    cli.add_argument("--text")
    cli.add_argument("--symbol")
    cli.add_argument("--accession")
    cli.add_argument("--metric", default="operating_income")
    cli.add_argument("--unit")
    cli.add_argument("--period", choices=["annual","quarter","six_month","nine_month","instant"])
    cli.add_argument("--minimum")
    cli.add_argument("--through", type=date.fromisoformat)
    cli.add_argument("--point-in-time", action="store_true",
                     help="Use only previously archived vintages before --through, 00:00 Asia/Seoul")
    cli.add_argument("--scope", choices=["body","accounting","audit","notes","boilerplate"],default="body")
    cli.add_argument("--include-comparatives", action="store_true",
                     help="Also return prior periods explicitly carried in this filing")
    cli.add_argument("--limit", type=int, default=10)
    args = vars(cli.parse_args())
    if args["action"] == "search":
        args["text"] = (args["text"] or "").strip()
        if not (args["text"] or args["symbol"] or args["accession"]) or not args["unit"]:
            cli.error("search requires a phrase, symbol or accession and --unit")
        if args["metric"] == "any" and (args["period"] or args["minimum"] is not None):
            cli.error("period and minimum require a numeric metric")
        if args["minimum"] is not None and not Decimal(args["minimum"]).is_finite():
            cli.error("invalid amount")
        if not 1 <= args["limit"] <= 100 or len(args["text"]) > 256:
            cli.error("limit 1..100, text length 1..256")
    base = Path(os.environ["LOCALAPPDATA"]) / "Tuna Farm"
    home = base / "Filings"
    if args["action"]=="search" and args["symbol"]:
        args["symbol"]=args["symbol"].strip().upper()
        plan=home/"market"/"plan.json"
        if plan.is_file() and not args["point_in_time"]:
            rows=[r for r in json.loads(plan.read_bytes())["listings"] if r["symbol"]==args["symbol"]]
            args["issuers"]=sorted({r["issuer_id"] for r in rows if r.get("issuer_id")})
            args["preferred"]=any(r["asset_type"]=="Preferred" for r in rows)
            args["inferred"]=any(r.get("issuer_link")=="preferred_inferred" for r in rows)
    for name in ("input","kr","us","reports"):
        (home / name).mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, FILINGS_HOME=home.as_posix())
    compose = ["docker","compose","-f",str(HERE / "compose.yaml")]
    if args["action"] == "start":
        password = home / "ledger.key"
        if not password.exists():
            with password.open("x", encoding="ascii") as f:
                f.write(secrets.token_urlsafe(36))
        subprocess.run(compose + ["--profile","cli","build","tool","search"],env=env,check=True)
        subprocess.run(compose + ["up","-d","--wait","--wait-timeout","150"],env=env,check=True)
        return
    if args["action"] == "stop":
        subprocess.run(compose + ["stop"],env=env,check=True)
        return
    market = args.pop("market")
    if args["action"] in ("sample","build"):
        args["snapshot"] = stage(home / "input", snapshot(base/"Research/workspace/feeds",market))
    result = subprocess.run(compose + ["run","--rm","--no-deps","-T","tool"],
                            input=json.dumps(args,default=str).encode(), stdout=subprocess.PIPE,
                            check=True, env=env)
    output = json.loads(result.stdout)
    if args["action"].startswith("market-"):
        issues={}
        for name in ("progress","download"):
            path = home/"market"/(name+".json")
            if path.is_file():
                data = json.loads(path.read_bytes())
                issues[name]=data.pop("errors",{})
                data["issues"]=len(issues[name])
                output[name]=data
        counts=output.pop("coverage",None)
        plan=home/"market"/"plan.json"
        if counts is not None and plan.is_file():
            import us
            report=coverage(json.loads(plan.read_bytes()),counts,issues.get("progress",{}),issues.get("download",{}))
            report["release"]=output["release"]
            us.save(plan.with_name("coverage.json"),us.encode(report))
            output["by_listing"]=report["by_listing"]
        result.stdout=json.dumps(output,ensure_ascii=False).encode()
    if args["action"] != "search":
        report = home/"reports"/(output["release"]+"-"+args["action"]+".json")
        report.write_bytes(result.stdout)
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
