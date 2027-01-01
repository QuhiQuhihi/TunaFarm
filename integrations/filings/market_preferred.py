"""Link Korean preferred listings to existing issuer disclosures only.

Even a direct issuer match gives no evidence for the share class of per-share
figures. Preserve the original listing, its dates and its own market history.
"""
from collections import Counter
from datetime import date
import re


def _dates(row):
    try:
        values = [row[key] for key in ("range_start", "first_date", "last_date", "range_end")]
        if all(date.fromisoformat(day).isoformat() == day for day in values) and values == sorted(values):
            return values[1], values[2]
    except (KeyError, ValueError, TypeError):
        pass
    return None


def _sourced(row):
    if row.get("identity") != "matched" or "cik" not in row:
        return False
    source = row.get("listing_source")
    url = row.get("source_url") or ""
    reference = row.get("reference_name") or ""
    if not reference.strip():
        return False
    if source == "Xignite":
        return (row["asset_type"] == "Preferred" and url == "Xignite GlobalHistorical v3 ListSymbols"
                and reference == row.get("name"))
    # KIND delisting notices use the Korean name, not the matched vendor name.
    return (source == "KRX KIND" and url.startswith("https://kind.krx.co.kr/")
            and (row.get("is_active_listing") == 0 or reference == row.get("name")))


def link(rows):
    """Annotate unlinked preferred listings in place. Never create issuer jobs."""
    kr = [row for row in rows if row.get("country") == "KR"]
    stocks = [row for row in kr if row.get("asset_type") == "Stock"]
    symbols = Counter(row.get("symbol") for row in kr)
    names = Counter((row.get("name") or "").casefold() for row in stocks)
    issuers = Counter(row.get("issuer_id") for row in stocks)
    ciks = Counter(row.get("cik") for row in stocks)
    by_symbol = {row.get("symbol"): row for row in stocks}
    for row in kr:
        if (row.get("asset_type") != "Preferred" or row.get("reason") != "no_verified_identifier"
                or row.get("job") or row.get("issuer_id") or not _sourced(row)):
            continue
        symbol = row.get("symbol") or ""
        if not re.fullmatch(r"[0-9A-Z]{5}[579KL]", symbol) or symbols[symbol] != 1:
            continue
        code = symbol[:5] + "0"
        stock = by_symbol.get(code)
        if (not stock or symbols[code] != 1 or not _sourced(stock)
                or row.get("mic") not in ("XKRX", "XKOS") or stock.get("mic") != row["mic"]):
            continue
        issuer = stock.get("issuer_id")
        if (not isinstance(issuer, str) or not re.fullmatch(r"[0-9]{8}", issuer)
                or not int(issuer) or issuers[issuer] != 1 or stock.get("job") != "kr-" + issuer
                or stock.get("reason") != "candidate"):
            continue
        match = re.fullmatch(r"(.+) - (?:PRF|PFS)\b.*", row.get("name") or "")
        name = (stock.get("name") or "").casefold()
        if not match or match[1].casefold() != name or names[name] != 1:
            continue
        preferred_dates, common_dates = _dates(row), _dates(stock)
        if (not preferred_dates or not common_dates or preferred_dates[0] < common_dates[0]
                or preferred_dates[1] > common_dates[1]):
            continue
        cik = row["cik"]
        if cik != stock["cik"]:
            continue
        if cik is not None and (not isinstance(cik, str) or not re.fullmatch(r"[0-9]{10}", cik)
                                or not int(cik) or ciks[cik] != 1):
            continue
        row.update(issuer_id=issuer, job=stock["job"], reason="candidate",
                   issuer_link="preferred_cik" if cik else "preferred_inferred")
