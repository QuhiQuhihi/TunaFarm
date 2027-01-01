"""Index public DART business and annual management commentary tied to the research feed."""

import argparse
import gzip
import hashlib
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from datetime import UTC, date, datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

_DART = "https://dart.fss.or.kr"
_VIEW = _DART + "/report/viewer.do?"
_MAIN = _DART + "/dsaf001/main.do?rcpNo="
_MAX = 8_000_000
_FIELDS = ("rcpNo", "dcmNo", "eleId", "offset", "length", "dtd")
_FORMS = {3: "분기보고서", 6: "반기보고서", 9: "분기보고서", 12: "사업보고서"}
_BUSINESS = "II. 사업의 내용"
_MANAGEMENT = "IV. 이사의 경영진단 및 분석의견"


def receipts(database, start, end):
    """The feed can repeat a receipt for every accounting concept and duration."""
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        rows = db.execute(
            """SELECT DISTINCT accession, issuer_id, symbol, filed, period_end, source_url
               FROM fact WHERE source = 'DART' AND filed BETWEEN ? AND ? ORDER BY 4, 1""",
            (start.isoformat(), end.isoformat()),
        ).fetchall()
    result = {}
    for acc, issuer, symbol, filed, period, source in rows:
        query = parse_qs(urlsplit(source).query)
        if not (
            re.fullmatch(r"[0-9]{14}", acc)
            and re.fullmatch(r"[0-9]{8}", issuer)
            and re.fullmatch(r"[0-9]{6}", symbol)
            and date.fromisoformat(filed).strftime("%Y%m%d") == acc[:8]
            and date.fromisoformat(period) < date.fromisoformat(filed)
            and date.fromisoformat(period).month in _FORMS
            and source.startswith(_VIEW)
            and query.get("rcpNo") == [acc]
            and len(query.get("dcmNo", [])) == 1
            and re.fullmatch(r"[0-9]+", query["dcmNo"][0])
            and acc not in result
        ):
            raise ValueError("기존 공시의 식별자, 접수일 또는 원본 문서번호 확인 필요")
        result[acc] = dict(
            accession=acc, issuer_id=issuer, symbol=symbol, filed=filed,
            form=_FORMS[date.fromisoformat(period).month], document_id=query["dcmNo"][0],
        )
    return result


def _normalized(title):
    return re.sub(r"\s+", "", unescape(title)).replace("Ⅱ", "II").replace("Ⅳ", "IV")


def chapter(raw, item, name):
    """Read data from the DART table of contents without evaluating its scripts."""
    html = raw.decode("utf-8")
    title = re.search(r"<title>([^<]+)</title>", html, re.I)
    owners = set(re.findall(r"""openCorpInfoNew\(['"]([0-9]{8})['"]""", html))
    if (owners != {item["issuer_id"]} or not title or item["form"] not in title[1]
            or item["filed"].replace("-", ".") not in title[1]):
        raise ValueError("DART 기업, 보고서 종류 또는 접수일 불일치")
    matches = []
    for block in re.split(r"var\s+node1\s*=\s*\{\s*\}", html)[1:]:
        pairs = re.findall(r"""node1\['(\w+)'\]\s*=\s*"([^"]*)"\s*;""", block)
        fields = dict(pairs)
        if _normalized(fields.get("text", "")) != _normalized(name):
            continue
        if (len(fields) != len(pairs)
                or fields.get("rcpNo") != item["accession"]
                or fields.get("dcmNo") != item["document_id"]
                or not all(re.fullmatch("[0-9]+", fields.get(k, "")) for k in _FIELDS[2:5])
                or not re.fullmatch(r"dart[0-9]+\.xsd", fields.get("dtd", ""))):
            raise ValueError("목차와 원본 문서 불일치")
        ids = {_normalized(name): fields["eleId"]}
        for sub in re.split(r"var\s+node2\s*=\s*\{\s*\}", block)[1:]:
            child_pairs = re.findall(r"""node2\['(\w+)'\]\s*=\s*"([^"]*)"\s*;""", sub)
            child = dict(child_pairs)
            key = _normalized(child.get("text", ""))
            if (len(child) != len(child_pairs) or not key or key in ids
                    or child.get("eleId") in ids.values()
                    or child.get("rcpNo") != item["accession"]
                    or child.get("dcmNo") != item["document_id"]
                    or not re.fullmatch("[0-9]+", child.get("eleId", ""))):
                raise ValueError("하위 목차 확인 필요")
            ids[key] = child["eleId"]
        matches.append((_VIEW + urlencode([(k, fields[k]) for k in _FIELDS]), ids))
    if len(matches) != 1:
        raise ValueError("목차 누락 또는 중복")
    return matches[0]


