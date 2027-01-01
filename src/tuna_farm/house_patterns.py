"""Read-only issuer and naming frequencies. These observations never enter a trial."""

import re
import sqlite3
from collections import Counter
from functools import lru_cache
from pathlib import Path
from threading import Lock

from . import history
from .history_render import _details, _e, _page, _table
from .history_source import _fingerprint, exchange_date, snapshot

_HOUSE = "한국투자신탁운용"
_TOP = re.compile(r"\bTOP\s*\d+\s*(?:PLUS\b|\+)", re.IGNORECASE)
_CHAIN = re.compile(r"\bVALUE\s*CHAIN\b", re.IGNORECASE)
_ACE = re.compile(r"(?<![A-Z])(?:ACE|KINDEX)(?![A-Z])", re.IGNORECASE)
_PROVIDERS = {_HOUSE, _HOUSE + "(주)", "(주)" + _HOUSE}
_READ_ERRORS = (ValueError, KeyError, TypeError, AttributeError, OSError, sqlite3.Error)
_LOCK = Lock()


@lru_cache(maxsize=2)
def _profiles(path, digest, fingerprint, version, day, updated):
    # Cache public profile fields only, never a desk's catalog or selection.
    with snapshot(path, digest) as (db, _, manifest):
        if (manifest["snapshot_id"] != version or manifest["through"]["KR"] != day
                or manifest["updated_utc"] != updated):
            raise ValueError("Inconsistent market release")
        fields = {col["name"] for col in db.execute("PRAGMA table_info(etf_master)")}
        listing_fields = {col["name"] for col in db.execute("PRAGMA table_info(listings)")}
        isin = "m.isin" if "isin" in fields else "l.isin" if "isin" in listing_fields else "NULL"
        alias = "l.reference_name" if "reference_name" in listing_fields else "NULL"
        return tuple(db.execute(f"""
            SELECT l.symbol, l.mic, l.identity, m.provider, m.name, m.management_flag, m.profile_as_of,
                   m.asset_class, l.range_end, {isin}, {alias}
              FROM listings l JOIN etf_master m USING(listing_id)
             WHERE l.country='KR' AND l.asset_type='ETF' AND l.range_start <= ?
        """, (day,)))


def _counts(rows):
    result = Counter(total=len(rows))
    for name, flag in rows:
        result["active"] += flag == "active"
        result["unknown_style"] += flag not in ("active", "passive")
        if not isinstance(name, str) or not name.strip():
            result["unknown_name"] += 1
            continue
        top, chain = bool(_TOP.search(name)), bool(_CHAIN.search(name))
        result["top"] += top
        result["chain"] += chain
        result["either"] += top or chain
        result["both"] += top and chain
        result["prefix"] += name.upper().startswith("ACE ")
    return result


def _summarize(rows, catalog, day):
    symbols = Counter(row[0] for row in rows)
    registered, own, other = [], [], []
    dates = set()
    for code, mic, identity, provider, name, flag, as_of in rows:
        try:
            if exchange_date(as_of) > day:
                continue
        except ValueError:
            continue
        if (mic != "XKRX" or identity not in ("KRX", "matched") or symbols[code] != 1
                or not isinstance(provider, str) or not provider.strip()):
            continue
        if provider.strip() in _PROVIDERS:
            own.append((name, flag))
            if code in catalog:
                registered.append((name, flag))
        elif code in catalog or (isinstance(name, str) and _ACE.search(name)):
            # An apparent house product with a conflicting provider is not a peer.
            continue
        else:
            other.append((name, flag))
        dates.add(as_of)
    return (tuple(_counts(group) for group in (registered, own, other)),
            sorted(dates), len(rows) - len(own) - len(other))


def _release(desk):
    home = Path(desk.markets.home)
    state = history._state(home)
    audit = state.get("current")
    release = history._accepted_report(home, audit)["release"]
    path = Path(release["source_file"])
    day = exchange_date(release["through"]["KR"])
    with _LOCK:
        fingerprint = _fingerprint(path)
        rows = _profiles(path, release["sha256"], fingerprint, release["snapshot_id"], day, release["updated_utc"])
        if _fingerprint(path) != fingerprint or history._state(home) != state:
            raise ValueError("Market release changed")
    return rows, state, release


def verified_symbols(desk):
    """Include former listings and all ETF classes in the exclusion set, never in a study."""
    home = getattr(getattr(desk, "markets", None), "home", None)
    if not isinstance(home, (Path, str)):
        return frozenset()
    try:
        rows, state, release = _release(desk)
        if not rows or state.get("last_attempt") != state["current"]:
            raise ValueError("No current profile release")
    except _READ_ERRORS as exc:
        raise ValueError("국내 상품코드 확인 보류 · 상품 원본과 최근 검증 결과를 확인하세요.") from exc
    symbols = set()
    for code, mic, identity, provider, name, _, as_of, _, _, isin, alias in rows:
        if (mic != "XKRX" or identity not in ("KRX", "matched")
                or not isinstance(code, str) or not re.fullmatch(r"[0-9]{4}[A-Z0-9][0-9]", code)):
            continue
        try:
            if exchange_date(as_of) > release["through"]["KR"]:
                continue
        except ValueError:
            continue
        issuer = provider.strip() if isinstance(provider, str) else ""
        branded = any(isinstance(text, str) and _ACE.search(text) for text in (name, alias))
        if issuer in _PROVIDERS or (not issuer and branded):
            symbols.add(code)
            if isinstance(isin, str) and re.fullmatch("KR7" + code + "[0-9]{3}", isin):
                symbols.add(isin)
    return frozenset(symbols)


