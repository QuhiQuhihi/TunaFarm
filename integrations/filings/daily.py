"""Verify selected EDGAR primary documents from DartLab and UiPath investor relations.

Run with the Python 3.12 feed interpreter, after us.py. All files are public.
Only the selected primary documents are indexed. Linked exhibits are separate.
"""

from collections import defaultdict
from datetime import datetime
import gzip
import io
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from xml.etree import ElementTree
from zipfile import ZipFile

if __package__:
    from . import us
else:
    import us


# The date files' LFS digests and byte lengths at us.REV, verified via paths-info.
DAILY = {
    "20241203": (13_019_305, "df9b03f8c40a279eed400596ddc597011cb1a327d5465d7d55a612249cb55c89"),
    "20261109": (19_802_805, "3a57c2cd1a10292e9ddeb8def5f28b9b757d17f204b0daa933bbb871102fdf64"),
}
DOCUMENTS = {
    "0000950170-24-132722": "227e9097673c129f58495532c74b0435219411d2e8495b812b7004c35d8cab68",
    "0000824142-26-000086": "8e6b42a46a0bae313291b1ab2a10e3d8bd97d5053a3c9329211c1a166f060003",
    "0000824142-26-000087": "2d9e2e92d8e597c120580715c75b65a65da2fc67b5c380d885395addf3b4ff81",
}
UIPATH = "0001734722-26-000058"
UIPATH_URL = f"https://ir.uipath.com/financials/sec-filings/content/{UIPATH}/{UIPATH}-xbrl.zip"
UIPATH_SHA = "0301894d6a527dafd360ced46e64aed7e70d6d548f1da9b38f9e4af99ce99168"
UIPATH_DOCUMENT = "46993c86f5108cd1535727425b68a85adbf5ea54215a380bcbcda10b6d08015e"


def capture(folder, date):
    size, key = DAILY[date]
    path = folder / "raw" / (key + ".gz")
    url = f"{us.BASE}/edgar/allFilingsContent/{date}.parquet"
    if path.exists():
        raw = us.unpack(path, key)
    else:
        raw = us.get(url)
        if len(raw) != size or us.digest(raw) != key:
            raise ValueError("일자별 공시 파일 지문 불일치")
        us.save(path, gzip.compress(raw, compresslevel=2, mtime=0))
    return path, raw, url


def rows(folder, raw, accessions):
    import duckdb

    with NamedTemporaryFile(dir=folder / "raw", suffix=".parquet", delete_on_close=False) as tmp:
        tmp.write(raw)
        tmp.close()
        config = {"threads": 1, "memory_limit": "512MB", "autoinstall_known_extensions": False,
                  "autoload_known_extensions": False}
        with duckdb.connect(":memory:", config=config) as db:
            return db.execute("""SELECT accessionNo, stockCode, filingDate, fetch_status, content_raw
                FROM read_parquet(?) WHERE accessionNo IN (SELECT unnest(?))""",
                              (tmp.name, sorted(accessions))).fetchall()


def blocks(node):
    """Separate table cells and rows while retaining inline text and punctuation."""
    tag = node.tag.rsplit("}", 1)[-1]
    style = re.sub(r"\s+", "", node.get("style", "").lower())
    if tag in ("header", "hidden", "script", "style") or "display:none" in style:
        return
    boundary = tag in ("div", "p", "tr", "br", "table")
    if boundary:
        yield "\n"
    if node.text:
        yield node.text
    for child in node:
        yield from blocks(child)
        if child.tail:
            yield child.tail
    if boundary:
        yield "\n"
    if tag in ("td", "th"):
        yield " "


