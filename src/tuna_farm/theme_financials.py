"""Read SEC EDGAR filings, preserving each reported duration, concept and accession.

Official endpoints and usage guidance
https://www.sec.gov/search-filings/edgar-application-programming-interfaces
https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data
https://www.sec.gov/about/webmaster-frequently-asked-questions
"""

import gzip
import hashlib
import io
import json
import math
import os
import re
import time
from datetime import UTC, date, datetime
from pathlib import Path
from threading import Lock
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from .idea_inbox import _private_path

_API = "https://data.sec.gov"
_FACTS = _API + "/api/xbrl/companyfacts/"
_SUBMISSIONS = _API + "/submissions/"
_START = "2021-01-01"
_FORMS = {"10-K", "10-Q", "10-KT", "10-QT", "20-F", "40-F", "6-K", "8-K"}
_SIZE = 64 * 1024**2
_GATE = Lock()
_LAST = 0.
_CONCEPTS = {
    "us-gaap": {
        "Revenues": "revenue",
        "SalesRevenueNet": "revenue",
        "RevenueFromContractWithCustomerExcludingAssessedTax": "revenue",
        "RevenueFromContractWithCustomerIncludingAssessedTax": "revenue",
        "OperatingIncomeLoss": "operating_income", "GrossProfit": "gross_profit",
        "NetIncomeLoss": "net_income", "ProfitLoss": "net_income",
        "EarningsPerShareDiluted": "eps_diluted", "EarningsPerShareBasic": "eps_basic",
        "EarningsPerShareBasicAndDiluted": "eps_basic_diluted",
    },
    "ifrs-full": {
        "Revenue": "revenue", "ProfitLossFromOperatingActivities": "operating_income",
        "GrossProfit": "gross_profit", "ProfitLoss": "net_income",
        "BasicEarningsLossPerShare": "eps_basic", "DilutedEarningsLossPerShare": "eps_diluted",
    },
}
_NOTES = [
    "공시 원문의 기간, 통화와 항목을 유지합니다. 같은 항목의 후속 공시와 수정 공시도 별도 기록입니다.",
    "최초 제출일은 같은 분류 체계, 원문 항목, 단위와 관측 기간에 대해 수집한 가장 이른 제출일입니다.",
    "분기 구분은 보고 기간 길이를 기준으로 합니다. 연간 또는 누적 공시에서 4분기 값을 역산하지 않습니다.",
    "접수 시각은 공개 시각과 다릅니다. 공개 시각을 확인하지 못한 자료로 장중 시점 판단을 내릴 수 없습니다.",
    "주당 이익은 각 공시 기준입니다. 주식 분할, 예탁증서 비율, 주식 종류와 비교 기준을 별도로 확인하세요.",
]


def _now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def _encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def _write(path, body):
    path.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    tmp = path.with_suffix("." + uuid4().hex + ".tmp")
    try:
        with tmp.open("xb") as handle:
            handle.write(body)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _archive(folder, category, body):
    digest = hashlib.sha256(body).hexdigest()
    compressed = category == "raw"
    name = f"{category}/{digest}.json" + (".gz" if compressed else "")
    path = folder / name
    if path.parent.is_symlink() or path.parent.is_junction() or path.is_symlink():
        raise ValueError("보관 경로 확인 필요")
    if not path.exists():
        _write(path, gzip.compress(body, compresslevel=4, mtime=0) if compressed else body)
    elif (gzip.decompress(path.read_bytes()) if compressed else path.read_bytes()) != body:
        raise ValueError("이전 공시 보관본의 무결성 확인 필요")
    return {"path": name, "sha256": digest}


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class _Denied(Exception):
    """Stop the remaining SEC requests on explicit access or throttling responses."""


