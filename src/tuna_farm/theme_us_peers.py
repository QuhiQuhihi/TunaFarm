"""Local US peer holdings from public N-PORT-P filings, distinct from creation baskets.

The issuer download notices restrict reuse. This feed uses public N-PORT data
from the CC0 quarterly mirror or the SEC's public filing viewer, checked against
SEC submissions. An accepted filing and a local download have different timestamps.
"""

import hashlib
import json
import math
import os
import re
import time
import urllib.error
import urllib.request
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile

_MIRROR = "https://huggingface.co/datasets/trader298/sec-nport"
_LIST = "https://huggingface.co/api/datasets/trader298/sec-nport?blobs=true"
_SEC = "https://data.sec.gov/submissions/"
_FUNDS = {
    "DTCR": ("0001432353", "S000069709", "Global X Data Center & Digital Infrastructure ETF"),
    "IGV": ("0001100663", "S000004355", "iShares Expanded Tech-Software Sector ETF"),
}
_TABLES = ("SUBMISSION", "FUND_REPORTED_INFO", "FUND_REPORTED_HOLDING", "IDENTIFIERS")
# Only accession numbers explicitly tied to the series on the EDGAR filing index.
# A date or trust CIK alone also matches other funds.
_INDEXED = {
    "DTCR": ("0002048251-26-009612", "2026-08-31"),
    "IGV": ("0002071691-26-029089", "2026-09-30"),
}


def _now():
    return datetime.now(UTC).isoformat()


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Tuna Farm (automated EDGAR research)"})
    return urllib.request.urlopen(req, timeout=60)


def _json(url):
    with _get(url) as response:
        raw = response.read(8_000_001)
    if len(raw) > 8_000_000:
        raise ValueError("oversized metadata")
    return json.loads(raw)


def _catalog():
    data = _json(_LIST)
    if (data.get("id") != "trader298/sec-nport" or data["cardData"].get("license") != "cc0-1.0"
            or not re.fullmatch("[a-f0-9]{40}", data["sha"])):
        raise ValueError("unexpected N-PORT mirror or license")
    quarters = {}
    for item in data["siblings"]:
        match = re.fullmatch(r"([A-Z_]+)/year=(20[0-9]{2})/quarter=([1-4])/data.parquet", item["rfilename"])
        if not match or match[1] not in _TABLES:
            continue
        quarter = match[2] + "q" + match[3]
        # Include the original report for the IGV 2025-09 amendment filed in 2026.
        if quarter < "2025q4":
            continue
        digest = item["lfs"]["sha256"]
        if not re.fullmatch("[a-f0-9]{64}", digest) or not 0 < item["size"] <= 550_000_000:
            raise ValueError("invalid parquet manifest")
        quarters.setdefault(quarter, {})[match[1]] = {
            "url": f"{_MIRROR}/resolve/{data['sha']}/{item['rfilename']}",
            "sha256": digest, "size": item["size"],
        }
    if not quarters or any(set(q) != set(_TABLES) for q in quarters.values()):
        raise ValueError("incomplete N-PORT release")
    return quarters


def _file_digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _download(folder, spec):
    base = folder / "archives"
    base.mkdir(parents=True, exist_ok=True)
    path = base / (spec["sha256"] + ".parquet")
    if path.exists():
        if path.stat().st_size != spec["size"] or _file_digest(path) != spec["sha256"]:
            raise ValueError("cached N-PORT archive failed verification")
        return path
    staged = None
    try:
        with _get(spec["url"]) as response, NamedTemporaryFile(dir=base, delete=False) as tmp:
            staged = Path(tmp.name)
            while data := response.read(1024 * 1024):
                if tmp.tell() + len(data) > spec["size"]:
                    raise ValueError("oversized N-PORT response")
                tmp.write(data)
        if staged.stat().st_size != spec["size"] or _file_digest(staged) != spec["sha256"]:
            raise ValueError("N-PORT download failed verification")
        try:
            os.link(staged, path)
        except FileExistsError:
            if _file_digest(path) != spec["sha256"]:
                raise ValueError("conflicting N-PORT archive")
        return path
    finally:
        if staged:
            staged.unlink(missing_ok=True)


