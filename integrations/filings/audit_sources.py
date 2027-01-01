"""Verify DART audit-report receipts against the pinned public DartLab day files."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import date
import gzip
from hashlib import file_digest, sha256
from html import unescape
import json
from pathlib import Path
import re
from urllib.error import HTTPError

import duckdb
import market_job
import market_source as source
import notice_check
import us


def _verify(path, spec):
    if path.is_symlink() or path.stat().st_size != spec["size"]:
        raise ValueError("공개 사본 크기 확인 필요")
    with path.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != spec["sha"]:
            raise ValueError("공개 사본 지문 불일치")


def _select(plan, catalog):
    """Keep only unique issuer and listing pairs, preserving actual catalog dates."""
    allowed = defaultdict(list)
    for job in plan["jobs"]:
        if (job["country"] == "kr" and re.fullmatch(r"[0-9]{8}", job["issuer_id"])
                and job["id"] == "kr-" + job["issuer_id"]):
            allowed[job["issuer_id"], job["symbol"]].append(job["id"])
    dates = [date.fromisoformat(plan[k]).strftime("%Y%m%d") for k in ("start", "end")]
    with duckdb.connect(config={"threads": 2}) as db:
        rows = db.execute("""
            SELECT rceptNo,corpCode,stockCode,date,trim(reportName),companyName
            FROM read_parquet(?) WHERE NOT deleted AND date BETWEEN ? AND ?
            AND contains(reportName, '감사보고서') ORDER BY date, rceptNo
        """, [str(catalog), *dates]).fetchall()
    counts = Counter(r[0] for r in rows)
    days, skipped = defaultdict(dict), Counter()
    for acc, issuer, symbol, day, title, name in rows:
        jobs = allowed[issuer, symbol]
        if len(jobs) != 1:
            skipped["issuer_mismatch"] += 1
        elif counts[acc] != 1 or not re.fullmatch(r"[0-9]{14}", acc or ""):
            skipped["invalid_or_duplicate_receipt"] += 1
        elif not name or not name.strip() or not re.fullmatch(r"[0-9]{8}", day):
            skipped["incomplete_catalog"] += 1
        else:
            days[day][acc] = (jobs[0], dict(accession=acc, issuer_id=issuer, symbol=symbol,
                                            filed=date.fromisoformat(day).isoformat(),
                                            name=name.strip(), form=title))
    return days, skipped


def _fetch(rev, files, days):
    """One bounded transfer per selected day, using the shared mirror stop policy."""
    specs = {day: files.get(f"dart/allFilings/{day}.parquet") for day in days}
    fetch = source.Fetch(rev)
    status = Counter()
    stop = None

    def transfer(spec):
        if fetch.stop.is_set():
            return "stopped"
        try:
            path = fetch.retrieve("reference", spec)
            _verify(path, spec)
            return "ok"
        except HTTPError as exc:
            fetch.stop.set()
            return "HTTP_" + str(exc.code)
        except (RuntimeError, ValueError, OSError) as exc:
            fetch.stop.set()
            return fetch.reason or type(exc).__name__

    with ThreadPoolExecutor(max_workers=8) as pool:
        ready = [pool.submit(transfer, spec) for spec in specs.values() if spec]
        for done in as_completed(ready):
            state = done.result()
            status[state] += 1
            if state not in ("ok", "stopped") and (not stop or state.startswith("HTTP_")):
                stop = state
            if sum(status.values()) % 30 == 0 and not stop:
                print("audit days", dict(status), flush=True)
    if stop:
        raise RuntimeError("감사보고서 원본 수집 중단 " + stop)
    return specs


def _prepare(plan):
    rev, files = source.catalog(plan["rev"])
    spec = files[notice_check.CATALOG]
    path = source.target("reference", spec)
    _verify(path, spec)
    days, skipped = _select(plan, path)
    print("audit catalog", len(days), sum(map(len, days.values())), dict(skipped), flush=True)
    return days, skipped, _fetch(rev, files, days)


def _kind(title):
    if re.fullmatch(r"(?:\[[^]]+\])*(?:연결)?감사보고서\s*\([0-9]{4}\.[0-9]{2}\)", title):
        return "report"
    return "notice" if "감사보고서제출" in title else "other"


def _direct_html(folder, digest, encoding):
    if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError("DART 사본 지문 확인 필요")
    path = folder / ("dart-" + digest + ".html")
    if path.is_symlink() or not path.is_file():
        raise ValueError("DART 사본 경로 확인 필요")
    raw = path.read_bytes()
    if us.digest(raw) != digest:
        raise ValueError("DART 사본 지문 불일치")
    return raw.decode(encoding)


def _compact(text):
    return "".join(unescape(text).split())


def _title(html):
    # The DART page also contains JavaScript for a separate image-viewer window.
    # Its embedded <title> does not describe this document.
    contents = re.sub(r"<script\b[^>]*>.*?</script>", "", html, flags=re.I | re.S)
    head = re.search(r"<head\b[^>]*>(.*?)</head>", contents, re.I | re.S)
    if not head:
        return None
    titles = re.findall(r"<title>\s*([^<]+?)\s*</title>", head[1], re.I)
    return _compact(titles[0]) if len(titles) == 1 else None


def _direct(doc, legal_name):
    """Bind a verified local DART viewer page to its public index and receipt."""
    acc = doc["accession"]
    folder = source.ROOT / "reference"
    manifest = folder / ("dart-" + acc + ".json")
    if not manifest.is_file():
        return None, "error"
    try:
        if manifest.is_symlink() or not legal_name:
            return None, "direct_conflict"
        meta = json.loads(manifest.read_bytes())
        dcm = meta["dcmNo"]
        if meta["accession"] != acc or not re.fullmatch(r"[0-9]{1,16}", dcm):
            return None, "direct_conflict"
        main = _direct_html(folder, meta["main_sha"], "utf-8")
        body = _direct_html(folder, meta["body_sha"], "cp949")
    except (KeyError, TypeError, OSError, ValueError):
        return None, "direct_conflict"
    issuers = re.findall(r"""\bonclick\s*=\s*"\s*openCorpInfoNew\(\s*'([0-9]{8})'\s*,""", main)
    views = re.findall(r'viewDoc\(\s*"([0-9]{14})"\s*,\s*"([0-9]+)"\s*,\s*"([0-9]+)"\s*,'
                       r'\s*"([0-9]+)"\s*,\s*"([0-9]+)"\s*,\s*"([A-Z]+)"\s*,\s*""\s*\)', main)
    day = doc["filed"].replace("-", ".")
    form = doc["form"]
    if (set(issuers) != {doc["issuer_id"]} or views != [(acc, dcm, "0", "0", "0", "HTML")]
            or _title(main) != _compact(f"{legal_name}/{form}/{day}")
            or _title(body) != _compact(f"{doc['name']}/{form}/({day}){form}")
            or not all(term in _compact(body) for term in ("감사의견", "재무제표"))):
        return None, "direct_conflict"
    return dict(doc, raw=body, sha256=meta["body_sha"], main_sha=meta["main_sha"], dcmNo=dcm,
                source_path=f"dart/direct/{acc}.html",
                source_url=f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={acc}"), "ok"


def _match(expected, rows, spec):
    """Return one verified document or a non-sensitive rejection code per receipt."""
    matches = defaultdict(list)
    for row in rows:
        matches[row[0]].append(row)
    for acc, (job, doc) in expected.items():
        found = matches[acc]
        if len(found) != 1:
            yield acc, job, None, "missing_receipt" if not found else "duplicate_receipt"
            continue
        _, issuer, symbol, day, title, status, raw = found[0]
        if (issuer, symbol, day, (title or "").strip()) != (
                doc["issuer_id"], doc["symbol"], doc["filed"].replace("-", ""), doc["form"]):
            yield acc, job, None, "metadata_conflict"
        elif status != "ok":
            yield acc, job, None, status if status in ("error", "no_body") else "unverified_status"
        elif not isinstance(raw, str) or not raw.strip():
            yield acc, job, None, "empty_body"
        else:
            yield acc, job, dict(doc, raw=raw, sha256=spec["sha"], source_path=spec["path"],
                                 source_url=f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={acc}"), "ok"


def _extract(db, path, expected):
    return db.execute("""
        SELECT rcept_no, corp_code, stock_code, rcept_dt, report_nm, fetch_status, content_raw
        FROM read_parquet(?) WHERE rcept_no IN (SELECT unnest(?))
    """, [str(path), list(expected)]).fetchall()


def _save(folder, grouped):
    folder.mkdir(parents=True, exist_ok=True)
    paths = {}
    for job, pieces in sorted(grouped.items()):
        data = b"[" + b",".join(gzip.decompress(item) for item in pieces) + b"]"
        path = folder / (job + ".json.gz")
        if path.is_symlink():
            raise ValueError("감사보고서 보관 경로 확인 필요")
        if path.is_file():
            if gzip.decompress(path.read_bytes()) != data:
                raise ValueError("기존 감사보고서 사본과 내용 불일치")
        else:
            us.save(path, gzip.compress(data, compresslevel=3, mtime=0))
        paths[job] = path
    return paths


@contextmanager
def _exclusive():
    """This source cache is independent of the database writer's job.lock."""
    import msvcrt
    with (source.ROOT / "audit-sources.lock").open("a+b") as handle:
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def run(plan) -> dict[str, Path]:
    """Download verified public copies, then save only matched, nonempty bodies."""
    with _exclusive():
        days, skipped, specs = _prepare(plan)
        grouped = defaultdict(list)
        rejected = defaultdict(list)
        totals, by_kind = Counter(), defaultdict(Counter)
        names = {j["id"]: j.get("name") for j in plan["jobs"] if j["country"] == "kr"}
        direct = []
        content = sha256()
        different_dates = 0
        # A single 2024-05-31 content_raw row group expands to over 1 GB.
        # Decode one day at a time without building parallel copies.
        with duckdb.connect(config={"threads": 1, "memory_limit": "3GB",
                                    "preserve_insertion_order": False}) as db:
            for pos, (day, expected) in enumerate(sorted(days.items()), 1):
                spec = specs[day]
                rows = _extract(db, source.target("reference", spec), expected) if spec else []
                for acc, job, doc, status in _match(expected, rows, spec):
                    if not spec:
                        status = "missing_day"
                    elif status == "error":
                        doc, status = _direct(expected[acc][1], names[job])
                        if doc:
                            direct.append(acc)
                    totals[status] += 1
                    by_kind[_kind(expected[acc][1]["form"])][status] += 1
                    if doc is None:
                        rejected[status].append(acc)
                        continue
                    # A receipt prefix can precede publication. Use the matching
                    # rcept_dt and catalog date, never the prefix as a timestamp.
                    different_dates += acc[:8] != day
                    encoded = us.encode(doc)
                    content.update(sha256(encoded).digest())
                    grouped[job].append(gzip.compress(encoded, compresslevel=1, mtime=0))
                if pos % 100 == 0:
                    print("audit days checked", pos, dict(totals), flush=True)
        # Local DART recoveries may be added without changing the mirror revision.
        # The digest includes the full ordered documents and their provenance.
        folder = source.ROOT / "audit-sources" / plan["rev"] / (
            plan["start"] + "_" + plan["end"] + "_" + content.hexdigest())
        paths = _save(folder, grouped)
        summary = dict(rev=plan["rev"], start=plan["start"], end=plan["end"], checked_at=source.now(),
                       days=len(days), catalog_skipped=skipped, jobs=len(paths), results=totals,
                       by_kind=by_kind, differing_receipt_dates=different_dates,
                       direct_receipts=direct, content_sha256=content.hexdigest(), cache=folder.name)
        source.save(source.ROOT / "audit-sources.json", dict(summary, rejected=rejected))
        print("audit sources", len(paths), dict(totals), flush=True)
        return paths


if __name__ == "__main__":
    run(market_job.read("plan.json"))