def _download(url):
    global _LAST
    agent = os.getenv("SEC_USER_AGENT") or os.getenv("EDGAR_IDENTITY") or "Tuna Farm (automated EDGAR research)"
    if not re.fullmatch(r"[ -~]{3,256}", agent) or not agent.strip():
        raise ValueError("SEC 요청 식별자 확인 필요")
    request = Request(url, headers={"User-Agent": agent, "Accept": "application/json", "Accept-Encoding": "gzip"})
    with _GATE:
        time.sleep(max(0., .55 - (time.monotonic() - _LAST)))
        _LAST = time.monotonic()
        try:
            with build_opener(_NoRedirect()).open(request, timeout=30) as response:
                if response.status != 200 or response.headers.get_content_type() != "application/json":
                    raise ValueError("SEC 응답 형식 확인 필요")
                body = response.read(_SIZE + 1)
                if response.headers.get("Content-Encoding", "").lower() == "gzip":
                    with gzip.GzipFile(fileobj=io.BytesIO(body)) as stream:
                        body = stream.read(_SIZE + 1)
                if len(body) > _SIZE:
                    raise ValueError("SEC 응답 크기 확인 필요")
                return body
        except HTTPError as exc:
            exc.close()
            if exc.code in (401, 403, 429):
                raise _Denied(f"SEC HTTP {exc.code} · 추가 수집 중단") from None
            raise


def _source(folder, url, prior):
    """Reuse validated same-day captures for repeated scheduled checks."""
    cached = next((v for v in prior if v["source_url"] == url), None)
    if cached and cached["retrieved_at"][:10] == _now()[:10]:
        digest = cached["sha256"]
        if re.fullmatch("[0-9a-f]{64}", digest):
            path = folder / "raw" / (digest + ".json.gz")
            if path.is_file() and not path.is_symlink():
                raw = gzip.decompress(path.read_bytes())
                if hashlib.sha256(raw).hexdigest() == digest:
                    return json.loads(raw), cached
    raw = _download(url)
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise TypeError("공시 원문 구조 확인 필요")
    return payload, {"source_url": url, "retrieved_at": _now(), **_archive(folder, "raw", raw)}


def _date(s):
    return isinstance(s, str) and date.fromisoformat(s).isoformat() == s


def _period(days):
    # Keep the original dates for atypical financial calendars and transition filings.
    for low, high, label in ((84, 98, "quarter"), (175, 189, "six_month"),
                             (266, 280, "nine_month"), (357, 371, "annual")):
        if low <= days <= high:
            return label
    return "other"


def _acceptance(recent):
    keys = ("accessionNumber", "filingDate", "form", "acceptanceDateTime", "reportDate")
    mapping = {}
    for acc, filed, form, accepted, report in zip(*(recent[k] for k in keys), strict=True):
        if not accepted:
            continue
        stamp = datetime.fromisoformat(accepted)
        if stamp.tzinfo is not None:
            mapping[(acc, filed, form)] = (accepted, report or None)
    return mapping


