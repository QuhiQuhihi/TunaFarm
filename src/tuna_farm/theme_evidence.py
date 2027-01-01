"""Independent, read-only checks for agent-discovered public records. No private text in requests."""

import hashlib
import ipaddress
import json
import re
import socket
import ssl
from datetime import UTC, date, datetime
from http.client import HTTPException, HTTPSConnection
from io import BytesIO
from urllib.parse import urlencode, urlsplit

from . import theme_financials as sec
from .idea_inbox import _private_path
from .issuer_metrics import plain
from .theme_universe import read, save

_SEC = re.compile(
    r"https://www\.sec\.gov/Archives/edgar/data/([0-9]{1,10})/([0-9]{18})/([A-Za-z0-9_.-]+)"
)
_MAX = 12 * 1024 * 1024


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def safe(url):
    if not isinstance(url, str) or not re.fullmatch(
        r"https://[a-zA-Z0-9.-]+/[A-Za-z0-9./+_=?&%~,:#-]{1,760}", url
    ):
        return False
    parts = urlsplit(url)
    return bool(
        re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,24}", parts.netloc)
        and not parts.netloc.endswith(
            (".internal", ".local", ".localhost", ".test", ".invalid")
        )
        and not any(
            x in url.lower()
            for x in ("..", "%0a", "%0d", "%5c", "token=", "api_key=", "password=")
        )
    )


def _get(url):
    if not safe(url):
        raise ValueError("공개 원문 주소 확인")
    parts = urlsplit(url)
    host = parts.hostname
    if host == "sec.gov" or host.endswith(".sec.gov"):
        raise ValueError("공시 원문 주소 확인")
    ip = socket.gethostbyname(host)
    if not ipaddress.ip_address(ip).is_global or ipaddress.ip_address(ip).is_multicast:
        raise ValueError("공개 주소 확인")
    conn = HTTPSConnection(host, timeout=16)
    try:
        # Pin the public IPv4 destination after DNS validation. No redirects or cookie jar.
        with socket.create_connection((ip, 443), timeout=16) as sock:
            conn.sock = ssl.create_default_context().wrap_socket(
                sock, server_hostname=host
            )
            conn.request(
                "GET",
                parts.path + ("?" + parts.query if parts.query else ""),
                headers={"User-Agent": "Tuna Farm (public research)"},
            )
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError(f"HTTP {response.status}")
            raw = response.read(_MAX + 1)
            if not 0 < len(raw) <= _MAX:
                raise ValueError("원문 용량 확인")
            return raw
    finally:
        conn.close()


def text_of(raw, url):
    if raw.startswith(b"%PDF-"):
        from pypdf import PdfReader

        pages = PdfReader(BytesIO(raw)).pages
        page = re.fullmatch(r"page=(\d{1,3})", urlsplit(url).fragment)
        if not page or int(page[1]) < 1:
            raise ValueError("PDF 쪽수 확인")
        return " ".join(
            pages[int(page[1]) - 1].extract_text(extraction_mode="layout").split()
        )
    return plain(raw)


class Capture:
    def __init__(self, root):
        self.root = root
        self.blocked = False

    def fetch(self, url, *, edgar=False):
        when = datetime.now(UTC).isoformat(timespec="seconds")
        index = self.root / "urls" / (digest(url.encode()) + ".json")
        if index.is_file():
            record = read(index)
            if record["url"] != url:
                raise ValueError("주소 불일치")
            if record["at"][:10] == when[:10]:
                return self.original(record["sha256"]), record
        if edgar:
            if self.blocked:
                raise ValueError("SEC 요청 중지")
            if not url.startswith(
                (
                    "https://data.sec.gov/submissions/CIK",
                    "https://efts.sec.gov/LATEST/search-index?",
                )
            ):
                raise ValueError("공시 주소 불일치")
            try:
                data = sec._download(url)
            except sec._Denied:
                self.blocked = True
                raise ValueError("SEC 연결 보류") from None
        else:
            data = _get(url)
        key = digest(data)
        dest = _private_path(self.root / "raw" / key)
        if not dest.exists():
            sec._write(dest, data)
        elif self.original(key) != data:
            raise ValueError("원문 변경")
        ref = {"url": url, "at": when, "sha256": key}
        save(index, ref)
        return data, ref

    def original(self, key):
        if not re.fullmatch("[a-f0-9]{64}", key):
            raise ValueError("원문 식별 오류")
        body = _private_path(self.root / "raw" / key).read_bytes()
        if digest(body) != key:
            raise ValueError("원문 버전 오류")
        return body

    def _edgar(self, match, anchors):
        issuer, code, file = match.groups()
        cik = issuer.zfill(10)
        acc = code[:10] + "-" + code[10:12] + "-" + code[12:]
        snapshot, ref = self.fetch(
            f"https://data.sec.gov/submissions/CIK{cik}.json", edgar=True
        )
        doc = json.loads(snapshot)
        if int(doc["cik"]) != int(issuer):
            raise ValueError("발행사 불일치")
        filings = doc["filings"]["recent"]
        pos = filings["accessionNumber"].index(acc)
        filed = filings["filingDate"][pos]
        form = filings["form"][pos]
        proof = {
            "filed": filed,
            "form": form,
            "accession": acc,
            "refs": [ref],
            "name": doc["name"],
        }
        for needle in anchors:
            if not re.fullmatch(r"[A-Za-z0-9 .,$%&/()-]{1,85}", needle):
                raise ValueError("공시 대조 문구 확인")
            q = urlencode(
                {
                    "q": '"' + needle + '"',
                    "ciks": cik,
                    "dateRange": "custom",
                    "startdt": filed,
                    "enddt": filed,
                    "forms": form,
                }
            )
            body, ref = self.fetch(
                "https://efts.sec.gov/LATEST/search-index?" + q, edgar=True
            )
            hits = json.loads(body)["hits"]["hits"]
            matched = [
                h
                for h in hits
                if h["_id"] == acc + ":" + file
                and cik in h["_source"]["ciks"]
                and h["_source"]["adsh"] == acc
                and h["_source"]["file_date"] == filed
                and h["_source"]["form"] == form
            ]
            if len(matched) != 1:
                return {**proof, "check": "index-miss", "needle": needle}
            proof["refs"].append(ref)
        return {**proof, "check": "edgar"}

    def check(self, url, anchors):
        if (
            not safe(url)
            or not 1 <= len(anchors) <= 8
            or any(not isinstance(k, str) or not 1 <= len(k) <= 100 for k in anchors)
        ):
            raise ValueError("자료 주소 또는 원문 대조 항목 오류")
        try:
            match = _SEC.fullmatch(url)
            if match:
                return self._edgar(match, anchors)
            body, ref = self.fetch(url)
            value = text_of(body, url).casefold()
            ok = all(" ".join(k.casefold().split()) in value for k in anchors)
            return {"check": "original" if ok else "not-found", "refs": [ref]}
        except (
            ValueError,
            OSError,
            KeyError,
            IndexError,
            ImportError,
            HTTPException,
            ArithmeticError,
        ) as exc:
            return {"check": "unavailable", "error": type(exc).__name__}


def stamp(value):
    day = date.fromisoformat(value)
    if day.isoformat() != value or day > date.today():
        raise ValueError("자료와 조회 날짜 확인")
    return value
