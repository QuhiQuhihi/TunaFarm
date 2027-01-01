"""Join local DartLab EDGAR panels to dated Company Facts rows by accession.

The caller verifies the archive revision, SHA-256 and listing-to-CIK mapping.
The panel has no filing date or CIK. Its ticker alone never identifies a filing.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from functools import lru_cache
import math
from pathlib import Path
import re

from tuna_farm.theme_financials import _CONCEPTS, _FORMS, _period


_METRICS = {
    "us-gaap": {
        **_CONCEPTS["us-gaap"],
        "Assets": "assets",
        "NetCashProvidedByUsedInOperatingActivities": "operating_cash_flow",
        "PaymentsToAcquirePropertyPlantAndEquipment": "ppe_cash_paid",
    },
    "ifrs-full": {
        **_CONCEPTS["ifrs-full"],
        "Assets": "assets",
        "CashFlowsFromUsedInOperatingActivities": "operating_cash_flow",
        "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities": "ppe_cash_paid",
    },
}
_TAGS = sorted({key for concepts in _METRICS.values() for key in concepts})
_ALLOWED = sorted(_FORMS | {form + "/A" for form in _FORMS})
_ACCESSION = re.compile(r"[0-9]{10}-[0-9]{2}-[0-9]{6}")
_MONTHS = "January February March April May June July August September October November December".split()


def _source(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("missing_or_linked_parquet")
    # A wildcard is meaningful to read_parquet even with parameter binding.
    resolved = str(path.resolve())
    if any(c in resolved for c in "*?[]"):
        raise ValueError("invalid_parquet_path")
    return resolved


def _fact(namespace, tag, unit, value, start, end, filed):
    metric = _METRICS.get(namespace, {}).get(tag)
    if not metric or end is None or end > filed or not isinstance(unit, str):
        return None
    pattern = r"[A-Z]{3}/shares" if metric.startswith("eps_") else r"[A-Z]{3}"
    if not re.fullmatch(pattern, unit) or value is None or not math.isfinite(value):
        return None
    # The public Parquet archive uses DOUBLE, not the source XBRL decimal.
    if abs(value) >= 2**53:
        return None
    if metric == "assets":
        if start is not None or value < 0:
            return None
        start, kind = end, "instant"
    else:
        if start is None or start >= end:
            return None
        kind = _period((end - start).days + 1)
    return dict(metric=metric, concept=tag, taxonomy=namespace, unit=unit,
                value=int(value) if value == int(value) else format(Decimal(str(value)), "f"),
                period_start=start.isoformat(),
                period_end=end.isoformat(), period_kind=kind, current_period=False)


@lru_cache(maxsize=256)
def _end_pattern(duration, end):
    # Months in SEC text are in English regardless of the host's locale.
    span = (r"(?:fiscal\s+)?year|twelve\s+months|each\s+of\s+the\s+three\s+years\s+in\s+the\s+period"
            if duration == "annual"
            else r"(?:fiscal\s+)?quarter|(?:three|six|nine)\s+months")
    return re.compile(rf"\b(?:{span})\s+ended\s+{_MONTHS[end.month - 1]}\s+0?{end.day},?\s+{end.year}\b", re.I)


def _period_evidence(record, duration, end, period):
    quarter = (end.month - 1) // 3 + 1
    if not period or period == f"{end.year}Q{quarter}":
        return "latest_matching_balance_and_income_dates"
    # A 52/53-week calendar can close in the first month of the next calendar
    # quarter. Require a matching period-end statement in this very accession.
    preceding = f"{end.year - 1}Q4" if quarter == 1 else f"{end.year}Q{quarter - 1}"
    if end.month % 3 != 1 or period != preceding:
        return None
    pattern = _end_pattern(duration, end)
    if any(pattern.search(section["text"]) for section in record["sections"]):
        return "matching_balance_income_and_explicit_narrative_end"
    return None


def _mark_current(record, period):
    """Require same-basis balance sheet and P&L evidence, never max(end) alone.

    EDGAR Company Facts extracts lack reportDate. A general 8-K, for instance,
    can reprint several older financial statements without reporting a new period.
    """
    form = record["form"].removesuffix("/A")
    if form not in ("10-K", "10-Q", "20-F", "40-F"):
        return
    duration = "quarter" if form == "10-Q" else "annual"
    by_basis = defaultdict(list)
    for item in record["facts"]:
        by_basis[item["taxonomy"], item["unit"].split("/")[0]].append(item)
    for facts in by_basis.values():
        assets = [f["period_end"] for f in facts if f["metric"] == "assets"]
        income = [f["period_end"] for f in facts if f["period_kind"] == duration
                  and f["metric"] in ("net_income", "revenue", "operating_income")]
        if not assets or not income or max(assets) != max(income):
            continue
        end = date.fromisoformat(max(assets))
        evidence = _period_evidence(record, duration, end, period)
        if not evidence:
            continue
        for item in facts:
            item["current_period"] = item["period_end"] == end.isoformat() and item["period_kind"] != "other"
            if item["current_period"]:
                item["period_basis"] = evidence


def _finance(db, symbol, cik, path, start, end):
    db.read_parquet(_source(path)).create_view("finance")
    if db.execute("SELECT 1 FROM finance WHERE cik IS DISTINCT FROM ? LIMIT 1", [cik]).fetchone():
        raise ValueError("issuer_id_mismatch")
    ids = db.execute("""
        SELECT DISTINCT accn, form, CAST(filed AS DATE) AS filed, entityName
        FROM finance WHERE filed BETWEEN ? AND ? AND form IN (SELECT unnest(?))
        ORDER BY filed, accn
    """, [start, end, _ALLOWED]).fetchall()
    result = {}
    for acc, form, filed, name in ids:
        if not _ACCESSION.fullmatch(acc or "") or acc in result:
            raise ValueError("invalid_or_conflicting_accession")
        link = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{acc}-index.html"
        result[acc] = dict(accession=acc, issuer_id=cik, symbol=symbol, name=name or "",
                           form=form, filed=filed.isoformat(), source_url=link, sections=[], facts=[],
                           text_status="missing_panel")
    if not result:
        raise ValueError("no_verified_accessions")
    rows = db.execute("""
        SELECT DISTINCT accn, namespace, tag, unit, val,
            CAST(start AS DATE) AS start, CAST("end" AS DATE) AS "end", CAST(filed AS DATE) AS filed
        FROM finance WHERE filed BETWEEN ? AND ? AND form IN (SELECT unnest(?))
        AND tag IN (SELECT unnest(?))
        ORDER BY accn, "end", start, namespace, tag, unit, val
    """, [start, end, _ALLOWED, _TAGS]).fetchall()
    for acc, *args in rows:
        fact = _fact(*args)
        if fact is not None:
            result[acc]["facts"].append(fact)
    return result


def _narratives(db, path, records):
    """Tables are deliberately excluded. Reject the whole text on identity or order conflicts."""
    rows = db.execute("""
        SELECT rceptNo, corp, chapter, blockOrder, sectionLeaf, contentRaw, period
        FROM read_parquet(?) WHERE leafType = 'text' AND rceptNo IN (SELECT unnest(?))
    """, [_source(path), list(records)]).fetchall()
    grouped = defaultdict(list)
    for acc, *row in rows:
        grouped[acc].append(row)
    for acc, doc in records.items():
        doc["text_status"] = "missing_accession"
        previous, last, parts = -1, None, []
        for corp, form, number, title, text, period in sorted(grouped[acc], key=lambda r: r[2] or 0):
            if (corp != doc["symbol"] or form != doc["form"] or not isinstance(number, int)
                    or number <= previous or not isinstance(text, str)
                    or (previous >= 0 and last != period)):
                doc["text_status"] = "panel_identity_or_order"
                break
            previous, last = number, period
            if not text.strip() or re.search(r"<(?:table|script|style)\b", text, re.I):
                continue
            label = (title or form).strip() or form
            if not parts or parts[-1]["title"] != label:
                parts.append({"title": label, "text": []})
            parts[-1]["text"].append(text)
        else:
            if parts:
                doc["sections"] = [{"title": part["title"], "text": "\n".join(part["text"])} for part in parts]
                doc["panel_period"] = last
                doc["text_status"] = "matched"


def read(symbol: str, issuer_id: str, finance: Path | None, panel: Path | None,
         start: str, end: str) -> list[dict]:
    import duckdb

    if not re.fullmatch(r"[0-9]{10}", issuer_id) or not int(issuer_id):
        raise ValueError("invalid_cik")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._$/-]{0,29}", symbol):
        raise ValueError("invalid_symbol")
    if finance is None:
        raise ValueError("missing_finance")
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if first > last:
        raise ValueError("invalid_filing_interval")
    config = {"threads": 1, "memory_limit": "768MB", "autoinstall_known_extensions": False,
              "autoload_known_extensions": False}
    with duckdb.connect(":memory:", config=config) as db:
        docs = _finance(db, symbol, issuer_id, finance, first, last)
        if panel is not None:
            try:
                _narratives(db, panel, docs)
            except duckdb.Error as exc:
                # A missing column or a large unsupported panel does not invalidate financial rows.
                for doc in docs.values():
                    doc["text_status"] = "panel_" + type(exc).__name__
    result = []
    for doc in docs.values():
        if doc["facts"] or doc["sections"]:
            _mark_current(doc, doc.get("panel_period"))
            result.append(doc)
    if not result:
        raise ValueError("no_supported_facts_or_sections")
    return result
