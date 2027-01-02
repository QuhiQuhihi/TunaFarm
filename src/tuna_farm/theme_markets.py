"""Market, calendar and price basis shared by discovery and saved SVD studies."""
import re
import sqlite3
from functools import lru_cache

from . import periods, theme_asia, timing_data


def history_hint(window):
    if window > min(periods.THEME_WINDOWS):
        return " 시세 기간이 짧은 종목은 관측 기간을 줄여 다시 조회하세요."
    return ""


def for_seeds(seeds):
    if not isinstance(seeds, (tuple, list)) or len(seeds) > 5 or not all(isinstance(s, str) for s in seeds):
        raise ValueError("대표 종목의 코드를 확인하세요.")
    symbols = {s.strip().upper() for s in seeds}
    foreign = {s["symbol"] for s in theme_asia.LISTINGS}
    domestic = {s for s in symbols if re.fullmatch("[0-9]{4}[A-Z0-9][0-9]", s)}
    if (domestic or symbols & foreign) and symbols - domestic - foreign:
        raise ValueError("원화 분석에는 국내 종목과 등록된 대만·홍콩 종목을 함께 사용할 수 있습니다.")
    return "asia" if symbols & foreign else "kr" if domestic else "us"


def market(snapshot):
    if not isinstance(snapshot, str):
        return "us"
    if snapshot.startswith("asia1:"):
        return "asia"
    if snapshot.startswith("kr1:"):
        return "kr"
    return "us"


def describe(region):
    if region == "us":
        return dict(market="us", currency="USD", benchmark="SPY", universe_label="미국 주식",
                    basis="미국 주식·ETF 수정종가")
    basis = "국내 주식·ETF 종가 · 주식 수 변동 조정 · 배당 제외"
    if region == "asia":
        basis += (" · 대만·홍콩 현지 종가와 직전 평일 원화 환율(Yahoo Finance) · 환노출"
                  " · 시장별 마감 시각 상이 · 휴장, 거래량 0, 종가·환율 누락일 제외")
    return dict(market=region, currency="KRW", benchmark="KODEX 200 (069500)",
                universe_label="국내 주식" if region == "kr" else "국내 주식과 대만·홍콩 2종목", basis=basis)


def panel(region, home=None, *, saved=None):
    if region == "us":
        return timing_data.load_panel(home)
    from . import theme_korea
    try:
        path, stamp, digest = theme_korea.source(home)
        days = theme_korea.calendar(path, stamp)
        snapshot = f"kr1:{digest}"
        pairs = {}
        if region == "asia":
            version, pairs = theme_asia.read(saved.rsplit(":", 1)[-1] if saved else None)
            days = tuple(day for day in days if day in pairs)
            snapshot = f"asia1:{digest}:{version}"
        if saved and snapshot != saved:
            raise ValueError("선정 당시 원화 시세 자료판과 일치하지 않습니다.")
        if not days:
            raise ValueError("공통 거래일의 주가와 환율을 확인하세요.")
        return dict(dates=days, snapshot=snapshot, path=path, stamp=stamp, pairs=pairs, market=region)
    except (OSError, sqlite3.Error) as exc:
        raise ValueError("국내 주식과 KODEX 200 시세 파일을 확인하세요.") from exc


def sample(panel, as_of, window):
    days = panel["dates"]
    if as_of not in days:
        raise ValueError("해당 기준일의 공통 종가와 환율을 확인하세요.")
    end = days.index(as_of) + 1
    if end <= window:
        raise ValueError(f"기준일까지 공통 종가 {window + 1}개가 필요합니다." + history_hint(window))
    days = tuple(days[end-window-1:end])
    pairs = panel["pairs"]
    return days, tuple(pairs[day] for day in days) if pairs else ()


@lru_cache(maxsize=3)
def quotes(path, stamp, days, pairs):
    """Append only the original overseas listings on the shared KRW date axis."""
    import numpy as np
    from . import theme_korea
    universe, stocks, prices, benchmark = theme_korea.quotes(path, stamp, days)
    if pairs:
        stocks = [*stocks, *theme_asia.LISTINGS]
        universe += len(theme_asia.LISTINGS)
        prices = np.vstack([prices, np.asarray(pairs).T])
    if any(len({s[k] for s in stocks}) != len(stocks) for k in ("listing_id", "symbol", "isin")):
        raise ValueError("주식 식별자가 중복됩니다.")
    prices.flags.writeable = benchmark.flags.writeable = False
    return universe, stocks, prices, benchmark
