"""Capture and replay public ACE disclosures separately from fund accounting records."""

import hashlib
import json
import math
import re
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .analysis import instant
from .workspace import load

_KST = timezone(timedelta(hours=9))

# Match the issuer's fund and reference index before assigning a local series key.
# A key identifies the mandate only. It supplies neither levels nor constituents.
_FUNDS = {
    "469150": ("K55101E67600", "KR7469150007", "passive", "FNG-AITOP3-KRW",
               "FnGuide AI반도체TOP3+ 지수"),
    "446770": ("K55101DY2753", "KR7446770000", "passive", "SOL-GST4-KRW",
               "Solactive Global Semiconductor TOP4 Plus Index"),
    "0279G0": ("K55101F08650", "KR70279G0000", "passive", "AUSAIT6-KRW",
               "Akros U.S. AI TOP6 Plus 지수 (Price Return)"),
    "0252V0": ("K55101EZ3056", "KR70252V0002", "passive", "FNG-CPU3-KRW",
               "FnGuide 미국 CPU 반도체 TOP3+ 지수 (Price Return)(원화환산)"),
    "483340": ("K55101EB6099", "KR7483340006", "active", "KEDI-AICLOUD-KRW",
               "KEDI Global AI Cloud Index"),
    "483320": ("K55101EB6172", "KR7483320008", "active", "KEDI-AISEMI-KRW",
               "KEDI Global AI Semiconductor Index"),
    "483330": ("K55101EB6081", "KR7483330007", "active", "KEDI-GENAI-KRW",
               "KEDI Global Generative AI Index"),
    "0127P0": ("K55101EP9634", "KR70127P0003", "active", "MSTAR-USLCG-KRW",
               "Morningstar US Large Cap Growth PR USD INDEX(원화환산)"),
    "494330": ("K55101EE7904", "KR7494330004", "active", "FNG-CORPVALUE-KRW",
               "FnGuide 기업가치 지수"),
    "0221Z0": ("K55101EW2317", "KR70221Z0006", "active", "KRX-KAIBIO-KRW",
               "KRX K-AI 바이오테크코스닥 지수 (시장가격)"),
    "0155M0": ("K55101ER4245", "KR70155M0001", "passive", "SOLSN10P-KRW",
               "Solactive US SMR Nuclear TOP 10 Index (Price Return) (원화환산)"),
    "0087F0": ("K55101EM0842", "KR70087F0003", "active", "SOLCNT2P-KRW",
               "Solactive China AI Big Tech TOP2+ Index (Price Return) (원화환산)"),
    "435040": ("K55101DU3912", "KR7435040001", "passive", "BGSILTP-KRW",
               "Bloomberg Global Select Industry Leaders TOP10 Index"),
}


def _text(row, key):
    value = row.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"missing ACE {key}")
    return value.strip()


def _date(value):
    if type(value) not in (str, int) or not re.fullmatch(r"[0-9]{8}|[0-9]{4}-[0-9]{2}-[0-9]{2}", str(value)):
        raise ValueError("invalid ACE date")
    return date.fromisoformat(str(value)).isoformat()


def _number(row, key, *, positive=False):
    value = row.get(key)
    if key == "cu_ITEM_CNT" and isinstance(value, str) and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
        value = float(value)
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or (positive and not value):
        raise ValueError(f"invalid ACE {key}")
    return value


def _records(raw, name):
    records, page = raw[name], raw["page"]
    # ACE's totalPages can use a default size of 10 even on a larger request.
    if (not isinstance(records, list) or any(not isinstance(row, dict) for row in records)
            or page["page"] != 1 or type(page["totalElements"]) is not int):
        raise ValueError(f"invalid or incomplete ACE {name}")
    # Some creation files count securities only, with one additional KRW cash line.
    count = page["totalElements"]
    if len(records) != count and not (
        name == "pdfList" and count > 0 and len(records) == count + 1
        and sum(r.get("jm_KSC_CD") == "010010" and r.get("sec_NM") == "원화현금" for r in records) == 1
    ):
        raise ValueError(f"invalid or incomplete ACE {name}")
    return records


def _nav(raw, listed, day):
    output, missing = {}, set()
    for row in _records(raw, "priceList"):
        stamp = _date(row["std_DT"])
        if stamp in output or stamp in missing or not listed <= stamp <= day:
            raise ValueError("duplicate or out-of-range ACE NAV")
        if row["fundPrice"] is None:
            missing.add(stamp)
            continue
        output[stamp] = {
            "date": stamp, "nav": _number(row, "fundPrice", positive=True),
            "market_price": None if row.get("marketPrice") is None else _number(row, "marketPrice", positive=True),
        }
    if listed not in output or day not in output:
        raise ValueError("ACE NAV endpoints missing")
    return [output[stamp] for stamp in sorted(output)], sorted(missing)