class _Business(HTMLParser):
    """Keep report order and section boundaries. Table text is only for search."""

    def __init__(self):
        super().__init__()
        self.headings = []
        self.level = None
        self.in_body = self.closed_body = False
        self.ignored = 0
        self.table_depth = 0
        self.has_prose = False

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self.in_body = True
        if tag in ("script", "style", "noscript"):
            self.ignored += 1
        if not self.in_body or self.ignored:
            return
        if tag == "table":
            self.table_depth += 1
        cls = dict(attrs).get("class")
        if tag == "p" and cls in ("section-1", "section-2"):
            self.level = cls
            self.headings.append((cls, [], []))
        elif tag in ("br", "p", "tr"):
            self.handle_data("\n")
        elif tag in ("th", "td"):
            self.handle_data(" | ")

    def handle_endtag(self, tag):
        if tag == "body":
            self.closed_body = self.in_body
            self.in_body = False
        if tag == "table" and self.in_body and not self.ignored:
            self.table_depth -= 1
        if tag in ("script", "style", "noscript"):
            self.ignored -= 1
        if tag == "p":
            self.level = None

    def handle_data(self, data):
        if self.in_body and not self.ignored and self.headings:
            if not self.level and not self.table_depth and re.search("[가-힣A-Za-z]", data):
                self.has_prose = True
            self.headings[-1][1 if self.level else 2].append(data)


def sections(raw, name, ids):
    parsed = _Business()
    parsed.feed(raw.decode("utf-8"))
    parsed.close()
    if (not parsed.closed_body or not parsed.has_prose or parsed.table_depth
            or not parsed.headings or parsed.headings[0][0] != "section-1"
            or any(h[0] != "section-2" for h in parsed.headings[1:])):
        raise ValueError("보고서 본문 구조 또는 서술 누락 확인 필요")
    result = []
    seen = set()
    for level, heading, body in parsed.headings:
        title = " ".join("".join(heading).split())
        key = _normalized(title)
        if (level == "section-1" and key != _normalized(name)) or key not in ids or key in seen:
            raise ValueError("본문과 목차 불일치")
        seen.add(key)
        lines = (" ".join(line.split()) for line in "".join(body).splitlines())
        text = "\n".join(line for line in lines if line and line != "|")
        if title and text:
            result.append({"title": title if level == "section-1" else name + " / " + title,
                           "section_id": ids[key], "text": text})
    if not result or seen != set(ids):
        raise ValueError("본문 내용 또는 절 누락")
    return result


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def download(url):
    time.sleep(0.6)
    request = Request(url, headers={"User-Agent": "TunaFarm/0.2 ETF research"})
    with build_opener(_NoRedirect()).open(request, timeout=25) as response:
        raw = response.read(_MAX + 1)
        if response.status != 200 or response.url != url or not 0 < len(raw) <= _MAX:
            raise ValueError("DART 응답 확인 필요")
        return raw


def _write(path, content):
    path.parent.mkdir(exist_ok=True, parents=True)
    f = NamedTemporaryFile(dir=path.parent, delete=False)
    tmp = Path(f.name)
    try:
        with f:
            f.write(content)
        os.link(tmp, path)
    finally:
        tmp.unlink()