def extract(doc, raw):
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
            or {v.lower() for v in tags["dei:AmendmentFlag"]} != {str(doc["form"].endswith("/A")).lower()}):
        raise ValueError("공시 기업, 양식 또는 정정 여부 불일치")
    (label,) = tags["dei:DocumentPeriodEndDate"]
    period = datetime.strptime(label, "%B %d, %Y").strftime("%Y%m%d")
    stem = doc["symbol"].lower() + "-" + period
    expected = f"{us.SEC}{int(doc['issuer_id'])}/{doc['accession'].replace('-', '')}/{stem}.htm"
    schemas = {item.get("{http://www.w3.org/1999/xlink}href") for item in root.iter()
               if item.tag.endswith("}schemaRef")}
    if doc.get("source_url") != expected or schemas != {stem + ".xsd"}:
        raise ValueError("SEC 본문 주소 또는 스키마 불일치")
    (body,) = root.findall("{http://www.w3.org/1999/xhtml}body")
    title, lines, sections = doc["form"], [], []
    paragraphs = iter(" ".join(p.split()) for p in "".join(blocks(body)).splitlines() if p.strip())
    for text in paragraphs:
        if re.fullmatch(r"Item \d+\.\d+\.", text, re.I):
            text += " " + next(paragraphs, "")
        if re.fullmatch(r"Item \d+(?:\.\d+)?[A-Z]?\.\s+.{2,185}", text, re.I):
            if lines:
                sections.append({"title": title, "text": "\n".join(lines)})
            title, lines = text, []
        lines.append(text)
    if not sections or not lines:
        raise ValueError("공시 본문 절 미확인")
    sections.append({"title": title, "text": "\n".join(lines)})
    return sections


def uipath(folder, doc):
    path = folder / "raw" / (UIPATH_SHA + ".gz")
    if path.exists():
        raw = us.unpack(path, UIPATH_SHA)
    else:
        raw = us.get(UIPATH_URL)
        if us.digest(raw) != UIPATH_SHA:
            raise ValueError("유아이패스 공시 압축 파일 지문 불일치")
        us.save(path, gzip.compress(raw, mtime=0))
    with ZipFile(io.BytesIO(raw)) as archive:
        entry, = [f for f in archive.infolist() if f.filename == "path-20261031.htm"]
        if entry.file_size != 1_861_156:
            raise ValueError("유아이패스 본문 크기 불일치")
        data = archive.read(entry)
    if us.digest(data) != UIPATH_DOCUMENT:
        raise ValueError("유아이패스 공시 본문 지문 불일치")
    us.write_document(
        folder, doc, path, extract(doc, data), raw_kind="issuer_ixbrl_zip",
        document_sha256=UIPATH_DOCUMENT, mirror_url=UIPATH_URL,
        attribution="UiPath, Inc. investor relations XBRL archive, primary 10-Q document only.",
    )


def run(feeds, folder):
    if any(p.is_symlink() or p.is_junction() for p in (folder.parent, folder, folder / "raw", folder / "status")):
        raise ValueError("공시 저장 경로 확인 필요")
    us.catalog(folder)  # Verify source ID, pinned revision and CC BY 4.0 license.
    groups, count = defaultdict(dict), 0
    for docs in us.targets(feeds).values():
        if UIPATH in docs:
            uipath(folder, docs[UIPATH])
            count += 1
        for acc in DOCUMENTS.keys() & docs.keys():
            doc = docs[acc]
            groups[doc["filed"].replace("-", "")][acc] = doc
    for date, docs in groups.items():
        path, raw, url = capture(folder, date)
        selected = rows(folder, raw, docs)
        if sorted(docs) != sorted(row[0] for row in selected):
            raise ValueError("접수번호 중복 또는 누락")
        for acc, symbol, filed, status, content in selected:
            doc = docs[acc]
            if symbol != doc["symbol"] or filed != date or status != "ok" or not isinstance(content, str):
                raise ValueError("일자별 공시 파일의 종목 또는 제출일 불일치")
            data = content.encode()
            if us.digest(data) != DOCUMENTS[acc]:
                raise ValueError("공시 본문 지문 불일치")
            us.write_document(
                folder, doc, path, extract(doc, data), raw_kind="dartlab_daily_ixbrl",
                document_sha256=DOCUMENTS[acc], mirror_url=url, mirror_license="CC BY 4.0",
                attribution="DartLab (eddmpython), EDGAR primary document extracted from daily "
                            "Parquet, visible text grouped by Item and converted to JSON. "
                            "https://creativecommons.org/licenses/by/4.0/",
            )
            count += 1
    return {"matched": count}


if __name__ == "__main__":
    root = Path(os.environ["LOCALAPPDATA"]) / "Tuna Farm"
    print(run(root / "Research/workspace/feeds", root / "Filings/us"))
