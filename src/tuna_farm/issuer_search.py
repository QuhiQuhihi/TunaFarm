"""Public-only discovery. No model, database, user queries, logins or team fields here."""

import hashlib
import json
import re
import time
from datetime import UTC, datetime
from html import unescape
from threading import Lock
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener

from . import theme_financials as sec
from .idea_inbox import _private_path
from .issuer_metrics import ISSUERS
from .theme_universe import read, save

SLIDES = "https://www.nice.com/company/investors/financial-performance"
_SIZE = 10 * 1024 * 1024
_FILING = re.compile(r"(\d{10}-\d\d-\d{6}):([a-zA-Z0-9_-]+\.html?)")
_SEC_LOCK = Lock()


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def index_url(symbol):
    path = {"PATH": "/sitemap.xml", "NICE": "/press-releases-sitemap.xml"}.get(
        symbol, "/Sitemap.ashx"
    )
    return "https://" + ISSUERS[symbol][1] + path


def release_url(symbol, url):
    if (
        not isinstance(url, str)
        or not re.fullmatch(r"https://[A-Za-z0-9./_-]{12,620}", url)
        or ".." in url
    ):
        return False
    host, path = urlsplit(url).netloc, urlsplit(url).path
    if symbol == "CRM" and host == "www.salesforce.com":
        return bool(
            re.fullmatch(
                r"/news/press-releases/20\d\d/\d\d/\d\d/fy\d\d-q[1-4]-earnings/", path
            )
        )
    prefix = {"PATH": "/news/detail/", "NICE": "/press-releases/"}.get(
        symbol, "/news/news-details/"
    )
    return host == ISSUERS[symbol][1] and path.startswith(prefix)


def quarterly_pdf(symbol, url):
    return symbol == "AAON" and bool(
        re.fullmatch(
            r"https://s25\.q4cdn\.com/295464271/files/doc_financials/(20\d\d)/q([1-3])/10-Q-\1-Q\2\.pdf",
            url,
        )
    )


def secure_link(symbol, url):
    return (
        release_url(symbol, url)
        or (symbol == "NICE" and slide_link(url))
        or quarterly_pdf(symbol, url)
        or bool(
            re.fullmatch(
                r"https://www\.sec\.gov/Archives/edgar/data/"
                + str(int(ISSUERS[symbol][0]))
                + r"/\d{18}/[A-Za-z0-9_-]+\.html?",
                url,
            )
        )
    )


def slide_link(url):
    return bool(
        re.fullmatch(
            r"https://resources\.nice\.com/wp-content/uploads/20\d\d/\d\d/NICE-Earnings-Presentation-20\d\d-Q[1-4]-FINAL\.pdf",
            url,
        )
    )


def discover(symbol, raw):
    links = []
    for link in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", raw.decode("utf8")):
        url = unescape(link)
        if (
            release_url(symbol, url)
            and re.search(r"-quarter\b", url, re.IGNORECASE)
            and re.search(r"reports-|delivers-|revenue-", url, re.IGNORECASE)
            and not re.search(
                r"conference|to-report-|date-of-|will-report-|webcast",
                url,
                re.IGNORECASE,
            )
        ):
            links.append(url)
    if symbol == "NICE":
        # The press sitemap is oldest-first. Sort by the fiscal period in the title.
        def period(url):
            match = re.search(r"(first|second|third|fourth)-quarter.*?(20\d{2})", url)
            if not match:
                return 0, 0
            return int(match[2]), ("first", "second", "third", "fourth").index(match[1])

        links.sort(key=period, reverse=True)
    return list(dict.fromkeys(links))


