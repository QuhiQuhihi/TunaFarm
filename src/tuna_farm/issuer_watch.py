"""Investigate gaps in public structured facts and publish a separate read-only evidence set."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from http.client import HTTPException
from pathlib import Path

from . import issuer_metrics as metrics
from . import issuer_search as search
from .idea_inbox import _private_path
from .issuer_metrics import ISSUERS, LABELS
from .theme_universe import archive, read, save

CUTOFF = "2026-10-13"
_GROUP = {"T01": ("MOD", "AAON", "VRT"), "T02": ("NICE", "PATH", "SNOW", "CRM", "NOW")}
_TERMS = {
    "backlog": "backlog",
    "arr": "AI ARR",
    "agentforce": "Agentforce ARR",
    "nrr": "net revenue retention",
    "dc": "Data Centers",
}
_FAILURES = (
    ValueError,
    OSError,
    HTTPException,
    KeyError,
    IndexError,
    TypeError,
    ArithmeticError,
)


def _pdf_failures():
    try:
        from pypdf.errors import PyPdfError
    except ImportError:
        return (*_FAILURES, ImportError)
    return (*_FAILURES, PyPdfError)


def _local(folder, symbol):
    """No query DB dependency. The original XBRL archive is optional corroboration."""
    from .theme_feeds import _facts

    for name in ("us_financials", "us_supplement"):
        path = folder / name
        if not (path / "manifest.json").is_file():
            continue
        item = read(path / "manifest.json")["issuers"].get(symbol)
        if item and item.get("path"):
            if item["cik"] != ISSUERS[symbol][0]:
                raise ValueError("발행사 식별자 불일치")
            rows = [
                r
                for r in _facts(path, item)
                if r["period_kind"] == "quarter" and r["unit"] == "USD"
            ]
            if rows:
                return rows
    return []


def _check(web, symbol, row, candidate, *, report=None):
    phrase = candidate["phrase"] if candidate else _TERMS[row["metric"]]
    ref, hits = web.search(symbol, row["filed"], phrase, report=report)
    row.update(search=ref, matches=len(hits))
    if not candidate:
        row["status"] = "missing"
    elif len(hits) != 1:
        row["status"] = "unconfirmed"
    else:
        row.update(status="ok", measure=candidate, filing=hits[0])


def _release(web, symbol, url, local):
    source, body = web.get(symbol, url)
    text = metrics.plain(body)
    end, filed = metrics.dates(symbol, text, date.today())
    row = {
        "source": source,
        "end": end,
        "filed": filed,
        "status": "pending",
        "metric": ISSUERS[symbol][4],
    }
    candidate = metrics.extract(symbol, text, end)
    if symbol == "MOD" and candidate:
        sales = {
            Decimal(str(r["value"]))
            for r in local
            if r["end"] == end
            and r["metric"] == "revenue"
            and r["filed"] >= filed
            and r["filed"] < (CUTOFF if filed < CUTOFF else "9999-12-31")
        }
        if sales and sales != {Decimal(candidate["inputs"][-1]) * 1_000_000}:
            row["status"] = "conflict"
            return row
        row["checked_total"] = bool(sales)
    try:
        _check(web, symbol, row, candidate)
    except _FAILURES:
        row["status"] = "search_error"
    if symbol == "NICE" and row["status"] == "ok":
        try:
            listing, catalog = web.get(symbol, search.SLIDES)
            pdf, raw = web.get(symbol, search.presentation(catalog, end))
            row["slides"] = {"catalog": listing, "source": pdf, "page": 7}
            row["cloud"] = metrics.slide_from_pdf(raw, end, candidate["value"])
        except ValueError:
            # A mismatched presentation may conflict with the earnings release.
            if "slides" in row:
                row["status"] = "conflict"
            row["slide_error"] = True
        except _pdf_failures():
            row["slide_error"] = True
    return row


def _precision(web, row, url):
    if row.get("status") != "ok" or row["measure"]["unit"] != "bn":
        return
    source, raw = web.get("AAON", url)
    candidate, page = metrics.aaon_original(raw, row["end"], row["measure"]["value"])
    detail = {"source": source, "page": page, "filed": row["filed"], "end": row["end"]}
    _check(web, "AAON", detail, candidate, report="10-Q")
    if detail["status"] == "ok":
        row["precise"] = detail


def _corrections(web, rows):
    for later in rows:
        if later["status"] != "ok":
            continue
        text = metrics.plain(search.original(web.root, later["source"]["sha256"]))
        if "restat" not in text.lower():
            continue
        for prior in rows:
            if prior["end"] >= later["end"] or prior["filed"] >= later["filed"]:
                continue
            candidate = metrics.amended_backlog(text, prior["end"], later["end"])
            if candidate:
                item = {
                    "source": later["source"],
                    "filed": later["filed"],
                    "end": prior["end"],
                }
                _check(web, "AAON", item, candidate, report="10-Q/A")
                if item["status"] == "ok":
                    prior["amendment"] = item
                else:
                    prior["revision_check"] = True


def _leads(root, symbol):
    path = root / "discovery" / (symbol + ".json")
    return read(path) if path.exists() else {"urls": [], "checked": ""}


def public_candidate(root, symbol, url):
    if symbol not in ISSUERS or not search.secure_link(symbol, url):
        raise ValueError("지원하는 기업 원문만 등록할 수 있습니다.")
    record = _leads(root, symbol)
    record["urls"] = list(dict.fromkeys([url, *record["urls"]]))[:12]
    record["checked"] = search.now()
    archive(root / "leads", record)
    save(root / "discovery" / (symbol + ".json"), record)


def _investigate(web, symbol):
    result = {"rows": [], "issues": [], "symbol": symbol}
    try:
        local = _local(web.root.parent, symbol)
    except FileNotFoundError:
        local = []
    except _FAILURES:
        local = []
        result["issues"].append("로컬 공시 무결성 확인 필요")
    result["local"] = "unstructured" if local else "absent"
    result["expected"] = max(
        (r["end"] for r in local if r["metric"] == "revenue"), default=""
    )
    result["before"] = max(
        (r["end"] for r in local if r["metric"] == "revenue" and r["filed"] < CUTOFF),
        default="",
    )
    leads = _leads(web.root, symbol)
    urls = [u for u in leads["urls"] if search.release_url(symbol, u)]
    try:
        ref, body = web.get(symbol, search.index_url(symbol))
        result["index"] = ref
        found = search.discover(symbol, body)
        result["found"] = len(found)
        if not found:
            result["issues"].append("실적 목록에서 원문 미확인")
        urls.extend(found[: 4 if symbol == "VRT" else 2])
    except _FAILURES:
        result["issues"].append("기업 발표 목록 조회 실패")
    # Preserve the point-in-time source when a new quarter replaces it in the index.
    path = web.root / "history" / (symbol + ".json")
    if path.is_file():
        urls.extend(u for u in read(path) if search.release_url(symbol, u))
    result["latest_failed"] = not result.get("found")
    for url in dict.fromkeys(urls):
        try:
            row = _release(web, symbol, url, local)
            row["discovered"] = url in leads["urls"]
            result["rows"].append(row)
        except _FAILURES as exc:
            if result.get("found") and url == found[0]:
                result["latest_failed"] = True
            result["issues"].append(
                "원문 조회 또는 형식 대조 실패 · " + type(exc).__name__
            )
    rows = result["rows"]
    rows.sort(key=lambda r: (r["end"], r["filed"]), reverse=True)
    # A separately found release can replace a broken index when a dated quarter
    # independently identifies the period. History alone cannot establish recency.
    if (
        result["latest_failed"]
        and result["expected"]
        and any(
            r["discovered"] and r["status"] == "ok" and r["end"] >= result["expected"]
            for r in rows
        )
    ):
        result["latest_failed"] = False
    for url in leads["urls"]:
        if url.startswith("https://www.sec.gov/") and search.secure_link(symbol, url):
            for row in rows:
                if row["status"] != "ok":
                    try:
                        found = web.filing(
                            symbol, url, row["end"], _TERMS[row["metric"]]
                        )
                        if found:
                            row["followup"] = {**found, "checked": leads["checked"]}
                            break
                    except _FAILURES:
                        result["issues"].append("추가 공시 대조 실패")
                        break
    if symbol == "AAON":
        for url in leads["urls"]:
            if search.quarterly_pdf(symbol, url):
                for row in rows:
                    day = date.fromisoformat(row["end"])
                    if f"/{day.year}/q{day.month // 3}/" in url:
                        try:
                            _precision(web, row, url)
                        except _pdf_failures():
                            row["precision_error"] = True
        try:
            _corrections(web, rows)
        except _FAILURES:
            result["issues"].append("정정 내역 재대조 필요")
    if rows:
        save(
            path,
            [
                r["source"]["url"]
                for r in rows
                if r["filed"] < CUTOFF
                or r["discovered"]
                or r.get("amendment")
                or any(a.get("amendment", {}).get("filed") == r["filed"] for a in rows)
            ][:8],
        )
    return result


def picked(item, *, before=False):
    rows = [r for r in item["rows"] if not before or r["filed"] < CUTOFF]
    if not rows:
        return None
    end = max(r["end"] for r in rows)
    if (
        not before
        and (item.get("latest_failed") or item.get("expected", "") > end)
        or before
        and item.get("before", "") > end
    ):
        return None
    group = [r for r in rows if r["end"] == end]
    good = [r for r in group if r["status"] == "ok"]
    if (
        any(r["status"] == "conflict" for r in group)
        or len(
            {
                (r["measure"]["value"], r["measure"]["unit"], r["measure"]["op"])
                for r in good
            }
        )
        > 1
    ):
        return {**group[0], "status": "conflict"}
    return (good or group)[0]


def refresh(folder):
    """An unavailable issuer does not suppress the other searches."""
    root = _private_path(Path(folder) / "web-evidence" / "run.json").parent
    web = search.Web(root)

    def investigate(s):
        try:
            return s, _investigate(web, s)
        except _FAILURES as exc:
            return s, {
                "rows": [],
                "symbol": s,
                "issues": ["조사 보류 · " + type(exc).__name__],
            }

    started = search.now()
    with ThreadPoolExecutor(max_workers=8) as pool:
        items = dict(pool.map(investigate, ISSUERS))
    doc = {
        "items": items,
        "started": started,
        "updated": search.now(),
        "cutoff": CUTOFF,
    }
    doc["state"] = (
        "ok"
        if all(
            not item["issues"]
            and picked(item)
            and all(
                r["status"] in {"ok", "missing"}
                and not r.get("slide_error")
                and not r.get("precision_error")
                and not r.get("revision_check")
                for r in item["rows"]
            )
            for item in items.values()
        )
        else "partial"
    )
    version = archive(root / "versions", doc)
    save(
        root / "run.json",
        {"version": version, "state": doc["state"], "updated": doc["updated"]},
    )
    if any(i["rows"] for i in items.values()):
        save(root / "published.json", {"version": version})
    return doc


def published(root):
    pointer = root / "published.json"
    if not pointer.is_file():
        return None
    key = read(pointer)["version"]
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("조사본 식별자 오류")
    raw = _private_path(root / "versions" / (key + ".json")).read_bytes()
    if search.digest(raw) != key:
        raise ValueError("조사본 무결성 확인 필요")
    result = json.loads(raw)
    result["stale"] = read(root / "run.json")["version"] != key or date.fromisoformat(
        result["updated"][:10]
    ) < date.today() - timedelta(days=2)
    return result


def gaps(root):
    """Export only fixed public search topics and public reporting dates."""
    data = published(root)
    for symbol, (_, _, _, _, key) in ISSUERS.items():
        item = data["items"].get(symbol) if data else None
        row = picked(item) if item else None
        if (
            not row
            or row["status"] != "ok"
            or data["stale"]
            or item["issues"]
            or row.get("slide_error")
            or (
                symbol == "AAON"
                and not (picked(item, before=True) or {}).get("precise")
            )
        ):
            yield (
                symbol,
                LABELS[key],
                date.fromisoformat(row["end"]).isoformat() if row else "-",
            )