def _dividends(read, code, listed, day):
    raw = read("distributions", "dividends.json", "/dividend", {"page": "1"})
    page = raw["page"]
    pages = page["totalPages"]
    if type(pages) is not int or not 0 <= pages <= 100 or page["page"] != 1:
        raise ValueError("invalid ACE distribution pagination")
    for n in range(2, pages + 1):
        more = read(f"distributions-{n}", f"dividends-{n}.json", "/dividend", {"page": str(n)})
        if more["page"] != {**page, "page": n} or not more["dividendList"]:
            raise ValueError("inconsistent ACE distribution pages")
        raw["dividendList"].extend(more["dividendList"])
    output = {}
    for row in _records(raw, "dividendList"):
        stamp = _date(row["std_DT"])
        if row["fund_CD"] != code or stamp in output or not listed <= stamp <= day:
            raise ValueError("invalid ACE distribution record")
        output[stamp] = {"date": stamp, "amount": _number(row, "dividend_PRI", positive=True)}
    return [output[stamp] for stamp in sorted(output)]


def _basket(raw, day):
    if _date(raw["std_DT"]) != day:
        raise ValueError("ACE basket date mismatch")
    rows, seen = [], set()
    for row in _records(raw, "pdfList"):
        sid = _text(row, "jm_KSC_CD")
        if sid.casefold() in seen or _date(row["std_DT"]) != day:
            raise ValueError("duplicate security or wrong date in ACE creation basket")
        seen.add(sid.casefold())
        pct = _number(row, "wg")
        if pct > 100:
            raise ValueError("ACE basket weight exceeds 100 percent")
        # Preserve reported rounding and fractional share quantities.
        rows.append({"security_id": sid, "name": _text(row, "sec_NM"), "quantity": _number(row, "cu_ITEM_CNT"),
                     "value": _number(row, "val_AM"), "weight": float(Decimal(str(pct)) / 100)})
    if not rows:
        raise ValueError("empty ACE creation basket")
    return rows


def read_ace(folder: Path, cutoff: str) -> dict:
    """Read SHA-256 verified issuer files available by cutoff, using the issuer's observation date."""
    try:
        return _read(Path(folder), cutoff)
    except (KeyError, TypeError, AttributeError, ArithmeticError) as exc:
        raise ValueError("malformed or incomplete ACE disclosure") from exc


def _read(folder, cutoff):
    as_of = instant(cutoff)
    main = load((folder / "source.json").read_text(encoding="utf-8-sig"))
    extra = load((folder / "supplement.json").read_text(encoding="utf-8-sig"))
    ticker = main["ticker"]
    if ticker not in _FUNDS:
        raise ValueError("unsupported ACE fund")
    code = _FUNDS[ticker][0]
    if code != main["fundCd"]:
        raise ValueError("ACE fund code mismatch")
    sources = []

    def read(role, filename, route, query=None):
        info = (extra if role == "basket" else main)[filename]
        stamp, url = info["retrieved_at"], info["url"]
        if instant(stamp) > as_of:
            raise ValueError(f"ACE {role} not available by cutoff")
        parsed = urlsplit(url)
        pairs = parse_qsl(parsed.query, keep_blank_values=True, strict_parsing=True)
        params = dict(pairs)
        if (parsed.scheme != "https" or parsed.netloc != "papi.aceetf.co.kr" or parsed.fragment
                or parsed.path != f"/api/funds/{code}{route}" or len(params) != len(pairs)
                or params != (query or {})):
            raise ValueError(f"ACE {role} source mismatch")
        body = (folder / filename).read_bytes()
        digest = hashlib.sha256(body).hexdigest()
        if digest != info["sha256"]:
            raise ValueError(f"ACE {role} digest mismatch")
        sources.append({"role": role, "url": url, "sha256": digest, "retrieved_at": stamp})
        return load(body.decode("utf-8-sig"))

    return _project(ticker, cutoff, read, sources)