def _extract(doc, cik, timestamps, through):
    """Keep all observed versions, including amendments and comparative disclosures."""
    if str(doc["cik"]).zfill(10) != cik or not doc.get("entityName"):
        raise ValueError("SEC 기업 식별자 불일치")
    records = []
    rejected = 0
    for taxonomy, tags in _CONCEPTS.items():
        namespace = doc["facts"].get(taxonomy, {})
        for concept, metric in tags.items():
            units = namespace.get(concept, {}).get("units", {})
            for unit, rows in units.items():
                pattern = r"[A-Z]{3}/shares" if metric.startswith("eps_") else r"[A-Z]{3}"
                for row in rows:
                    try:
                        start, end, filed = row["start"], row["end"], row["filed"]
                        if not _date(end) or not _date(start) or not _date(filed):
                            raise ValueError
                        if end < _START:
                            continue
                        acc, value, form = row["accn"], row["val"], row["form"]
                        if isinstance(form, str) and form.removesuffix("/A") not in _FORMS:
                            continue
                        if (not start <= end <= filed <= through or not re.fullmatch(pattern, unit)
                                or not re.fullmatch(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", acc)
                                or not isinstance(form, str) or not form
                                or type(value) not in (int, float) or not math.isfinite(value)):
                            raise ValueError
                    except (KeyError, TypeError, OverflowError, ValueError):
                        rejected += 1
                        continue
                    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
                    accepted, report = timestamps.get((acc, filed, form), (None, None))
                    url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{acc}-index.html"
                    records.append({
                        "taxonomy": taxonomy, "concept": concept, "metric": metric, "unit": unit, "value": value,
                        "start": start, "end": end, "period_kind": _period(days), "duration_days": days,
                        "filed": filed, "accepted_at": accepted, "available_at": None, "report_date": report,
                        "accession": acc, "form": form, "amendment": form.endswith("/A"), "source_url": url,
                        "filing_fy": row.get("fy"), "filing_fp": row.get("fp"), "frame": row.get("frame"),
                    })
    records.sort(key=lambda r: (r["filed"], r["accession"], r["end"], r["start"], r["concept"], r["unit"]))
    first = {}
    for row in records:
        key = tuple(row[k] for k in ("taxonomy", "concept", "unit", "start", "end"))
        row["first_filed"] = first.setdefault(key, row["filed"])
    return records, rejected


def _summary(records):
    quarters = [r for r in records if r["period_kind"] == "quarter"]
    return {
        "records": len(records), "quarterly_records": len(quarters),
        "quarterly_metrics": sorted({r["metric"] for r in quarters}),
        "quarterly_end": max((r["end"] for r in quarters), default=None),
        "quarterly_start": min((r["start"] for r in quarters), default=None),
        "quarterly_periods": len({(r["start"], r["end"]) for r in quarters}),
        "period_start": min((r["start"] for r in records), default=None),
        "period_end": max((r["end"] for r in records), default=None),
        "filing_start": min((r["filed"] for r in records), default=None),
        "filing_end": max((r["filed"] for r in records), default=None),
        "amendments": sum(r["amendment"] for r in records),
        "accepted": sum(r["accepted_at"] is not None for r in records),
        "accessions": len({r["accession"] for r in records}),
    }


def _issuer(folder, ticker, company, prior, stopped):
    cik = company["cik"]
    source_url = f"{_FACTS}CIK{cik}.json"
    sources, diagnostics = [], []
    doc, source = _source(folder, source_url, prior)
    sources.append(source)
    if str(doc.get("cik")).zfill(10) != cik:
        raise ValueError("SEC 기업 식별자 불일치")
    timestamps = {}
    try:
        filings, metadata = _source(folder, f"{_SUBMISSIONS}CIK{cik}.json", prior)
        if filings["cik"] != cik:
            raise ValueError("SEC 기업 식별자 불일치")
        timestamps = _acceptance(filings["filings"]["recent"])
        sources.append(metadata)
        for file in filings["filings"]["files"]:
            if file["filingTo"] < _START:
                continue
            if not re.fullmatch(rf"CIK{cik}-submissions-[0-9]+\.json", file["name"]):
                raise ValueError("SEC 제출 이력 경로 확인 필요")
            earlier, extra = _source(folder, _SUBMISSIONS + file["name"], prior)
            timestamps.update(_acceptance(earlier))
            sources.append(extra)
    except _Denied as exc:
        stopped.append(str(exc))
        diagnostics.append(str(exc))
    except (OSError, KeyError, ValueError, TypeError, EOFError):
        diagnostics.append("일부 공시의 접수 시각을 확인하지 못했습니다.")
    records, rejected = _extract(doc, cik, timestamps, source["retrieved_at"][:10])
    if rejected:
        diagnostics.append(f"단위, 날짜, 식별자 또는 값 확인 필요 · {rejected}건 제외")
    if not records:
        raise ValueError("대상 기간의 표준 공시 항목 없음")
    summary = _summary(records)
    if not summary["quarterly_records"]:
        diagnostics.append("분기 단독 공시 값 없음")
    if summary["accepted"] < len(records):
        diagnostics.append(f"접수 시각 미확인 {len(records) - summary['accepted']}건")
    common = {"symbol": ticker, "name": company["name"], "cik": cik, "entity_name": doc["entityName"],
              "source_url": source_url, "sources": sources, "retrieved_at": source["retrieved_at"],
              "diagnostics": diagnostics, "excluded": rejected}
    saved = _archive(folder, "facts", _encode({**common, "records": records}))
    return {**common, **summary, **saved, "status": "ok"}


def _companies(path):
    companies = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(companies, dict) or not companies:
        raise ValueError("미국 공시 기업 목록 확인 필요")
    for ticker, row in companies.items():
        if (not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,16}", ticker) or not isinstance(row, dict)
                or not isinstance(row.get("cik"), str) or not re.fullmatch("[0-9]{10}", row["cik"])
                or not int(row["cik"]) or not isinstance(row.get("name"), str) or not row["name"].strip()):
            raise ValueError("미국 공시 종목, 기업명과 10자리 CIK 확인 필요")
    return companies