def presentation(raw, end):
    suffix = end[:4] + "-Q" + str(int(end[5:7]) // 3) + "-FINAL.pdf"
    links = {
        s
        for s in re.findall(r'href="([^"]+)"', raw.decode("utf8"))
        if s.endswith(suffix) and slide_link(s)
    }
    if len(links) != 1:
        raise ValueError("같은 분기 발표자료 확인 필요")
    return links.pop()


def matches(response, symbol, filed, *, report=None):
    cik = ISSUERS[symbol][0]
    form = report or ("6-K" if symbol == "NICE" else "8-K")
    accepted = {}
    for hit in response["hits"]["hits"]:
        source = hit["_source"]
        key = _FILING.fullmatch(hit["_id"])
        if (
            not key
            or source["ciks"] != [cik]
            or source["form"] != form
            or source["file_date"] != filed
            or source["file_type"] != (report or "EX-99.1")
            or source["adsh"] != key[1]
        ):
            continue
        path = "/".join((str(int(cik)), key[1].replace("-", ""), key[2]))
        accepted[hit["_id"]] = {
            "accession": key[1],
            "form": form,
            "url": "https://www.sec.gov/Archives/edgar/data/" + path,
        }
    return list(accepted.values())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def original(root, key):
    if not re.fullmatch("[a-f0-9]{64}", key):
        raise ValueError("원문 식별자 오류")
    body = _private_path(root / "raw" / key).read_bytes()
    if digest(body) != key:
        raise ValueError("보관 원문이 바뀜")
    return body


class Web:
    def __init__(self, root):
        self.root = root
        self.last = {}
        self.denied = set()
        self.sec_blocked = False

    def _fetch(self, url, edgar):
        if edgar:
            with _SEC_LOCK:
                if self.sec_blocked:
                    raise ValueError("공시 조회 일시 중단")
                try:
                    return sec._download(url)
                except sec._Denied:
                    self.sec_blocked = True
                    raise ValueError("공시 조회 일시 중단") from None
        host = urlsplit(url).netloc
        if host in self.denied:
            raise ValueError("사이트 접근 보류")
        delay = (
            1 if host in {"ir.uipath.com", "www.nice.com", "resources.nice.com"} else 10
        )
        time.sleep(max(0, self.last.get(host, 0) + delay - time.monotonic()))
        self.last[host] = time.monotonic()
        req = Request(
            url, headers={"User-Agent": "Tuna Farm (automated public issuer research)"}
        )
        try:
            with build_opener(sec._NoRedirect()).open(req, timeout=18) as r:
                body = r.read(_SIZE + 1)
                if r.status != 200 or not 0 < len(body) <= _SIZE:
                    raise ValueError("웹 응답 크기 확인")
                if url.endswith(".pdf") and not body.startswith(b"%PDF-"):
                    raise ValueError("발표자료 파일 형식 확인")
                return body
        except OSError as exc:
            if getattr(exc, "code", None) in (401, 403, 429):
                self.denied.add(host)
            raise

    def get(self, symbol, url, *, edgar=False):
        if edgar:
            if (
                not url.startswith("https://efts.sec.gov/LATEST/search-index?")
                and url
                != "https://data.sec.gov/submissions/CIK" + ISSUERS[symbol][0] + ".json"
            ):
                raise ValueError("검색 주소 확인 필요")
        elif not (
            url == index_url(symbol)
            or release_url(symbol, url)
            or quarterly_pdf(symbol, url)
            or symbol == "NICE"
            and (url == SLIDES or slide_link(url))
        ):
            raise ValueError("공식 발행처 미확인")
        path = self.root / "cache" / (digest(url.encode()) + ".json")
        if path.exists():
            prior = read(path)
            if prior["url"] != url:
                raise ValueError("원문 주소 불일치")
            if prior["retrieved"][:10] == now()[:10]:
                return prior, original(self.root, prior["sha256"])
        body = self._fetch(url, edgar)
        key = digest(body)
        dest = _private_path(self.root / "raw" / key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            sec._write(dest, body)
        elif original(self.root, key) != body:
            raise ValueError("원문 확인 필요")
        ref = {"url": url, "sha256": key, "retrieved": now()}
        save(path, ref)
        return ref, body

    def search(self, symbol, filed, phrase, *, report=None):
        if not re.fullmatch(r"[A-Za-z0-9 ,.$%-]{1,120}", phrase):
            raise ValueError("공개 검색어 형식 확인")
        params = {
            "q": '"' + phrase + '"',
            "ciks": ISSUERS[symbol][0],
            "dateRange": "custom",
            "startdt": filed,
            "enddt": filed,
            "forms": "10-Q" if report else "6-K" if symbol == "NICE" else "8-K",
        }
        url = "https://efts.sec.gov/LATEST/search-index?" + urlencode(params)
        ref, body = self.get(symbol, url, edgar=True)
        return ref, matches(json.loads(body), symbol, filed, report=report)

    def filing(self, symbol, url, period, phrase):
        """Do not follow a submitted link. Resolve the filing again via SEC's own index."""
        cik = ISSUERS[symbol][0]
        ref, body = self.get(
            symbol, "https://data.sec.gov/submissions/CIK" + cik + ".json", edgar=True
        )
        data = json.loads(body)
        if int(data["cik"]) != int(cik):
            raise ValueError("SEC 제출인 불일치")
        docs = data["filings"]["recent"]
        for i, doc in enumerate(docs["primaryDocument"]):
            accession = docs["accessionNumber"][i]
            canonical = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{doc}"
            if (
                url != canonical
                or docs["reportDate"][i] != period
                or docs["form"][i] != "10-Q"
            ):
                continue
            filed = docs["filingDate"][i]
            evidence, hits = self.search(symbol, filed, phrase, report="10-Q")
            return {
                "source": ref,
                "url": url,
                "filed": filed,
                "accession": accession,
                "search": evidence,
                "term": phrase,
                "found": any(h["url"] == url for h in hits),
            }
        return None
