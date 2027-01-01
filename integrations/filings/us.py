"""Collect selected SEC narratives from attributed DartLab extracts.

Archive the public issuer Parquet or the issuer's own inline XBRL document.
Match each against the financial feed and the archived EDGAR submission.
"""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
from tempfile import NamedTemporaryFile
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree


REPO = "eddmpython/dartlab-data"
REV = "2211e76554321382a3bb4239827f2f56a9d00170"
BASE = "https://huggingface.co/datasets/" + REPO + "/resolve/" + REV
LIMIT = 64 * 1024**2
AGENT = "Tuna Farm (public DartLab research)"
SEC = "https://www.sec.gov/Archives/edgar/data/"
PATTERN = re.compile(r"[A-Z][A-Z0-9.-]{0,12}")
SHA = re.compile("[a-f0-9]{64}")
# Public IR mirrors store each document at /<accession>/<primaryDocument>.
APLD = "https://ir.applieddigital.com/sec-filings/all-sec-filings/content/"
IR_FILES = {
    "0001144879-26-000030": ("apld-20260228.htm", "0517368db037bfc79eb2651b1475f0748d5f94fcc24cd66d421d59a32addba08"),
    "0001144879-26-000048": ("apld-20260531.htm", "d9db165af50a9eab28e9681d8cacfeb20ce7d027a7fb46da1ecbed654ca84e25"),
    "0001144879-26-000059": ("apld-20260831.htm", "13de68ee1d34a5e8ababd5a28bdbdb9a6b5a6e1486988adf3804a7f522b7bd40"),
}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def unpack(path, expected):
    if path.is_symlink() or not SHA.fullmatch(expected):
        raise ValueError("보관 경로 확인 필요")
    with gzip.GzipFile(fileobj=io.BytesIO(path.read_bytes())) as f:
        body = f.read(LIMIT + 1)
    if len(body) > LIMIT or digest(body) != expected:
        raise ValueError("보관본 해시 불일치")
    return body


