"""Explicitly import four public series. Explorer only reads pinned local copies."""

import argparse
import hashlib
import json
import math
import re
from datetime import UTC, date, datetime, timedelta
from urllib.request import Request, urlopen
from uuid import uuid4

from .history_source import exchange_date
from .workspace import load

# Public listing identifiers, never substitute an ADR or another share class.
# https://isin.twse.com.tw/isin/e_C_public.jsp?strMode=2
# https://origin-www.hsi.com.hk/static/uploads/contents/en/dl_centre/factsheets/hsscite.pdf
LISTINGS = (
    dict(symbol="2330.TW", isin="TW0002330008", mic="XTAI", listing_id=-1000002330,
         name="대만반도체(TSMC)", original="Taiwan Semiconductor Manufacturing Company Limited"),
    dict(symbol="0981.HK", isin="KYG8020E1199", mic="XHKG", listing_id=-1000000981,
         name="중신궈지(SMIC)", original="Semiconductor Manufacturing International Corporation"),
)
_FEEDS = {
    "2330.TW": ("TAI", "TWD", "Asia/Taipei", LISTINGS[0]["original"]),
    "0981.HK": ("HKG", "HKD", "Asia/Hong_Kong", LISTINGS[1]["original"]),
    "TWDKRW=X": ("CCY", "KRW", "Europe/London", "TWD/KRW"),
    "HKDKRW=X": ("CCY", "KRW", "Europe/London", "HKD/KRW"),
}
_START = "2024-01-01"


def _root():
    from .workflow_workspace import default_home
    return default_home().parent / "svd-asia"


def _url(symbol, through):
    end = datetime.fromisoformat(through).replace(tzinfo=UTC) + timedelta(days=1)
    return (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
            f"?period1=1704067200&period2={int(end.timestamp())}&interval=1d&events=div%2Csplits")


def _series(symbol, response, through):
    exchange, currency, tz, name = _FEEDS[symbol]
    fx = exchange == "CCY"
    chart = response["chart"]
    result, = chart["result"]
    meta = result["meta"]
    if (chart.get("error") or meta["symbol"] != symbol or meta["exchangeName"] != exchange
            or meta["currency"] != currency or meta["longName"] != name or meta["exchangeTimezoneName"] != tz
            or meta["instrumentType"] != ("CURRENCY" if fx else "EQUITY")
            or meta["dataGranularity"] != "1d" or result.get("events", {}).get("splits")):
        raise ValueError(f"{symbol} 종목·통화·분할 이력을 확인하세요.")
    quote, = result["indicators"]["quote"]
    values = {}
    previous = ""
    for i, (stamp, price) in enumerate(zip(result["timestamp"], quote["close"], strict=True)):
        # London daily bars start at 00:00 UTC or 23:00 UTC the previous day
        # during BST. Both lie on the same date as the Asian sessions at UTC+8.
        utc = datetime.fromtimestamp(stamp, UTC)
        day = (utc + timedelta(hours=8)).date().isoformat()
        if not _START <= day <= through:
            continue
        if day <= previous or date.fromisoformat(day).weekday() > 4 or (fx and utc.hour not in (0, 23)):
            raise ValueError(f"{symbol} 거래일과 시각을 확인하세요.")
        previous = day
        if price is None or (not fx and not quote["volume"][i]):
            continue
        if (type(price) not in (int, float) or not math.isfinite(price) or price <= 0
                or not fx and (quote["volume"][i] <= 0 or not quote["low"][i] <= price <= quote["high"][i])):
            raise ValueError(f"{symbol} {day} 종가를 확인하세요.")
        values[day] = price
    return values


def _convert(bundle):
    through = exchange_date(bundle["through"])
    if through > date.today().isoformat() or set(bundle["feeds"]) != set(_FEEDS):
        raise ValueError("아시아 시세 자료판의 기준일과 출처를 확인하세요.")
    feeds = {}
    for symbol, item in bundle["feeds"].items():
        if item["url"] != _url(symbol, through):
            raise ValueError(f"{symbol} 시세 출처를 확인하세요.")
        feeds[symbol] = _series(symbol, item["data"], through)
    pairs = {}
    for day in sorted(feeds["2330.TW"].keys() & feeds["0981.HK"].keys()):
        # No later same-day London close and no carry through a missing weekday.
        session = date.fromisoformat(day)
        prior = (session - timedelta(days=3 if session.weekday() == 0 else 1)).isoformat()
        if prior in feeds["TWDKRW=X"] and prior in feeds["HKDKRW=X"]:
            pairs[day] = (feeds["2330.TW"][day] * feeds["TWDKRW=X"][prior],
                          feeds["0981.HK"][day] * feeds["HKDKRW=X"][prior])
    return pairs


def read(version=None):
    """Verify the full bundle even when the calculated price matrix is cached."""
    try:
        root = _root()
        if version is None:
            version = (root / "current").read_text(encoding="ascii").strip()
        if not re.fullmatch("[0-9a-f]{64}", version):
            raise ValueError
        raw = (root / (version + ".json")).read_bytes()
        if hashlib.sha256(raw).hexdigest() != version:
            raise ValueError
        return version, _convert(load(raw))
    except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, AttributeError):
        raise ValueError("대만·홍콩 종가와 원화 환율 자료판을 확인하세요. python -m tuna_farm.theme_asia") from None


def refresh():
    """Fetch a fixed public universe. No workspace, holding or user-supplied URL is sent."""
    from . import theme_korea
    path, stamp, _ = theme_korea.source()
    days = theme_korea.calendar(path, stamp)
    through = days[-1]
    feeds = {}
    for symbol in _FEEDS:
        url = _url(symbol, through)
        request = Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(request, timeout=25) as response:
            feeds[symbol] = dict(url=url, retrieved_at=datetime.now(UTC).isoformat(), data=load(response.read()))
    bundle = dict(through=through, feeds=feeds)
    pairs = _convert(bundle)
    common = [d for d in days if d in pairs]
    if len(common) < 505 or common[-1] < days[-6]:
        raise ValueError("시세가 오래됐거나 공통 종가가 부족합니다. 기존 자료판을 유지합니다.")
    raw = json.dumps(bundle, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    version = hashlib.sha256(raw).hexdigest()
    root = _root()
    root.mkdir(exist_ok=True, parents=True)
    tmp = root / (uuid4().hex + ".tmp")
    try:
        tmp.write_bytes(raw)
        tmp.replace(root / (version + ".json"))
        tmp.write_text(version, encoding="ascii")
        tmp.replace(root / "current")
    finally:
        tmp.unlink(missing_ok=True)
    print(f"아시아 공통 종가 {len(common)}일 · {common[0]} ~ {common[-1]} · {version[:12]}")


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    refresh()