def refresh(folder: Path, *, bootstrap=False):
    """Ingest the supplied public CIKs. Archive snapshots outside Git before publication.

    Daily refresh reuses this UTC day's verified captures. bootstrap=True explicitly
    requests a new capture. A failed refresh never overwrites a previous fact file.
    """
    folder = Path(folder).resolve()
    companies = _companies(_private_path(folder / "issuers.json"))
    manifest = _private_path(folder / "manifest.json")
    old = json.loads(manifest.read_text(encoding="utf-8"))["issuers"] if manifest.is_file() else {}
    entries, stopped, fetched = {}, [], {}
    for ticker, company in sorted(companies.items()):
        cik = company["cik"]
        prev = old.get(ticker, {})
        if prev.get("cik") != cik:
            prev = {}
        prior = fetched.get(cik, [] if bootstrap else prev.get("sources", []))
        try:
            if stopped:
                raise _Denied(stopped[0])
            entry = _issuer(folder, ticker, company, prior, stopped)
            fetched[cik] = entry["sources"]
        except (_Denied, HTTPError, OSError, KeyError, TypeError, ValueError, EOFError) as exc:
            if isinstance(exc, _Denied):
                message = str(exc)
                if not stopped:
                    stopped.append(message)
            elif isinstance(exc, HTTPError):
                message = f"SEC HTTP {exc.code} · 공시 원문 미수집"
            else:
                message = "공시 원문, 식별자 또는 표준 공시 항목 확인 필요"
            entry = {"symbol": ticker, "name": company["name"], "cik": cik, "records": 0,
                     "source_url": f"{_FACTS}CIK{cik}.json", **prev, "diagnostics": [message],
                     "status": "stale" if prev.get("path") else "withheld"}
        entries[ticker] = entry
    current = [entry for entry in entries.values() if entry["status"] == "ok"]
    result = {
        "status": "ok" if len(current) == len(entries) else "partial" if current else "withheld",
        "updated_at": _now(), "source_url": _FACTS, "period_end_from": _START, "requested": len(companies),
        "succeeded": len(current), "failed": len(companies) - len(current),
        "quarterly_issuers": sum(bool(v["quarterly_records"]) for v in current),
        "notes": _NOTES, "diagnostics": stopped, "issuers": entries,
    }
    for field in ("records", "quarterly_records", "quarterly_periods", "accessions", "accepted", "amendments", "excluded"):
        result[field] = sum(v[field] for v in current)
    for field in ("period_start", "period_end", "filing_start", "filing_end", "quarterly_end", "quarterly_start"):
        fn = min if field.endswith("start") else max
        result[field] = fn((v[field] for v in current if v[field]), default=None)
    content = _encode(result)
    _archive(folder, "manifests", content)
    _write(manifest, content)
    return result