def _project(ticker, cutoff, read, sources):
    code, isin, strategy, benchmark_id, benchmark_name = _FUNDS[ticker]
    overview = read("overview", "overview.json", "")
    basic = read("product", "product.json", "/product")
    if (overview["stockCd"] != isin or overview["fundCd"] != code or overview["badge"]["stockCode"] != ticker
            or ("액티브" in overview["badge"]["themeTypeNames"]) != (strategy == "active")
            or basic["baseIndexName"] != benchmark_name or overview["fundTypeNm"] != "주식"
            or overview["isSynthetic"] is not False):
        raise ValueError("ACE fund, strategy or benchmark mismatch")
    day, listed = _date(overview["stdDt"]), _date(basic["listingDate"])
    units = basic["set_UNIT"]
    if type(units) is not int or units <= 0:
        raise ValueError("invalid ACE creation unit")
    nav, missing = _nav(read("nav", "nav.json", "/performance", {"page": "1", "size": "2000"}), listed, day)
    if nav[-1]["nav"] != _number(overview, "stpr", positive=True):
        raise ValueError("ACE closing NAV differs from overview")
    distributions = _dividends(read, code, listed, day)
    if basic["isExistDIVIDENDHistory"] is not bool(distributions):
        raise ValueError("ACE distribution history inconsistent")
    payload = read("basket", "basket.json", "/pdf", {"page": "1", "size": "1000", "std_dt": day.replace("-", "")})
    basket = _basket(payload, day)
    if any(instant(s["retrieved_at"]).astimezone(_KST).date().isoformat() < day for s in sources):
        raise ValueError("ACE source retrieved before observation day")
    return {
        "fund_id": ticker, "isin": isin, "issuer_fund_id": code, "fund_name": _text(overview, "fundNm"),
        "strategy": strategy, "mandate": _text(overview, "summaryContent"), "hedge_policy": "unconfirmed",
        "benchmark_id": benchmark_id, "benchmark_name": benchmark_name, "currency": "KRW", "as_of": cutoff,
        "snapshot_date": day, "listing_date": listed, "nav": nav, "nav_basis": "fundPrice",
        "missing_nav_dates": missing, "distributions": distributions, "distribution_date_basis": "record_date",
        "creation_payment_type": _text(payload, "pdfPaymentType"), "creation_unit": units,
        "basket_basis": "creation_unit", "basket": basket,
        "basket_weight_total": math.fsum(r["weight"] for r in basket), "sources": sources,
    }


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _fetch_ace(url, referer):
    fetcher = build_opener(_NoRedirect())
    request = Request(url, headers={"Accept": "application/json", "Referer": referer})
    with fetcher.open(request, timeout=30) as response:
        if response.status != 200 or response.headers.get_content_type() != "application/json":
            raise ValueError("unexpected ACE response")
        body = response.read(8_000_001)
    if len(body) > 8_000_000:
        raise ValueError("oversized ACE response")
    return body


def _check_graph(graph, start, end):
    dates = [_date(v) for v in graph["dateLabel"]]
    curves = graph["graphPrices"]
    if (not dates or dates != sorted(set(dates)) or dates[0] != start or dates[-1] != end
            or len(dates) != (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
            or sorted(c["indexLabel"] for c in curves) != sorted(["기준가격(NAV)", "기초지수"])):
        raise ValueError("ACE chart dates or series inconsistent")
    for curve in curves:
        points = curve["rateTick"]
        if len(points) != len(dates) or any(type(x) not in (int, float) or not math.isfinite(x) for x in points):
            raise ValueError("incomplete or invalid ACE chart observations")


def capture_ace(ticker: str, folder: Path) -> None:
    """Download only the named issuer's public endpoints into a new private capture."""
    if ticker not in _FUNDS:
        raise ValueError("unsupported ACE fund")
    folder = Path(folder)
    if folder.exists() and any(folder.iterdir()):
        raise ValueError("ACE capture requires an empty folder")
    code = _FUNDS[ticker][0]
    main = {"ticker": ticker, "fundCd": code, "page": f"https://www.aceetf.co.kr/fund/{code}"}
    extra, files, sources = {}, {}, []

    def download(role, filename, route, query=None):
        url = f"https://papi.aceetf.co.kr/api/funds/{code}{route}"
        if query:
            url += "?" + urlencode(query)
        body = _fetch_ace(url, main["page"])
        info = {"url": url, "retrieved_at": datetime.now(UTC).isoformat(), "sha256": hashlib.sha256(body).hexdigest()}
        manifest = extra if role in ("basket", "graph") else main
        manifest[filename] = info
        files[filename] = body
        sources.append({"role": role, **info})
        return load(body.decode("utf-8-sig"))

    try:
        data = _project(ticker, None, download, sources)
        start, end = data["listing_date"], data["snapshot_date"]
        graph = download("graph", "graph.json", "/performance/graph", {
            "baseIndexCodes": "B", "fromDate": start.replace("-", ""), "toDate": end.replace("-", ""),
        })
        _check_graph(graph, start, end)
    except (KeyError, TypeError, AttributeError, ArithmeticError) as exc:
        raise ValueError("invalid ACE response") from exc

    # Write only verified bytes. The source manifest is the last file in a complete capture.
    folder.mkdir(parents=True, exist_ok=True)
    for filename, manifest in (("supplement.json", extra), ("source.json", main)):
        files[filename] = json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8")
    for filename, body in files.items():
        with (folder / filename).open("xb") as target:
            target.write(body)
