"""Check locally transcribed quarterly income statements against SEC 6-K filings.

No network, estimates or interpolation. Additional exhibits require a new dated
entry in releases.json. Each figure remains tied to its own exhibit and column.
"""

import gzip
import hashlib
import json
import math
import re
from datetime import date, datetime
from pathlib import Path

from . import theme_financials as sec

_FIELDS = {
    "revenue": "Total revenue", "gross_profit": "Gross profit", "operating_income": "Operating income",
    "net_income": "Net income", "eps_basic": "Basic", "eps_diluted": "Diluted",
}
_HEADER = {"section": "Consolidated Statements of Income", "unit": "USD thousands except per share",
           "basis": "US GAAP", "exhibit": "99.1"}
_NOTES = [
    "SEC 6-K 첨부 99.1의 분기 손익계산서를 대조해 전사한 값입니다. 새 공시의 수치 반영은 별도 확인이 필요합니다.",
    "당기 열과 다음 해에 제시한 전년 동기 열을 구분합니다. 제출일, 발표일과 SEC 접수 시각을 함께 보존합니다.",
    "원문 금액은 천 달러에서 달러로 환산했습니다. 주당 이익은 원문 수치를 유지합니다.",
]


def _submissions(folder, company):
    cik = company["cik"]
    filings, sources = {}, []
    for ref in company["sources"]:
        url = ref["source_url"]
        if not re.fullmatch(re.escape(sec._SUBMISSIONS) + rf"CIK{cik}(?:-submissions-[0-9]+)?\.json", url):
            continue
        digest = ref["sha256"]
        if not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("SEC 제출 이력 참조 확인 필요")
        path = sec._private_path(folder / "raw" / (digest + ".json.gz"))
        raw = gzip.decompress(path.read_bytes())
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("SEC 제출 이력 원본 확인 필요")
        doc = json.loads(raw)
        if "filings" in doc:
            if doc["cik"] != cik:
                raise ValueError("제출 이력의 기업 식별자 확인 필요")
            doc = doc["filings"]["recent"]
        for (acc, filed, form), (accepted, report) in sec._acceptance(doc).items():
            if form in ("6-K", "6-K/A"):
                filings[acc] = {"accession": acc, "filed": filed, "accepted_at": accepted,
                                "form": form, "amendment": form.endswith("/A"), "report_date": report}
        sources.append(ref)
    return filings, sources


def _observations(document, filings):
    if any(document.get(k) != v for k, v in _HEADER.items()) or not document["releases"]:
        raise ValueError("공시의 회계 기준, 표 제목, 단위와 항목 확인 필요")
    stamp = datetime.fromisoformat(document["captured_at"])
    if stamp.tzinfo is None or stamp > datetime.fromisoformat(sec._now()):
        raise ValueError("공시 확인 시각 확인 필요")
    data, seen = [], set()
    for release in document["releases"]:
        acc = release["accession"]
        filing = filings.get(acc)
        if not filing or acc in seen:
            raise ValueError("SEC 6-K 제출 이력과 공시 번호 확인 필요")
        seen.add(acc)
        end = date.fromisoformat(release["end"])
        announced = release["release_date"]
        url = f"https://www.sec.gov/Archives/edgar/data/{int(document['cik'])}/{acc.replace('-', '')}/exhibit_99-1.htm"
        if (url != release["source_url"] or end.strftime("%m-%d") not in ("03-31", "06-30", "09-30", "12-31")
                or not sec._date(announced) or not release["end"] < announced <= filing["filed"] <= stamp.date().isoformat()):
            raise ValueError("공시 원본과 결산일, 발표일, 제출일 확인 필요")
        for column in ("current", "prior_year"):
            if column == "prior_year" and column not in release:
                continue
            values = release[column]
            if not isinstance(values, dict) or values.keys() != _FIELDS.keys():
                raise ValueError("분기 손익계산서 항목 확인 필요")
            period_end = end.replace(year=end.year - (column == "prior_year"))
            period_start = period_end.replace(month=end.month - 2, day=1)
            for key, value in values.items():
                eps = key.startswith("eps_")
                if type(value) not in (int, float) or not math.isfinite(value) or (not eps and type(value) is not int):
                    raise ValueError("금액과 주당 이익 단위 확인 필요")
                data.append({
                    **filing, "release_date": announced, "available_at": None, "source_url": url,
                    "column": column, "start": period_start.isoformat(), "end": period_end.isoformat(),
                    "duration_days": (period_end - period_start).days + 1, "period_kind": "quarter",
                    "basis": document["basis"], "exhibit": document["exhibit"], "section": document["section"],
                    "concept": _FIELDS[key], "metric": key, "reported_value": value,
                    "reported_unit": "USD/shares" if eps else "USD thousands",
                    "unit": "USD/shares" if eps else "USD", "value": value if eps else value * 1000,
                })
    data.sort(key=lambda item: (item["filed"], item["accession"], item["end"], item["metric"]))
    first = {}
    for row in data:
        key = (row["end"], row["metric"])
        if row["column"] == "current":
            first.setdefault(key, row)
        if key not in first:
            raise ValueError("전년 동기 열과 대조할 최초 분기 공시가 필요합니다.")
        row["first_filed"] = first[key]["filed"]
        row["differs_from_original"] = row["value"] != first[key]["value"]
    return data


def refresh(folder: Path, *, bootstrap=False):
    """Revalidate the local, dated transcriptions against the current SEC capture."""
    folder = Path(folder).resolve()
    primary = folder.parent / "us_financials"
    path = sec._private_path(folder / "manifest.json")
    try:
        doc = json.loads(sec._private_path(folder / "releases.json").read_text(encoding="utf-8-sig"))
        latest = json.loads(sec._private_path(primary / "manifest.json").read_text(encoding="utf-8"))
        ticker = doc["symbol"]
        entity = latest["issuers"][ticker]
        if entity["cik"] != doc["cik"] or entity["status"] != "ok":
            raise ValueError("원문과 SEC 제출 기업 확인 필요")
        filings, sources = _submissions(primary, entity)
        rows = _observations(doc, filings)
        source = sec._archive(folder, "transcriptions", sec._encode(doc))
        summary = {**sec._summary(rows), "current": sum(r["column"] == "current" for r in rows),
                   "comparative": sum(r["column"] == "prior_year" for r in rows),
                   "differences": sum(r["differs_from_original"] for r in rows)}
        unreviewed = sum(f["filed"] > summary["filing_end"] for f in filings.values())
        item = {"symbol": ticker, "cik": doc["cik"], "name": entity["name"], "source_url": rows[-1]["source_url"],
                "sources": sources, "transcription": source, "retrieved_at": doc["captured_at"],
                "diagnostics": [], "later_filings_to_check": unreviewed}
        saved = sec._archive(folder, "facts", sec._encode({**item, "records": rows}))
        result = {**summary, "status": "ok", "source_url": item["source_url"], "quarterly_issuers": 1,
                  "requested": 1, "succeeded": 1, "failed": 0, "diagnostics": [], "notes": _NOTES,
                  "issuers": {ticker: {**item, **summary, **saved, "status": "ok"}}}
    except (OSError, KeyError, TypeError, ValueError, ArithmeticError, EOFError):
        result = {"status": "withheld", "requested": 1, "succeeded": 0, "failed": 1, "records": 0,
                  "diagnostics": ["6-K 첨부 자료와 SEC 제출 이력을 확인하세요."], "issuers": {}}
    result["updated_at"] = sec._now()
    body = sec._encode(result)
    sec._archive(folder, "manifests", body)
    sec._write(path, body)
    return result
