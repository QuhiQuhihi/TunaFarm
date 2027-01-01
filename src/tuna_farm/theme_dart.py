"""Collect consolidated income statements through OpenDART's public single-company viewer."""

import hashlib
import json
import re
import time
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

from .idea_inbox import _private_path

_LIST = "https://opendart.fss.or.kr/disclosureinfo/fnltt/singl/list.do"
_FORMS = {3: "11013", 6: "11012", 9: "11014", 12: "11011"}
_LABELS = {
    "매출액": "revenue",
    "매출": "revenue",
    "수익": "revenue",
    "영업수익": "revenue",
    "영업이익": "operating_income",
    "당기순이익": "net_income",
    "분기순이익": "net_income",
    "반기순이익": "net_income",
    "매출총이익": "gross_profit",
    "기본주당이익": "eps_basic",
    "희석주당이익": "eps_diluted",
    "기본주당순이익": "eps_basic",
    "희석주당순이익": "eps_diluted",
}


def _now():
    return datetime.now(UTC).isoformat(timespec="seconds")


class _Statements(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables = []
        self.cell = False

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self.tables[-1].append([])
        elif tag in ("td", "th") and self.tables and self.tables[-1]:
            self.tables[-1][-1].append("")
            self.cell = True

    def handle_endtag(self, tag):
        if tag in ("td", "th", "tr", "table"):
            self.cell = False

    def handle_data(self, data):
        if self.cell:
            self.tables[-1][-1][-1] += re.sub(r"\s+", "", data)


def parse(raw, end, *, standalone=False):
    """Reject ambiguous headings, scaling or period columns. Never take YTD for 3 months."""
    p = _Statements()
    html = raw.decode("utf8")
    p.feed(html)
    parts = [
        (h, t)
        for h, t in zip(p.tables, p.tables[1:])
        if h
        and h[0]
        and re.fullmatch(
            r"(?:분기|반기)?" + ("" if standalone else "연결") + r"(?:포괄)?손익계산서",
            h[0][0],
        )
        and any(r and r[0].startswith("영업이익") for r in t)
    ]
    if (
        not parts
        and not standalone
        and "class='table-group-xbrl'>손익계산서</P>" in html
        and "연결재무제표" in re.sub(r"\s+", "", html)
    ):
        separate = _Statements()
        separate.feed(html.split("class='table-group-xbrl'>손익계산서</P>", 1)[1])
        parts = [([["연결손익계산서"], *separate.tables[0]], separate.tables[1])]
    ((header, table),) = parts
    dates = re.findall(r"(\d{4})[.년](\d{1,2})[.월](\d{1,2})", header[1][0])
    if [date(*map(int, x)) for x in dates] != [date(end.year, 1, 1), end]:
        raise ValueError("기간 불일치")
    scale = {"(단위:원)": 1, "(단위:천원)": 1000, "(단위:백만원)": 1000000}[
        header[-1][-1]
    ]
    annual = end.month == 12
    legacy = table[0][:2] == ["과목", "주석"]
    single = annual or (legacy and end.month == 3)
    if single:
        if "3개월" in table[1]:
            raise ValueError("연간 열 확인")
    elif [x.removesuffix("(감사받지않은재무제표)") for x in table[1][:2]] != [
        "3개월",
        "누적",
    ]:
        raise ValueError("3개월 열 미확인")
    result = []
    seen = set()
    for row in table[1 if single else 2 :]:
        if not row:
            continue
        key = _LABELS.get(row[0].split("(")[0].removeprefix("보통주"))
        if not key or "귀속" in row[0]:
            continue
        eps = key.startswith("eps")
        if eps and "(단위:원)" not in row[0]:
            continue
        if legacy:
            if len(row) != (6 if single else 10) or any(
                row[j] and row[j + 1] for j in range(2, len(row), 2)
            ):
                raise ValueError("구서식 금액 열 확인")
            row = [row[0]] + [row[j] or row[j + 1] for j in range(2, len(row), 2)]
        if key in seen or (not single and len(row) != 5):
            raise ValueError("계정 또는 열 중복")
        seen.add(key)
        columns = [(1, 12)] if annual else [(1, 3), (2, end.month)]
        if end.month == 3:
            # Only the first fiscal quarter can use Jan-Mar cumulative in lieu of a blank 3M.
            columns = [(2 if not single and not row[1] else 1, 3)]
        for column, months in columns:
            raw_value = row[column].replace(",", "")
            if not raw_value or raw_value == "-":
                continue
            if not re.fullmatch(r"(?:-?\d+(?:\.\d+)?|\(\d+(?:\.\d+)?\))", raw_value):
                raise ValueError("수치 확인")
            value = Decimal(raw_value.strip("()")) * (
                -1 if raw_value.startswith("(") else 1
            )
            result.append(
                {
                    "metric": key,
                    "concept": row[0],
                    "unit": "KRW/shares" if eps else "KRW",
                    "raw": row[column],
                    "scale": 1 if eps else scale,
                    "column": "annual"
                    if annual
                    else "ytd"
                    if column == 2
                    else "quarter",
                    "value": float(value) if eps else int(value * scale),
                    "period_kind": {
                        3: "quarter",
                        6: "six_month",
                        9: "nine_month",
                        12: "annual",
                    }[months],
                    "start": date(end.year, end.month - months + 1, 1).isoformat(),
                    "end": end.isoformat(),
                }
            )
    if not {"revenue", "operating_income"} <= {
        x["metric"] for x in result if x["period_kind"] in ("quarter", "annual")
    }:
        raise ValueError("필수 계정 누락")
    return result


def _get(url):
    time.sleep(0.45)
    req = Request(url, headers={"User-Agent": "TunaFarm/0.2 ETF research"})
    with urlopen(req, timeout=20) as response:
        if urlsplit(response.url).hostname != urlsplit(url).hostname:
            raise ValueError("응답 주소 확인")
        data = response.read(8000001)
        if len(data) > 8000000:
            raise ValueError("크기 초과")
        return data


def _write(path, data):
    path = _private_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _private_path(path.with_suffix(".tmp"))
    tmp.write_bytes(data)
    tmp.replace(path)


def _fetch(folder, symbol, info, end, prior, *, standalone=False):
    listing = (
        _LIST
        + "?"
        + urlencode(
            {
                "textCrpCik": info["corp"],
                "textCrpNm": info["name"],
                "selectYear": end.year,
                "reportCode": _FORMS[end.month],
                "selectToc": "5" if standalone else "0",
            }
        )
    )
    html = _get(listing).decode("utf8")
    links = re.findall(
        r'<iframe[^>]+src="(https://dart.fss.or.kr/+report/viewer.do\?[^"]+)"', html
    )
    if not links and ("없습니다" in html or "없음" in html):
        return None
    (url,) = links
    url = url.replace(".kr//", ".kr/")
    query = parse_qs(urlsplit(url).query)
    (receipt,) = query["rcpNo"]
    if not re.fullmatch(r"\d{14}", receipt):
        raise ValueError("접수번호 확인")
    filed = date.fromisoformat(receipt[:8])
    if filed <= end or filed > date.today() + timedelta(days=1):
        raise ValueError("접수일 확인")
    file = folder / symbol / (receipt + "-" + query["dcmNo"][0] + ".html")
    if not re.fullmatch(r"\d+", query["dcmNo"][0]):
        raise ValueError("문서번호 확인")
    if prior and prior["source_url"] == url and file.exists():
        cached = _private_path(file).read_bytes()
        if hashlib.sha256(cached).hexdigest() == prior["sha256"]:
            return {**prior, "records": parse(cached, end, standalone=standalone)}
    raw = _get(url)
    records = parse(raw, end, standalone=standalone)
    digest = hashlib.sha256(raw).hexdigest()
    if file.exists() and hashlib.sha256(file.read_bytes()).hexdigest() != digest:
        file = file.with_suffix("." + digest + ".html")
    if not file.exists():
        _write(file, raw)
    return {
        "records": records,
        "scope": "standalone" if standalone else "consolidated",
        "report": end.isoformat(),
        "accession": receipt,
        "filed": filed.isoformat(),
        "available_at": None,
        "acquired_at": _now(),
        "source_url": url,
        "listing": listing,
        "sha256": digest,
        "path": file.relative_to(folder).as_posix(),
    }


def refresh(folder: Path, *, bootstrap=False):
    """Keep last good facts on failures. New receipts/revisions have separate immutable source files."""
    config = json.loads(
        _private_path(folder / "issuers.json").read_text(encoding="utf8")
    )
    target = _private_path(folder / "current.json")
    old = json.loads(target.read_text(encoding="utf8")) if target.exists() else {}
    out = {}
    today = datetime.now(timezone(timedelta(hours=9))).date()
    for symbol, info in config.items():
        if not re.fullmatch(r"\d{6}", symbol) or not re.fullmatch(
            r"\d{8}", info["corp"]
        ):
            raise ValueError("식별자 확인")
        prior = old.get("issuers", {}).get(symbol, {})
        if prior and prior["corp"] != info["corp"]:
            raise ValueError("기업 변경")
        reports = {r["report"]: r for r in prior.get("reports", [])}
        issues = []
        for year in range(2022, today.year + 1):
            for month in _FORMS:
                end = date(year + int(month == 12), month % 12 + 1, 1) - timedelta(
                    days=1
                )
                if end >= today:
                    continue
                key = end.isoformat()
                prev = reports.get(key)
                age = (today - end).days
                if (
                    prev
                    and not bootstrap
                    and (
                        (age > 400 and today.day != 1)
                        or prev.get("checked") == str(today)
                    )
                ):
                    continue
                try:
                    found = _fetch(folder, symbol, info, end, prev)
                    if found:
                        reports[key] = dict(found, checked=str(today))
                    elif prev or age > (95 if month == 12 else 50):
                        issues.append(key + " · 제출본 미확인")
                except (OSError, KeyError, ValueError, IndexError) as exc:
                    issues.append(key + " · " + type(exc).__name__)
        out[symbol] = {
            **info,
            "reports": sorted(reports.values(), key=lambda r: r["report"]),
            "issues": issues,
        }
    result = {
        "issuers": out,
        "updated_at": _now(),
        "status": "partial" if any(x["issues"] for x in out.values()) else "ok",
    }
    data = json.dumps(result, ensure_ascii=False).encode()
    _write(folder / "history" / (hashlib.sha256(data).hexdigest() + ".json"), data)
    _write(target, data)
    return result