def _submissions(ticker, since):
    """Read just this trust's public filing identifiers from data.sec.gov."""
    cik = _FUNDS[ticker][0]
    base = _SEC + "CIK" + cik + ".json"
    data = _json(base)
    if int(data["cik"]) != int(cik):
        raise ValueError("SEC registrant mismatch")
    filings = data["filings"]
    batches = [(base, filings["recent"])]
    for entry in filings["files"]:
        if entry["filingTo"] < since:
            continue
        if not re.fullmatch("CIK" + cik + r"-submissions-[0-9]+\.json", entry["name"]):
            raise ValueError("SEC submission reference mismatch")
        time.sleep(1)
        url = _SEC + entry["name"]
        batches.append((url, _json(url)))
    result = {}
    for url, batch in batches:
        for i, form in enumerate(batch["form"]):
            if form not in ("NPORT-P", "NPORT-P/A") or batch["filingDate"][i] < since:
                continue
            row = {key: batch[key][i] for key in
                   ("form", "accessionNumber", "filingDate", "reportDate", "acceptanceDateTime")}
            result[row["accessionNumber"]] = dict(row, submissions_url=url)
    return result


def _extract(con, paths):
    # HOLDING_ID only joins within a single release. One holding may have several ID rows.
    for table in _TABLES:
        con.read_parquet(str(paths[table])).create_view(table, replace=True)
    funds = con.execute("""
        SELECT SERIES_ID, SERIES_NAME, ACCESSION_NUMBER, REPORT_DATE, FILING_DATE, SUB_TYPE,
               NET_ASSETS, TOTAL_ASSETS, TOTAL_LIABILITIES
        FROM FUND_REPORTED_INFO JOIN SUBMISSION USING (ACCESSION_NUMBER)
        WHERE SERIES_ID IN (?, ?) ORDER BY FILING_DATE, ACCESSION_NUMBER
    """, [fund[1] for fund in _FUNDS.values()]).fetchall()
    for series, name, accession, as_of, filed, form, nav, assets, liabilities in funds:
        ticker = next(t for t, v in _FUNDS.items() if v[1] == series)
        if name != _FUNDS[ticker][2] or not nav or nav <= 0 or abs(assets - liabilities - nav) > Decimal("0.01"):
            raise ValueError("fund identity or reported net assets mismatch")
        # List aggregation keeps separate identifiers from duplicating a holding's weight.
        cursor = con.execute("""
            WITH positions AS (
                SELECT * FROM FUND_REPORTED_HOLDING WHERE ACCESSION_NUMBER = ?
            ), ids AS (
                SELECT HOLDING_ID,
                    list(DISTINCT IDENTIFIER_ISIN) FILTER (WHERE IDENTIFIER_ISIN IS NOT NULL) AS isins,
                    list(DISTINCT IDENTIFIER_TICKER) FILTER (WHERE IDENTIFIER_TICKER IS NOT NULL) AS symbols
                FROM IDENTIFIERS SEMI JOIN positions USING (HOLDING_ID)
                GROUP BY HOLDING_ID
            )
            SELECT HOLDING_ID, ISSUER_NAME, ISSUER_TITLE, ISSUER_CUSIP, ASSET_CAT, BALANCE, UNIT,
                   CURRENCY_VALUE, CURRENCY_CODE, PERCENTAGE, PAYOFF_PROFILE, DERIVATIVE_CAT, isins, symbols
            FROM positions LEFT JOIN ids USING (HOLDING_ID) ORDER BY HOLDING_ID
        """, [accession])
        columns = [column[0].lower() for column in cursor.description]
        yield ticker, {
            "accession": accession, "as_of": as_of.isoformat(), "filed_on": filed.isoformat(),
            "form": form, "net_assets_usd": str(nav),
            "positions": [dict(zip(columns, row)) for row in cursor.fetchall()],
        }


def _identifier(values):
    codes = {v.strip() for v in values or () if v and v.strip().upper() not in ("N/A", "NA", "-", "")}
    if len(codes) > 1:
        raise ValueError("conflicting security identifiers")
    return next(iter(codes), None)


