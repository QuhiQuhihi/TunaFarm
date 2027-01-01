"""Local, versioned observations of Korean third-party ETF prices and public creation files.

Only the four public product identities below can be queried. A creation basket
describes one creation unit. It never establishes a portfolio holding or flow.
"""
import json
import math
import os
import re
import time
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from html import unescape
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from . import idea_inbox

_TIGER = "https://investments.miraeasset.com/tigeretf/ko/product/"
_SOL = "https://www.soletf.com/api/fund/"
_KODEX = "https://www.samsungfund.com/api/v1/kodex/"
_FUN = "https://www.funetf.co.kr/api/public/product/view/etf"
_FUNDS = {
    "0142D0": ("TIGER 미국AI데이터센터TOP4Plus", "KR70142D0008", "20251209",
               _TIGER + "search/detail/index.do?ksdFund=KR70142D0008"),
    "481180": ("SOL 미국AI소프트웨어", "KR7481180008", "20240514", "https://www.soletf.com/ko/fund/etf/211058"),
    "0050E0": ("PLUS 미국AI에이전트", "KR70050E0007", "20250520",
               "https://www.funetf.co.kr/product/etf/view/KR70050E0007"),
    "0241D0": ("KODEX 미국AI에이전트액티브", "KR70241D0008", "20261013",
               "https://www.samsungfund.com/etf/product/view.do?id=2ETFW4"),
}
_FAIL = (ValueError, KeyError, IndexError, TypeError, URLError, TimeoutError, ConnectionError)
_KST = timezone(timedelta(hours=9))


def _check(condition):
    if not condition:
        raise ValueError("공시 자료의 상품, 일자 또는 항목을 확인하세요.")


def _day(value):
    day = date.fromisoformat(str(value).strip().replace(".", "-"))
    return day.isoformat()


def _num(value, *, integer=False):
    if value is None or str(value).strip() in ("", "-"):
        return None
    n = float(str(value).strip().replace(",", "").removesuffix("%"))
    _check(math.isfinite(n) and (not integer or n.is_integer()))
    return int(n) if integer else n


def _table(text):
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", text, re.DOTALL):
        cols = re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.DOTALL)
        if cols:
            yield [unescape(re.sub("<[^>]+>", "", v)).strip() for v in cols]


class _Direct(HTTPRedirectHandler):
    def redirect_request(self, *args):
        # Do not follow login pages, marketing redirects or a change of origin.
        return None


class _Archive:
    def __init__(self, folder):
        self.folder = folder
        self.requests = []
        self.opener = build_opener(_Direct)
        self.stopped = set()
        self.sol_reads = 0

    def __call__(self, url, params=None, *, post=False):
        query = urlencode(params or {})
        if query and not post:
            url += "?" + query
        request = Request(url, data=query.encode() if post else None)
        host = urlsplit(url).hostname
        _check(host not in self.stopped)
        if url.startswith(_SOL):
            # A single day per PDF request. Pause between batches of source files.
            if self.sol_reads and self.sol_reads % 15 == 0:
                time.sleep(60)
            self.sol_reads += 1
        time.sleep(1.2 if url.startswith(_SOL) else 0.4)
        try:
            with self.opener.open(request, timeout=18) as response:
                content = response.read(5_000_001)
        except HTTPError as exc:
            if exc.code in (401, 403, 429):
                self.stopped.add(host)
            exc.close()
            raise
        _check(0 < len(content) <= 5_000_000)
        digest = sha256(content).hexdigest()
        path = self.folder / (digest + ".body")
        if not path.exists():
            with path.open("xb") as stream:
                stream.write(content)
        _check(sha256(path.read_bytes()).hexdigest() == digest)
        self.requests.append({"url": url, "method": request.get_method(), "form": params if post else None,
                              "retrieved_at": datetime.now(UTC).isoformat(), "sha256": digest})
        return content.decode("utf-8-sig"), url


def _price(day, nav, close, source):
    nav, close = _num(nav), _num(close)
    _check(nav and nav > 0 and (close is None or close > 0))
    return {"date": _day(day), "nav": nav, "market_price": close, "aum_krw": None, "units": None, "source": source}


