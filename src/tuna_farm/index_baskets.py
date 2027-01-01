"""Dated ACE creation baskets for the retrospective index research pilot."""

import json
import time
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from .ace_disclosure import _FUNDS, _KST, _basket, _fetch_ace
from .analysis import instant
from .workspace import load as decode

# Pinned research dates, not inferred publication dates. The three recent listings
# enter only from their first disclosed basket. No later file can fill a gap.
_COMMON = ("06-05", "06-30", "07-31", "08-31", "09-30", "10-30", "11-30", "12-11")
_MONTHS = {
    **dict.fromkeys(("469150", "446770", "483340", "483320", "483330", "0127P0", "494330"), _COMMON),
    "0221Z0": ("07-21", *_COMMON[2:]),
    "0252V0": ("10-20", "10-30", "11-13", "11-30", "12-11"),
    "0279G0": ("12-01", "12-04", "12-11", "12-18"),
}
DATES = {ticker: tuple("2026-" + day for day in dates) for ticker, dates in _MONTHS.items()}


def _folder(home, ticker):
    if ticker not in DATES:
        raise ValueError("Unsupported ACE research basket")
    return Path(home) / "ace9" / ticker


def _url(ticker, day):
    return f"https://papi.aceetf.co.kr/api/funds/{_FUNDS[ticker][0]}/pdf?page=1&size=1000&std_dt=" + day.replace("-", "")


def _verified(ticker, day, info, raw):
    if (info["url"] != _url(ticker, day) or info["digest"] != sha256(raw).hexdigest()
            or instant(info["captured"]).astimezone(_KST).date().isoformat() < day):
        raise ValueError("ACE research basket source mismatch")
    payload = decode(raw.decode("utf-8-sig"))
    # Two historical series include negative KRW settlement balances. Validate
    # their magnitudes through the ordinary reader, then restore the issuer's sign.
    signed = []
    for i, item in enumerate(payload["pdfList"]):
        if (item.get("jm_KSC_CD") == "010010" and item.get("sec_NM") == "원화현금"
                and item["wg"] < 0 and type(item["val_AM"]) is int and item["val_AM"] < 0
                and str(item["cu_ITEM_CNT"]) == str(item["val_AM"])):
            item.update(wg=-item["wg"], val_AM=-item["val_AM"], cu_ITEM_CNT=-item["val_AM"])
            signed.append(i)
    rows = _basket(payload, day)
    for i in signed:
        for field in ("weight", "quantity", "value"):
            rows[i][field] *= -1
    return {"url": info["url"], "captured": info["captured"], "digest": info["digest"], "basket": rows}


def load(home, ticker):
    """Verify every expected source and return its observations in date order."""
    folder = _folder(home, ticker)
    try:
        manifest = decode((folder / "manifest.json").read_text(encoding="utf-8"))
        files = manifest["files"]
        if (manifest["ticker"] != ticker or manifest["fundCd"] != _FUNDS[ticker][0]
                or manifest["isin"] != _FUNDS[ticker][1] or set(files) != set(DATES[ticker])):
            raise ValueError("ACE research basket identity or coverage mismatch")
        return {day: _verified(ticker, day, files[day], (folder / f"{day}.json").read_bytes())
                for day in DATES[ticker]}
    except (OSError, KeyError, TypeError, AttributeError, ArithmeticError) as exc:
        raise ValueError("Missing or invalid ACE research basket") from exc


def capture(home, ticker):
    """Fetch an entire named pilot series once. Reopening it is strictly offline."""
    folder = _folder(home, ticker)
    if folder.exists():
        return load(home, ticker)
    code, isin = _FUNDS[ticker][:2]
    files, bodies = {}, {}
    for day in DATES[ticker]:
        url = _url(ticker, day)
        body = _fetch_ace(url, f"https://www.aceetf.co.kr/fund/{code}")
        info = {"url": url, "captured": datetime.now(UTC).isoformat(), "digest": sha256(body).hexdigest()}
        try:
            _verified(ticker, day, info, body)
        except (KeyError, TypeError, AttributeError, ArithmeticError) as exc:
            raise ValueError("Malformed ACE research basket") from exc
        files[day], bodies[day] = info, body
        time.sleep(.25)
    folder.mkdir(parents=True, exist_ok=False)
    for day, raw in bodies.items():
        with (folder / f"{day}.json").open("xb") as f:
            f.write(raw)
    with (folder / "manifest.json").open("x", encoding="utf-8") as f:
        json.dump({"ticker": ticker, "fundCd": code, "isin": isin, "files": files}, f, indent=2)
    return load(home, ticker)