def _position(row, net):
    # Part C.2.d reports the position's USD value even when the security trades in a local currency.
    weight = float(row["percentage"])
    value = float(row["currency_value"])
    if (not math.isfinite(weight) or not math.isfinite(value) or not row["issuer_name"]
            or abs(value * 100 / net - weight) > 0.0001):
        raise ValueError("holding weight and USD value do not reconcile")
    cat = row["asset_cat"]
    balance = float(row["balance"]) if row["balance"] is not None else None
    return {"holding_id": str(row["holding_id"]), "name": row["issuer_name"], "title": row["issuer_title"],
            "asset_cat": cat, "asset_class": "Equity" if cat == "EC" else cat,
            "ticker": _identifier(row["symbols"]), "isin": _identifier(row["isins"]),
            "cusip": _identifier([row["issuer_cusip"]]), "sedol": None,
            "weight_pct": weight, "market_value_usd": value, "security_currency": row["currency_code"],
            "shares": balance if row["unit"] == "NS" else None, "balance": balance, "unit": row["unit"],
            "payoff_profile": row["payoff_profile"], "derivative_cat": row["derivative_cat"]}


def _snapshot(ticker, filing, official):
    cik, series, name = _FUNDS[ticker]
    accession = filing["accession"]
    if (not re.fullmatch(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", accession)
            or not official or official["accessionNumber"] != accession
            or official["form"] not in ("NPORT-P", "NPORT-P/A") or official["form"] != filing["form"]
            or official["reportDate"] != filing["as_of"] or official["filingDate"] != filing["filed_on"]
            or date.fromisoformat(filing["as_of"]) > date.fromisoformat(filing["filed_on"])):
        raise ValueError("SEC filing metadata not verified")
    accepted = datetime.fromisoformat(official["acceptanceDateTime"])
    if not accepted.tzinfo or accepted > datetime.now(UTC):
        raise ValueError("SEC acceptance unavailable")
    net = float(filing["net_assets_usd"])
    if not math.isfinite(net) or net <= 0:
        raise ValueError("missing net assets")
    rows = [_position(r, net) for r in filing["positions"]]
    equity = [r for r in rows if r["asset_cat"] == "EC"]
    if not equity or len({r["holding_id"] for r in rows}) != len(rows):
        raise ValueError("missing equities or duplicate position")
    return {
        "ticker": ticker, "fund_name": name, "kind": "holdings", "currency": "USD",
        "source": "SEC N-PORT · trader298/sec-nport (CC0 1.0)", "cik": cik, "series_id": series,
        "url": f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/primary_doc.xml",
        "submissions_url": official["submissions_url"], "as_of": filing["as_of"], "form": filing["form"],
        "accession": accession, "filed_on": filing["filed_on"], "accepted_at": official["acceptanceDateTime"],
        "published_at": None, "net_assets_usd": net, "weight_sum_pct": math.fsum(r["weight_pct"] for r in rows),
        "equity_weight_pct": math.fsum(r["weight_pct"] for r in equity),
        "missing_equity_isin_pct": math.fsum(r["weight_pct"] for r in equity if not r["isin"]),
        "rows": rows,
    }


def _digest(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _write_once(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = None
    try:
        with NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as tmp:
            staged = Path(tmp.name)
            json.dump(data, tmp, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))
        try:
            os.link(tmp.name, path)
        except FileExistsError:
            return False
        return True
    finally:
        if staged:
            staged.unlink(missing_ok=True)


def _read(path):
    entry = json.loads(path.read_text(encoding="utf-8"))
    if (_digest(entry["snapshot"]) != path.parent.name or entry["snapshot"]["ticker"] != path.parents[2].name
            or entry["snapshot"]["as_of"] != path.parents[1].name
            or entry["checksum"] != _digest([entry["snapshot"], entry["acquired_at"], entry["files"]])):
        raise ValueError("invalid peer snapshot")
    return dict(entry["snapshot"], sha256=path.parent.name, acquired_at=entry["acquired_at"], files=entry["files"])


def _save(folder, record, files):
    digest = _digest(record)
    path = folder / record["ticker"] / record["as_of"] / digest / "snapshot.json"
    acquired = _now()
    added = _write_once(path, {"snapshot": record, "acquired_at": acquired, "files": files,
                               "checksum": _digest([record, acquired, files])})
    _read(path)
    return digest, added


def snapshots(folder: Path):
    """Yield all verified versions, including amendments. Never backdate an amended position."""
    for ticker in _FUNDS:
        for day in sorted((folder / ticker).glob("????-??-??")):
            items = [_read(p) for p in day.glob("*/snapshot.json")]
            yield from sorted(items, key=lambda item: (item["accepted_at"], item["acquired_at"]))


def _release(folder, quarter, specs, con, official):
    paths = {table: _download(folder, spec) for table, spec in specs.items()}
    files = {table: dict(spec, downloaded_at=datetime.fromtimestamp(
        paths[table].stat().st_mtime, UTC).isoformat()) for table, spec in specs.items()}
    digests = []
    added = 0
    for ticker, filing in _extract(con, paths):
        item = _snapshot(ticker, filing, official[ticker].get(filing["accession"]))
        digest, new = _save(folder, item, files)
        digests.append(digest)
        added += int(new)
    if not digests:
        raise ValueError("no peer filings in release")
    _write_once(_receipt(folder, quarter, specs), {"quarter": quarter, "files": files, "snapshots": digests})
    return added


def _receipt(folder, quarter, specs):
    signature = _digest({k: v["sha256"] for k, v in specs.items()})
    return folder / "releases" / f"{quarter}-{signature}.json"


def _index_file(folder, ticker):
    return folder / "filings" / ticker / (_INDEXED[ticker][0] + ".json")


def _record_index(folder, ticker, official):
    accession, as_of = _INDEXED[ticker]
    cik, series, _ = _FUNDS[ticker]
    if (not official or official["accessionNumber"] != accession or official["reportDate"] != as_of
            or official["form"] != "NPORT-P" or official["filingDate"] < as_of):
        raise ValueError("unverified public filing")
    base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}"
    info = {"ticker": ticker, "series_id": series, "as_of": as_of, "accession": accession,
            "form": official["form"], "filed_on": official["filingDate"], "acquired_at": _now(),
            "accepted_at": official["acceptanceDateTime"], "published_at": None,
            "submissions_url": official["submissions_url"], "url": f"{base}/{accession}-index.htm"}
    _write_once(_index_file(folder, ticker), {"filing": info, "checksum": _digest(info)})


def _store_view(folder, ticker, facts):
    """Archive a complete, separately collected SEC XSL Part C table ahead of the quarterly mirror."""
    index = json.loads(_index_file(folder, ticker).read_text(encoding="utf-8"))
    ref = index["filing"]
    if (index["checksum"] != _digest(ref) or ref["ticker"] != ticker
            or (ref["accession"], facts["day"]) != _INDEXED[ticker]
            or (facts["series"], facts["name"]) != _FUNDS[ticker][1:]
            or not facts["count"] or facts["count"] != len(facts["rows"])
            or facts["item_counts"] != [facts["count"]] * 5
            or facts["line_count"] != facts["lines_read"]
            or Decimal(facts["assets"]) - Decimal(facts["liabilities"]) != Decimal(facts["net"])):
        raise ValueError("incomplete or mismatched SEC viewer table")
    currencies = {"United States Dollar": "USD", "Hong Kong Dollar": "HKD", "Singapore Dollar": "SGD",
                  "Australia Dollar": "AUD", "Korea (South) Won": "KRW", "Taiwan New Dollar": "TWD"}
    categories = {"Equity-common": "EC", "Repurchase agreement": "RA", "Derivative-equity": "DE",
                  "Short-term investment vehicle (e.g., money market fund, liquidity pool, or other cash management vehicle)": "STIV"}
    units = {"Number of shares": "NS", "Number of contracts": "NC", "Principal amount": "PA"}
    positions = []
    for line, name, title, cusip, isin, symbol, balance, unit, currency, value, pct, payoff, cat, future, deriv in facts["rows"]:
        positions.append({"holding_id": f"Part C L{line}", "issuer_name": name, "issuer_title": title,
                          "issuer_cusip": cusip, "isins": [isin], "symbols": [symbol or future],
                          "asset_cat": categories[cat], "balance": balance, "unit": units[unit],
                          "currency_value": value, "currency_code": currencies[currency], "percentage": pct,
                          "payoff_profile": payoff, "derivative_cat": deriv})
    filing = dict(ref, net_assets_usd=facts["net"], positions=positions)
    official = {"accessionNumber": ref["accession"], "form": ref["form"], "reportDate": ref["as_of"],
                "filingDate": ref["filed_on"], "acceptanceDateTime": ref["accepted_at"],
                "submissions_url": ref["submissions_url"]}
    item = _snapshot(ticker, filing, official)
    item["source"] = "SEC EDGAR N-PORT · Part C (XSL)"
    item["url"] = ref["url"].rsplit("/", 1)[0] + "/xslFormNPORT-P_X01/primary_doc.xml"
    fingerprint = _digest(facts)
    raw = folder / "archives" / (fingerprint + ".json")
    if not _write_once(raw, facts) and _digest(json.loads(raw.read_text(encoding="utf-8"))) != fingerprint:
        raise ValueError("conflicting SEC viewer evidence")
    return _save(folder, item, {"part_c_facts": {"url": item["url"], "sha256": fingerprint,
                                              "line_count": facts["line_count"], "row_count": facts["count"]}})


def missing_versions(folder: Path):
    """Return confirmed filing references that still lack verified holdings."""
    available = {item["accession"] for item in snapshots(folder)}
    result = []
    for ticker, (accession, _) in _INDEXED.items():
        path = _index_file(folder, ticker)
        if path.exists() and accession not in available:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data["checksum"] != _digest(data["filing"]) or data["filing"]["accession"] != accession:
                raise ValueError("filing index mismatch")
            result.append(data["filing"])
    return result


def _check(folder, *, bootstrap):
    quarters = _catalog()
    known = {entry["sha256"] for entry in snapshots(folder)}
    changed = {}
    for quarter, specs in sorted(quarters.items()):
        receipt = _receipt(folder, quarter, specs)
        if not bootstrap and receipt.is_file():
            verified = json.loads(receipt.read_text(encoding="utf-8"))["snapshots"]
            if verified and set(verified) <= known:
                continue
        changed[quarter] = specs
    pending = [t for t in _INDEXED if not _index_file(folder, t).exists()]
    if not changed and not pending:
        return 0
    official = {}
    for ticker in (_FUNDS if changed else pending):
        if official:
            time.sleep(1)
        official[ticker] = _submissions(ticker, "2025-10-01")
        if ticker in pending:
            _record_index(folder, ticker, official[ticker].get(_INDEXED[ticker][0]))
    if not changed:
        return 0
    import duckdb
    with duckdb.connect(":memory:", config={"threads": 2, "memory_limit": "512MB"}) as con:
        return sum(_release(folder, key, specs, con, official) for key, specs in changed.items())


def refresh(folder: Path, *, bootstrap=False):
    """Check the CC0 release manifest. New quarters require DuckDB in the feed interpreter."""
    result = {"added": 0, "counts": {}, "errors": [], "latest": {}, "missing_versions": []}
    try:
        result["added"] = _check(folder, bootstrap=bootstrap)
    except urllib.error.HTTPError as exc:
        result["errors"].append(f"N-PORT HTTP {exc.code}")
    except ImportError:
        result["errors"].append("새 분기 자료를 읽으려면 수집 환경에 DuckDB가 필요합니다.")
    except Exception as exc:  # noqa: BLE001 -- also handle optional DuckDB's backend errors
        # Do not leak request headers, filesystem paths, temporary CDN URLs or connection details.
        result["errors"].append(f"N-PORT 자료 수집 또는 검증 실패 ({type(exc).__name__})")
    try:
        for row in snapshots(folder):
            ticker = row["ticker"]
            result["counts"][ticker] = result["counts"].get(ticker, 0) + 1
            result["latest"][ticker] = row["as_of"]
        result["missing_versions"] = missing_versions(folder)
    except (ValueError, KeyError, TypeError, OSError):
        result["errors"].append("저장된 보유 내역 검증 실패")
    return result


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bootstrap", action="store_true")
    parser.add_argument("--folder", type=Path)
    args = parser.parse_args()
    path = args.folder or Path(os.environ["LOCALAPPDATA"]) / "Tuna Farm/Research/workspace/feeds/us_peers"
    status = refresh(path, bootstrap=args.bootstrap)
    print(json.dumps(status, ensure_ascii=False))
    raise SystemExit(1 if status["errors"] else 0)