def _tiger_prices(read, isin, start, end, issues):
    page = _TIGER + "search/detail/"
    prices, source = read(page + "price.ajax", {"ksdFund": isin, "startDate": start, "endDate": end}, post=True)
    rows = [_price(row[0], row[3], row[1], source) for row in _table(prices)]
    try:
        text, source = read(page + "navAjax.ajax", {"ksdFund": isin, "strtDt": start, "endDt": end,
                                                   "pageIndex": 1, "firstIndex": 0, "listCnt": 1000}, post=True)
        navs = {_day(cols[0]): cols for cols in _table(text)}
        _check(len(navs) == int(re.search('data-tot-cnt="([0-9]+)"', text)[1]))
    except (_FAIL + (AttributeError,)):
        issues.append("TIGER 순자산·상장좌수 원본 확인 보류")
        return rows
    for row in rows:
        day = row["date"]
        try:
            units, assets = (_num(v, integer=True) for v in navs[day][1:3])
            _check(units > 0 and abs(assets / units - row["nav"]) <= .00501)
            row.update(aum_krw=assets, units=units, aum_source=source, units_source=source)
        except _FAIL:
            issues.append(day + " 순자산·좌수와 공시 기준가 대조 보류")
    return rows


def _prices(read, code, start, end, issues):
    name, isin, listed, url = _FUNDS[code]
    page, _ = read(url)
    _check(code in page and name in page)
    if code == "0142D0":
        _check(isin in page)
        rows = _tiger_prices(read, isin, start, end, issues)
    elif code == "481180":
        _check("211058" in page)
        text, src = read(_SOL + "basePriceList", {"fund_cd": "211058", "date_from": start, "date_to": end})
        data = json.loads(text)
        _check(all((r["ETF_CD6"], r["FUND_CD"]) == (code, "211058") for r in data))
        rows = [_price(r["WORK_DT"], r["FUND_PRI"], r["MKT_PRI"], src) for r in data if r["FUND_PRI"]]
    elif code == "0241D0":
        text, _ = read(_KODEX + "product/2ETFW4.do")
        info = json.loads(text)["info"]
        _check(info["stkCd"] == isin and info["product"]["stkTicker"] == code)
        text, src = read(_KODEX + "product-earning/2ETFW4.do", {"srchTerm": "3"})
        rows = [_price(r["GIJUN_YMD"], r["NAV"], r["PRICE"], src) for r in json.loads(text)]
        # The issuer's longer chart windows can be sampled weekly. Use only
        # separately sourced daily levels to bridge longer interruptions.
        first = min(row["date"] for row in rows)
        if first > _day(start):
            text, src = read(_FUN + "nav", {"itemId": isin, "gijunYmd": max(r["date"] for r in rows).replace("-", ""),
                                           "schNavTerm": "A", "schNavMode": "T"})
            rows.extend(_price(r["gijunYmd"], r["fp"], r["clsp"], src) for r in json.loads(text)
                        if _day(start) <= _day(r["gijunYmd"]) < first and r["fp"] and r["clsp"])
            issues.append(f"{first} 이전의 보완 자료는 FunETF 일별 기준가입니다.")
    else:
        _check(isin in page)
        basis = re.search(r'name="gijunYmd"[^>]+value="([0-9]{8})"', page)
        _check(basis and basis[1] <= end)
        text, src = read(_FUN + "nav", {"itemId": isin, "gijunYmd": basis[1], "schNavTerm": "A", "schNavMode": "T"})
        rows = [_price(r["gijunYmd"], r["fp"], r["clsp"], src) for r in json.loads(text)
                if r["gijunYmd"] >= listed and r["fp"]]
    _check(rows and len({r["date"] for r in rows}) == len(rows))
    _check(all(_day(listed) <= r["date"] <= _day(end) for r in rows))
    return {r["date"]: r for r in rows if r["date"] >= _day(start)}


def _sol_calendar(read, isin, prices, issues):
    # The issuer also publishes fund values on some Korean exchange holidays,
    # repeating a previous closing price. Do not count those as new closes.
    latest = max(prices).replace("-", "")
    try:
        text, src = read(_FUN + "nav", {"itemId": isin, "gijunYmd": latest, "schNavTerm": "A", "schNavMode": "T"})
        quotes = {_day(r["gijunYmd"]): _num(r["clsp"]) for r in json.loads(text) if r["clsp"]}
        _check(quotes and max(quotes) == max(prices))
    except _FAIL:
        issues.append("SOL 거래일 대조 실패 · 미대조 종가 보류")
        quotes, src = {}, None
    withheld = 0
    for day, row in prices.items():
        if not src and row.get("calendar_source"):
            continue
        close = row.get("issuer_market_price", row["market_price"])
        if close != quotes.get(day):
            row.update(issuer_market_price=close, market_price=None)
            withheld += 1
        else:
            row["market_price"] = close
        row["calendar_source"] = src
    if withheld:
        issues.append(f"SOL 공시 기준가 중 거래일·종가 미대조 {withheld}일은 종가 제외")