def targets(feeds):
    """Bind each eligible financial accession to the issuer's SEC submission."""
    feed = feeds / "us_financials"
    manifest = json.loads((feed / "manifest.json").read_bytes())["issuers"]
    with closing(sqlite3.connect((feeds / "current.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        rows = db.execute("""SELECT DISTINCT symbol,issuer_id,accession,filed
             FROM fact WHERE source IN ('SEC XBRL','SEC 6-K')
             AND filed BETWEEN '2022-01-03' AND '2026-12-24' ORDER BY symbol,accession""").fetchall()
    groups = defaultdict(dict)
    for symbol, cik, acc, filed in rows:
        if not (PATTERN.fullmatch(symbol) and re.fullmatch(r"[0-9]{10}", cik)
                and re.fullmatch(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", acc)
                and manifest[symbol]["cik"] == cik):
            raise ValueError("공시 식별자 확인 필요")
        groups[symbol][acc] = dict(accession=acc, issuer_id=cik, symbol=symbol, filed=filed)
    if not rows or sum(map(len, groups.values())) != len(rows) or len({r[2] for r in rows}) != len(rows):
        raise ValueError("재무제표 접수번호 누락 또는 충돌")
    for symbol, documents in groups.items():
        company = manifest[symbol]
        cik = company["cik"]
        for src in company["sources"]:
            if not re.fullmatch(rf"https://data\.sec\.gov/submissions/CIK{cik}(-submissions-[0-9]+)?\.json",
                                src["source_url"]):
                continue
            key = src["sha256"]
            data = json.loads(unpack(feed / "raw" / (key + ".json.gz"), key))
            if "filings" in data and data["cik"] != cik:
                raise ValueError("SEC 기업 불일치")
            filings = data.get("filings", {}).get("recent", data)
            for acc, form, filed, name in zip(*(filings[k] for k in (
                    "accessionNumber", "form", "filingDate", "primaryDocument")), strict=True):
                if acc not in documents:
                    continue
                if filed != documents[acc]["filed"] or not re.fullmatch(r"[a-zA-Z0-9_.-]+\.html?", name):
                    raise ValueError("SEC 제출일 또는 문서명 불일치")
                url = f"{SEC}{int(cik)}/{acc.replace('-', '')}/{name}"
                if "form" in documents[acc] and (documents[acc]["form"], documents[acc]["source_url"]) != (form, url):
                    raise ValueError("SEC 제출 이력 충돌")
                documents[acc].update(form=form, source_url=url)
    return groups


def read_rows(folder, body):
    import duckdb

    with NamedTemporaryFile(dir=folder, suffix=".parquet", delete_on_close=False) as tmp:
        tmp.write(body)
        tmp.close()
        config = {"threads": 1, "memory_limit": "256MB", "autoinstall_known_extensions": False,
                  "autoload_known_extensions": False}
        with duckdb.connect(":memory:", config=config) as db:
            return db.execute("""SELECT accession_no, cik, ticker, form_type, filing_date,
                                filing_url, section_order, section_title, section_content
                                FROM read_parquet(?) WHERE filing_date BETWEEN '2022-01-03' AND '2026-12-24'
                                ORDER BY accession_no,section_order""", (tmp.name,)).fetchall()


def match(documents, rows):
    """Reject a whole accession if a section's provenance or sequence conflicts."""
    found, failures = defaultdict(list), {}
    for acc, cik, symbol, form, filed, url, seq, title, body in rows:
        doc = documents.get(acc)
        if not doc or "source_url" not in doc:
            continue
        expected = doc["source_url"]
        padded = expected.replace(SEC + str(int(doc["issuer_id"])) + "/", SEC + doc["issuer_id"] + "/")
        if (cik != doc["issuer_id"] or symbol != doc["symbol"] or form != doc["form"]
                or str(filed) != doc["filed"] or url not in (expected, padded)):
            failures[acc] = "metadata_mismatch"
        elif not isinstance(seq, int) or seq != len(found[acc]):
            failures[acc] = "section_order"
        elif not isinstance(body, str) or not isinstance(title, str) or not title.strip():
            failures[acc] = "invalid_section"
        else:
            found[acc].append({"title": title, "text": body})
    for acc in documents:
        if "source_url" not in documents[acc]:
            failures[acc] = "missing_submission"
        elif not any(r["text"].strip() for r in found[acc]):
            failures.setdefault(acc, "missing_extract")
    return {k: v for k, v in found.items() if k not in failures}, failures


def save(path, data):
    with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as tmp:
        tmp.write(data)
        tmp.close()
        Path(tmp.name).replace(path)


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def write_document(folder, doc, path, sections, **provenance):
    stamp = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
    item = dict(**doc, retrieved_at=stamp, sha256=path.stem, sections=sections, **provenance)
    output = folder / (doc["accession"] + ".json")
    if output.exists():
        if json.loads(output.read_bytes()) != item:
            raise ValueError("같은 접수번호의 보관본 내용이 달라졌습니다.")
    else:
        save(output, encode(item))


def publish(folder, documents, raw_path, body, link):
    if digest(body) != raw_path.stem:
        raise ValueError("공개 사본 지문 불일치")
    rows = read_rows(raw_path.parent, body)
    selected, failures = match(documents, rows)
    for acc, sections in selected.items():
        write_document(folder, documents[acc], raw_path, sections, raw_kind="dartlab_parquet",
                       mirror_url=link, mirror_license="CC BY 4.0",
                       attribution="DartLab (eddmpython), EDGAR sections selected and converted to JSON")
    return failures


def ix_sections(raw, doc):
    """Read visible block text from the verified issuer's inline XBRL."""
    if b"<!ENTITY" in raw:
        raise ValueError("지원하지 않는 XML")
    root = ElementTree.fromstring(raw)
    tags = defaultdict(set)
    for node in root.iter():
        concept = node.get("name", "")
        if concept.startswith("dei:"):
            tags[concept].add(" ".join("".join(node.itertext()).split()))
    if (tags["dei:EntityCentralIndexKey"] != {doc["issuer_id"]}
            or tags["dei:TradingSymbol"] != {doc["symbol"]}
            or tags["dei:DocumentType"] != {doc["form"]}
            or tags["dei:AmendmentFlag"] != {"false"}):
        raise ValueError("기업 제공 공시의 식별자 또는 양식 불일치")
    # The primary document filename in the SEC submission also gives the period.
    (label,) = tags["dei:DocumentPeriodEndDate"]
    period = datetime.strptime(label, "%B %d, %Y").strftime("%Y%m%d")
    if not doc["source_url"].endswith("-" + period + ".htm"):
        raise ValueError("기업 제공 공시의 결산기 불일치")
    sections, lines = [], []
    title = doc["form"]
    for node in root.iter("{http://www.w3.org/1999/xhtml}body"):
        for item in node.iter():
            if item.tag != "{http://www.w3.org/1999/xhtml}div" or item.find(".//{*}div") is not None:
                continue
            text = " ".join("".join(item.itertext()).split())
            if not text or item.find(".//{*}hidden") is not None:
                continue
            if (re.fullmatch(r"Item [0-9]+[A-Z]?\. .{2,185}", text, re.I)
                    and item.find(".//{*}a") is None):
                if lines:
                    sections.append({"title": title, "text": "\n".join(lines)})
                title, lines = text, []
            lines.append(text)
    if not sections:
        raise ValueError("공시 본문 미확인")
    sections.append({"title": title, "text": "\n".join(lines)})
    return sections


def issuer_copy(folder, doc):
    acc = doc["accession"]
    name, sha = IR_FILES[acc]
    url = APLD + acc + "/" + name
    if doc.get("source_url") != f"{SEC}1144879/{acc.replace('-', '')}/{name}":
        raise ValueError("SEC 발행사 또는 문서명 불일치")
    path = folder / "raw" / (sha + ".gz")
    if path.is_file():
        body = unpack(path, sha)
    else:
        time.sleep(1)
        body = get(url)
        if digest(body) != sha:
            raise ValueError("기업 제공 공시의 지문 불일치")
        save(path, gzip.compress(body, mtime=0))
    write_document(folder, doc, path, ix_sections(body, doc), raw_kind="issuer_ixbrl",
                   mirror_url=url, attribution="Applied Digital Corporation, investor relations filing")


class _MirrorRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlsplit(newurl)
        if parsed.scheme != "https" or not (parsed.hostname == "huggingface.co"
                or (parsed.hostname or "").endswith((".hf.co", ".huggingface.co"))):
            raise ValueError("공개 사본 배포 경로 확인 필요")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def get(url):
    req = Request(url, headers={"User-Agent": AGENT})
    with build_opener(_MirrorRedirect()).open(req, timeout=45) as response:
        body = response.read(LIMIT + 1)
        if response.status != 200 or len(body) > LIMIT:
            raise ValueError("공개 사본 응답 확인 필요")
        return body


def catalog(folder, collection="docs"):
    if collection not in ("docs", "panel"):
        raise ValueError("공시 자료 종류 오류")
    prefix = "" if collection == "docs" else "panel-"
    file = folder / "status" / (prefix + REV + ".json.gz")
    if file.exists():
        with gzip.open(file) as reader:
            raw = reader.read(LIMIT + 1)
    else:
        raw = get(f"https://huggingface.co/api/datasets/{REPO}/revision/{REV}?blobs=true")
    doc = json.loads(raw)
    if doc["id"] != REPO or doc["sha"] != REV or doc["cardData"]["license"] != "cc-by-4.0":
        raise ValueError("공개 사본 출처 확인 필요")
    paths = {r["rfilename"]: r["lfs"] for r in doc["siblings"]
             if r["rfilename"].startswith(f"edgar/{collection}/") and "lfs" in r}
    if not file.exists():
        # Only the public EDGAR extract checksums are needed for offline replay.
        selected = dict(id=REPO, sha=REV, cardData={"license": "cc-by-4.0"},
                        siblings=[dict(rfilename=k, lfs=v) for k, v in paths.items()])
        save(file, gzip.compress(encode(selected), mtime=0))
    return paths


def capture(folder, catalog, symbol, collection="docs"):
    name = f"edgar/{collection}/{symbol}.parquet"
    spec = catalog[name]
    key, size = spec["sha256"], spec["size"]
    if not SHA.fullmatch(key) or not 0 < size <= LIMIT:
        raise ValueError("공개 사본 지문 확인 필요")
    path = folder / "raw" / (key + ".gz")
    url = BASE + "/" + name
    if path.exists():
        body = unpack(path, key)
    else:
        time.sleep(.35)
        body = get(url)
        if len(body) != size or digest(body) != key:
            raise ValueError("공개 사본 지문 불일치")
        save(path, gzip.compress(body, compresslevel=2, mtime=0))
    return path, body, url


def run(feeds, folder, *, cache_only=False):
    groups = targets(feeds)
    for name in ("raw", "status"):
        path = folder / name
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        if any(d.is_symlink() or d.is_junction() for d in (folder.parent, folder, path)):
            raise ValueError("공시 저장 경로 확인 필요")
    files = catalog(folder)
    missed, stopped, cached = [], False, 0
    issuer_stopped = False
    for symbol, docs in groups.items():
        if f"edgar/docs/{symbol}.parquet" not in files:
            error = "missing_issuer_extract"
        elif stopped:
            error = "stopped"
        else:
            try:
                data = capture(folder, files, symbol)
            except HTTPError as exc:
                stopped = exc.code in (401, 403, 429)
                error = f"HTTP_{exc.code}"
                exc.close()
            except OSError:
                error = "download_failed"
            else:
                cached += 1
                print(f"{cached}/{len(groups)} issuer extracts verified", flush=True)
                if not cache_only:
                    for acc, reason in publish(folder, docs, *data).items():
                        if reason == "missing_extract" and acc in IR_FILES and not issuer_stopped:
                            try:
                                issuer_copy(folder, docs[acc])
                            except HTTPError as exc:
                                issuer_stopped = exc.code in (401, 403, 429)
                                reason = f"issuer_HTTP_{exc.code}"
                                exc.close()
                            except OSError:
                                reason = "issuer_download_failed"
                            else:
                                continue
                        missed.append(dict(**docs[acc], reason=reason))
                continue
        missed.extend(dict(**doc, reason=error) for doc in docs.values())
    total = sum(map(len, groups.values()))
    if cache_only:
        return {"cached": cached, "issuers": len(groups)}
    result = dict(targets=total, matched=total - len(missed), reasons=dict(Counter(i["reason"] for i in missed)))
    save(folder / "status" / "missing.json", encode(
        dict(**result, sources=["edgar/docs", "issuer_ixbrl"], revision=REV, missing=missed)))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-only", action="store_true")
    options = parser.parse_args()
    root = Path(os.environ["LOCALAPPDATA"]) / "Tuna Farm"
    print(run(root / "Research/workspace/feeds", root / "Filings/us", cache_only=options.cache_only))