def _load(desk):
    profiles, state, release = _release(desk)
    day = release["through"]["KR"]
    rows = [row[:7] for row in profiles if row[7] == "주식" and row[8] >= day]
    if not rows:
        raise ValueError("No domestic equity profiles")
    return _summarize(rows, desk.catalog, day), state, release


def _cell(group, key):
    count = group["total"]
    missing = group["unknown_style" if key == "active" else "unknown_name"]
    if missing:
        return f'집계 보류<small>미확인 {missing}건</small>'
    if not count:
        return "—"
    return f'{group[key]:,}건 <small>{group[key] / count:.1%}</small>'


def render(desk, params):
    if (not isinstance(params, dict) or params.keys() - {"theme"}
            or params.get("theme", "") not in ("", "light", "dark")):
        raise ValueError("자사 상품 조사는 화면 테마만 지정할 수 있습니다.")
    out = ('<header class="titleline"><div><div class="kicker">브랜드와 상품군 검토</div>'
           '<h1>등록한 ACE 상품은 자사 전체와 얼마나 닮았나?</h1></div></header>')
    try:
        (groups, dates, excluded), state, release = _load(desk)
    except _READ_ERRORS:
        return _page(out + '<div class="notice alert">집계 보류 · 국내 상품 정보와 시세 검증 원본을 확인하세요.</div>',
                     params.get("theme"))
    registered, own, other = groups
    profile_day = "미확인" if not dates else dates[0] if len(dates) == 1 else f"{dates[0]} ~ {dates[-1]}"
    out += (f'<p class="caption">국내 거래소 기준일 {_e(release["through"]["KR"])} · 상품 정보 {_e(profile_day)}'
            f' · 등록 상품 {registered["total"]}/{len(desk.catalog)}건 대조</p>')
    if state.get("last_attempt") != state["current"]:
        out += '<div class="notice alert">최근 갱신 실패 · 직전 검증 자료를 표시합니다.</div>'
    if excluded or len(dates) != 1 or registered["total"] != len(desk.catalog):
        out += (f'<div class="notice alert">전체 비교 보류 · 국내 주식 분류 중 {excluded}건 제외. '
                '운용사와 상장 식별자, 상품 정보 기준일을 확인하세요. 대조 가능한 항목만 표시합니다.</div>')
    elif registered["total"] and not own["unknown_name"]:
        delta = round(100 * (registered["either"] / registered["total"] - own["either"] / own["total"]), 1)
        comparison = ("와 같습니다" if not delta else
                      f'보다 <b>{abs(delta):.1f}%p {"높습니다" if delta > 0 else "낮습니다"}</b>')
        out += ('<p>상품명에 아래 두 표현 중 하나 이상을 쓴 비율은 등록 상품에서 '
                f'자사 전체{comparison}. 자사 전체에 등록 상품이 포함됩니다.</p>')
    headings = ("국내 주식 분류", *(f'{name} {g["total"]:,}건' for name, g in zip(
        ("등록 ACE", "자사", "타사"), groups, strict=True)))
    labels = (("액티브 분류", "active"), ("TOP과 숫자 뒤에 Plus 또는 +", "top"),
              ("Value Chain", "chain"), ("두 표현 중 하나 이상", "either"))
    out += _table(headings, [(text, *(_cell(g, key) for g in groups)) for text, key in labels])
    out += ('<p>상품 담당자는 대표 기업을 고르는 기준과 나머지 종목의 역할을 출시 당시 설명서에서 대조하세요. '
            '상품명만으로 고객 선호나 설계 효과를 판단할 수 없습니다. <b>이 집계는 신상품 실험에 쓰지 않습니다.</b></p>')
    detail = ('<p>국내 거래소 기준일에 상장 기간이 겹치는 주식 분류 ETF 중 운용사가 한국투자신탁운용인 상품을 자사로 분류했습니다. '
              '등록 상품은 종목코드로 대조했습니다. 롱온리 적합성은 별도 확인이 필요합니다.</p>'
              '<p>각 열의 전체 상장 건수가 분모입니다. 원본 상품명에서 대소문자와 단어 사이 공백을 무시합니다. '
              '마지막 행에서는 두 표현을 함께 쓴 상품을 한 번만 셉니다.</p>')
    if own["total"] and not own["unknown_name"]:
        detail += f'<p>자사 원본 상품명이 ‘ACE ’로 시작한 경우는 {own["prefix"]}건입니다.</p>'
    if other["total"] and not other["unknown_name"]:
        detail += f'<p>타사에서 두 표현을 함께 쓴 상품은 {other["both"]}건입니다.</p>'
    detail += (f'<p class="caption">시세 검증 {_e(state["current"])} · 자료 버전 {_e(release["snapshot_id"])}'
               f' · 원본 갱신 {_e(release["updated_utc"])} · 과거 자료 재현</p>')
    return _page(out + _details("분류 기준과 자료 버전", detail), params.get("theme"))