def _assets(read, isin, prices, issues):
    # FunETF charts use 억원. Their other chart fields are return series, never NAV levels.
    day, last = date.fromisoformat(min(prices)), date.fromisoformat(max(prices))
    while day <= last:
        end = min(day + timedelta(days=83), last)
        try:
            text, src = read(_FUN + "chart", {"itemId": isin, "gijunYmd": last.strftime("%Y%m%d"),
                                             "schSuikStDt": day.strftime("%Y%m%d"),
                                             "schSuikEdDt": end.strftime("%Y%m%d"), "schSuikMode": ""})
            points = json.loads(text, parse_float=Decimal)
            _check(all(type(p["netAssets"]) in (Decimal, int) for p in points))
            values = {_day(p["evalD"]): p["netAssets"] * 100_000_000 for p in points if p["netAssets"] is not None}
            _check(values and len(values) == len(points) and min(values) >= day.isoformat() and max(values) <= end.isoformat())
            for stamp, amount in values.items():
                if stamp in prices and amount > 0 and int(amount) == amount:
                    prices[stamp].update(aum_krw=int(amount), aum_source=src)
        except _FAIL:
            issues.append(f"{day} ~ {end} 순자산 조회 보류")
        day = end + timedelta(days=1)
    missing = sum(not r["aum_krw"] for r in prices.values())
    if missing:
        issues.append(f"이번에 조회한 기준가 중 순자산 미확인 {missing}일")


def _row(key, name, quantity, weight, value):
    _check(isinstance(key, str) and key.strip() and isinstance(name, str) and name.strip())
    cash = key == "CASH00000001"
    return {"security_id": key.strip(), "name": name.strip(), "quantity": _num(quantity),
            "weight_pct": None if cash else _num(weight), "value_krw": _num(value),
            "kind": "creation_cash" if cash else "cash" if key == "KRD010010001" else "security"}


def _basket(read, code, day, latest):
    isin = _FUNDS[code][1]
    compact = day.replace("-", "")
    basis = "reported"
    if code == "0142D0":
        text, src = read(_TIGER + "search/detail/pdfListAjax.ajax",
                         {"ksdFund": isin, "fixDate": compact, "prfPrd": "Week01",
                          "pageIndex": 1, "firstIndex": 0, "listCnt": 100}, post=True)
        rows = [_row(*[r[i] for i in (0, 1, 2, 4, 3)]) for r in _table(text)]
        count = re.search('data-tot-cnt="([0-9]+)"', text)
        _check(count and len(rows) == int(count[1]))
        basis = "requested"
    elif code == "481180":
        text, src = read(_SOL + "pdfList", {"fund_cd": "211058", "work_dt": compact})
        data = json.loads(text)
        _check(all((r["ETF_CD6"], r["FUND_CD"], r["WORK_DT"]) == (code, "211058", compact) for r in data))
        rows = [_row(r["STOCK_CODE"], r["SEC_NM"], r["QTY"], r["WT_DISP"], r["PRICE"]) for r in data]
    elif code == "0241D0":
        text, src = read(_KODEX + "product-pdf/2ETFW4.do", {"gijunYMD": day.replace("-", ".")})
        data = json.loads(text)["pdf"]
        _check(data["gijunYMD"] == compact and int(data["totalCnt"]) == len(data["list"]))
        rows = [_row(r["itmNo"], r["secNm"], r["applyQ"], r["ratio"], r["evalA"]) for r in data["list"]]
    else:
        text, src = read(_FUN + "pdf", {"itemId": isin, "gijunYmd": latest.replace("-", ""), "etfPdfYmd": compact})
        data = json.loads(text)
        _check(all(r["etfCd"] == isin and int(r["total"]) == len(data) for r in data))
        rows = [_row(r["grpItmNo"], r["citmNm"], r["icuStkc"], r["evP"], r["evAmt"]) for r in data]
        basis = "requested"
    _check(rows and len({r["security_id"].casefold() for r in rows}) == len(rows))
    _check(all(r["weight_pct"] is None or (-100 if r["kind"] == "cash" else 0) <= r["weight_pct"] <= 100
               for r in rows))
    weight = sum(r["weight_pct"] or 0 for r in rows)
    _check(99 <= weight <= 101)
    return {"date": day, "date_basis": basis, "kind": "pcf", "source": src, "rows": rows,
            "weight_sum_pct": round(weight, 6)}