def _read_raw(root, digest):
    if not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("원본 해시 형식 확인 필요")
    path = root / "raw" / (digest + ".gz")
    if path.is_symlink():
        raise ValueError("원본 보관 경로 확인 필요")
    with gzip.open(path, "rb") as f:
        raw = f.read(_MAX + 1)
    if len(raw) > _MAX or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("원본 해시 불일치")
    return raw


def _store_raw(root, raw):
    digest = hashlib.sha256(raw).hexdigest()
    path = root / "raw" / (digest + ".gz")
    if not path.exists():
        _write(path, gzip.compress(raw, mtime=0))
    elif raw != _read_raw(root, digest):
        raise ValueError("원본 불일치")
    return digest


def collect(root, item, fetch=download):
    if not re.fullmatch("[0-9]{14}", item["accession"]):
        raise ValueError("접수번호 형식 확인 필요")
    target = root / (item["accession"] + ".json")
    if any(path.is_symlink() or path.is_junction() for path in (target, root, root / "raw")):
        raise ValueError("공시 보관 경로 확인 필요")
    prior = None
    if target.exists():
        prior = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(prior, dict) or not isinstance(prior.get("retrieved_at"), str):
            raise ValueError("공시 보관본 메타데이터 확인 필요")
        stamp = datetime.fromisoformat(prior["retrieved_at"])
        if stamp.tzinfo is None or stamp > datetime.now(UTC):
            raise ValueError("공시 수집 시각 확인 필요")
    toc = _read_raw(root, prior["toc_sha256"]) if prior is not None else fetch(_MAIN + item["accession"])
    parts = []
    data = dict(item, toc_sha256=_store_raw(root, toc))
    chapters = [("", _BUSINESS)]
    if item["form"] == "사업보고서":
        chapters.append(("management_", _MANAGEMENT))
    for prefix, name in chapters:
        url, ids = chapter(toc, item, name)
        raw = _read_raw(root, prior[prefix + "sha256"]) if prior is not None else fetch(url)
        digest = _store_raw(root, raw)
        data[prefix + "sha256"] = digest
        data[prefix + "source_url"] = url
        parts.extend(dict(part, source_url=url, sha256=digest) for part in sections(raw, name, ids))
    if len({part["section_id"] for part in parts}) != len(parts):
        raise ValueError("본문 절 식별자 중복")
    data["sections"] = parts
    if prior is not None:
        if any(prior[k] != value for k, value in data.items()):
            raise ValueError("보관본 대조 실패")
        return "cached"
    data["retrieved_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    _write(target, json.dumps(data, ensure_ascii=False).encode("utf-8"))
    return "saved"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--accession")
    selection.add_argument("--all", action="store_true")
    parser.add_argument("--start", type=date.fromisoformat, default="2022-01-03")
    parser.add_argument("--end", type=date.fromisoformat, default="2026-12-24")
    args = parser.parse_args()
    home = Path(os.environ["LOCALAPPDATA"]) / "Tuna Farm"
    feed = home / "Research" / "workspace" / "feeds" / "current.sqlite"
    records = receipts(feed, args.start, args.end)
    if args.accession:
        if args.accession not in records:
            parser.error("기존 DART 공시 접수번호 확인 필요")
        records = {args.accession: records[args.accession]}
    failed = 0
    for acc, record in records.items():
        try:
            print(acc, collect(home / "Filings" / "kr", record), flush=True)
        except HTTPError as exc:
            print(acc, "HTTP", exc.code, flush=True)
            failed += 1
            if exc.code in (401, 403, 429):
                break
        except (KeyError, OSError, ValueError, EOFError) as exc:
            failed += 1
            print(acc, type(exc).__name__, str(exc) if isinstance(exc, ValueError) else "", flush=True)
    return int(failed > 0 or not records)


if __name__ == "__main__":
    raise SystemExit(main())
