"""Read dated public EDGAR sections when the regular issuer/panel pair is missing.

The caller verifies the pinned Parquet digest. Symbol selection identifies only a
candidate file. Every submission must independently identify the issuer and URL.
"""

from datetime import date
from itertools import groupby
from pathlib import Path
import re

if __package__:
    from . import market_us
else:
    import market_us


_SYMBOL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._$-]{0,29}")
_CIK = re.compile("[0-9]{10}")
_TABLE = re.compile(r"<(?:table|script|style)\b", re.I)


def select(key, sym, by_id, catalog_files):
    """Try exact-CIK registered names first, then the historical listing symbol."""
    if not _CIK.fullmatch(key or "") or not int(key):
        return None
    registered = sorted(by_id.get(key, ()), key=lambda pair: (
        pair[0] != sym, len(pair[0]), pair[0]))
    for symbol, name in [*registered, (sym, "")]:
        if _SYMBOL.fullmatch(symbol or ""):
            spec = catalog_files.get(f"edgar/docs/{symbol}.parquet")
            if spec:
                return symbol, name, spec
    return None


def _url_ok(url, cik, acc):
    # Accessions can begin with a third-party filing agent's number.
    pattern = (r"https://www\.sec\.gov/Archives/edgar/data/"
               rf"(?:{cik}|{int(cik)})/{acc.replace('-', '')}/"
               r"[A-Za-z0-9_-][A-Za-z0-9_.-]*\.(?:htm|html|txt)")
    return isinstance(url, str) and re.fullmatch(pattern, url) is not None


def _submission(records, symbol, cik, first, last):
    header = records[0][:8]
    acc, issuer, ticker, name, form, filed, end, url = header
    if (issuer != cik or ticker != symbol or form not in market_us._ALLOWED
            or not market_us._ACCESSION.fullmatch(acc or "") or not _url_ok(url, cik, acc)):
        return None
    try:
        day, through = date.fromisoformat(filed), date.fromisoformat(end)
    except (TypeError, ValueError):
        return None
    if (not first <= day <= last or through > day or filed != day.isoformat()
            or end != through.isoformat() or acc[11:13] != filed[2:4]):
        return None
    sections = []
    for i, record in enumerate(records):
        seq, title, raw = record[8:]
        if (record[:8] != header or not isinstance(seq, int) or seq != i
                or not isinstance(title, str) or not title.strip() or not isinstance(raw, str)):
            return None
        # Public docs encode financial tables as pipe-delimited rows.
        if _TABLE.search(raw):
            continue
        text = "\n".join(line for line in raw.splitlines() if "|" not in line and line.count("\t") < 2)
        if text.strip():
            sections.append(dict(title=title, text=text.strip(), section_order=i))
    if sections:
        return dict(accession=acc, issuer_id=issuer, symbol=symbol, name=name or "", form=form,
                    filed=filed, source_url=url, sections=sections, facts=[], text_status="matched_docs",
                    period_end=end, amendment=form.endswith("/A"))
    return None


def read(symbol: str, issuer_id: str, finance: Path | None, panel: Path | None,
         start: str, end: str) -> list[dict]:
    """Here panel denotes edgar/docs/<symbol>.parquet, never edgar/panel."""
    import duckdb

    if not _CIK.fullmatch(issuer_id) or not int(issuer_id):
        raise ValueError("invalid_cik")
    if not _SYMBOL.fullmatch(symbol):
        raise ValueError("invalid_symbol")
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if first > last:
        raise ValueError("invalid_filing_interval")
    reports = {}
    if finance is not None:
        try:
            entries = market_us.read(symbol, issuer_id, finance, None, start, end)
        except ValueError as exc:
            if str(exc) not in ("no_verified_accessions", "no_supported_facts_or_sections"):
                raise
        else:
            reports = {doc["accession"]: doc for doc in entries}
    if panel is not None:
        config = {"threads": 1, "memory_limit": "512MB", "autoinstall_known_extensions": False,
                  "autoload_known_extensions": False}
        with duckdb.connect(":memory:", config=config) as db:
            # Keep *all* sections for a selected accession, including conflicting metadata.
            db.read_parquet(market_us._source(panel)).create_view("docs")
            rows = db.execute("""
                SELECT accession_no, cik, ticker, company_name, form_type, filing_date,
                       period_end, filing_url, section_order, section_title, section_content
                FROM docs WHERE accession_no IN (
                    SELECT accession_no FROM docs WHERE filing_date BETWEEN ? AND ? AND cik=? AND ticker=?
                ) ORDER BY accession_no, section_order
            """, [start, end, issuer_id, symbol]).fetchall()
        for acc, group in groupby(rows, key=lambda row: row[0]):
            text = _submission(list(group), symbol, issuer_id, first, last)
            if not text:
                continue
            report = reports.get(acc)
            if report:
                if any(report[k] != text[k] for k in ("issuer_id", "symbol", "form", "filed")):
                    report["text_status"] = "docs_metadata_conflict"
                    continue
                if any(f["current_period"] and f["period_end"] != text["period_end"]
                       for f in report["facts"]):
                    report["text_status"] = "docs_period_conflict"
                    for fact in report["facts"]:
                        fact["current_period"] = False
                        fact.pop("period_basis", None)
                    continue
                text["facts"] = report["facts"]
            reports[acc] = text
    if not reports:
        raise ValueError("no_verified_docs_or_facts")
    return sorted(reports.values(), key=lambda doc: (doc["filed"], doc["accession"]))