def _collect(read, code, old, end, bootstrap):
    name, isin, listed, url = _FUNDS[code]
    prices = {r["date"]: r for r in old.get("prices", [])}
    baskets = {r["date"]: r for r in old.get("baskets", [])}
    pending = set(old.get("pending_baskets", []))
    previous = max(prices, default=None)
    issues = []
    start = listed if bootstrap or not prices else sorted(prices)[-10:][0].replace("-", "")
    try:
        fresh = _prices(read, code, start, end, issues)
        _check(fresh and (not prices or max(fresh) >= max(prices)))
    except _FAIL:
        issues.append("최근 가격 원본 확인 실패 · 이전 검증 자료만 유지합니다.")
    else:
        if code != "0142D0":
            _assets(read, isin, fresh, issues)
        prices.update(fresh)
        if code == "481180":
            _sol_calendar(read, isin, prices, issues)
        days = sorted(d for d, r in prices.items() if r["market_price"])
        if days:
            # Sample month ends and the ten latest observations. Refresh the latest
            # date on repeat runs to capture provider revisions without backdating.
            targets = set({d[:7]: d for d in days}.values()) | set(days[-10:]) | pending.intersection(days)
            if previous:
                targets.update(d for d in days if d > previous)
            for d in sorted(targets, reverse=True):
                if d in baskets and d not in pending and d != days[-1] and not bootstrap:
                    continue
                try:
                    baskets[d] = _basket(read, code, d, days[-1])
                    pending.discard(d)
                except _FAIL:
                    pending.add(d)
                    issues.append(f"{d} 구성종목 PDF 확인 보류")
    if code != "0142D0":
        issues.append("상장좌수 미확인 · 기준가와 순자산으로 역산하지 않습니다.")
    if code in ("0050E0", "0142D0"):
        issues.append("구성종목 날짜는 조회 요청일입니다. 응답에 적용일이 없습니다.")
    if code == "0241D0":
        issues.append("공시 비중은 현금 제외 기준입니다. 미표시 현금 비중을 0으로 바꾸지 않습니다.")
    return {"code": code, "name": name, "isin": isin, "url": url, "issues": issues, "pending_baskets": sorted(pending),
            "prices": [prices[d] for d in sorted(prices)], "baskets": [baskets[d] for d in sorted(baskets)]}


def _stamp(funds, requests):
    captures = {(request["url"], (request.get("form") or {}).get("fixDate")): request for request in requests}
    for code, fund in funds.items():
        for basket in fund["baskets"]:
            if basket.get("acquired_at"):
                continue
            fix = basket["date"].replace("-", "") if code == "0142D0" else None
            capture = captures.get((basket["source"], fix))
            if capture:
                basket.update(acquired_at=capture["retrieved_at"], source_sha=capture["sha256"])


def refresh(folder: Path, *, bootstrap=False):
    """Archive source responses, then publish the four funds together by atomic replace."""
    current = idea_inbox._private_path(Path(folder) / "current.json")
    root = current.parent
    for child in ("raw", "runs"):
        directory = root / child
        _check(not directory.is_symlink() and not directory.is_junction())
        directory.mkdir(parents=True, exist_ok=True)
    prior = json.loads(current.read_text(encoding="utf-8"))["funds"] if current.is_file() else {}
    read = _Archive(root / "raw")
    end = datetime.now(_KST).strftime("%Y%m%d")
    funds = {code: _collect(read, code, prior.get(code, {}), end, bootstrap) for code in _FUNDS}
    _stamp(funds, read.requests)
    # Older capture manifests retained the hash and request time separately.
    if any(not b.get("acquired_at") for f in funds.values() for b in f["baskets"]):
        for previous in sorted((root/"runs").glob("*.json"),reverse=True):
            _stamp(funds, json.loads(idea_inbox._private_path(previous).read_bytes())["requests"])
            if all(b.get("acquired_at") for f in funds.values() for b in f["baskets"]):
                break
    result = {"retrieved_at": datetime.now(UTC).isoformat(), "funds": funds, "requests": read.requests}
    data = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    with (root / "runs" / (run_id + ".json")).open("xb") as stream:
        stream.write(data)
    tmp = root / (uuid4().hex + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, current)
    return result
