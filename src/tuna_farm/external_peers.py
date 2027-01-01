"""Shared, read-only comparison of third-party product designs and local closing prices."""

import sqlite3
from functools import lru_cache
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

from . import history, lab_log, peer_study
from .history_render import _details, _e, _page, _ratio, _section, _table
from .history_source import _fingerprint

# Explicitly selected external references. A newly added pilot pairing is not
# automatically eligible. Never index the pairing key, internal fit or examples.
_BRANDS = {
    "091160.XKRX": "KODEX", "390390.XKRX": "KODEX", "490090.XKRX": "TIGER",
    "0224D0.XKRX": "KIWOOM", "485690.XKRX": "RISE", "479620.XKRX": "SOL",
    "0041D0.XKRX": "KODEX", "494410.XKRX": "PLUS", "472720.XKRX": "TRUSTON",
    "463050.XKRX": "TIME", "DRAM.BATS": "라운드힐", "SMH.XNAS": "반에크",
    "MAGS.BATS": "라운드힐", "SOXX.XNAS": "아이셰어즈", "SKYY.XNAS": "퍼스트 트러스트",
    "SEMI.ARCX": "컬럼비아", "CHAT.ARCX": "라운드힐", "CGGR.ARCX": "캐피털 그룹",
    "SYLD.BATS": "캠브리아", "XBI.ARCX": "스테이트 스트리트",
}
_LOCK = Lock()
_WINDOW = 20


def _profiles():
    profiles = {}
    for pair in peer_study.catalog().values():
        for item in pair:
            key = item["code"] + "." + item.get("mic", "XKRX")
            brand = _BRANDS.get(key)
            if not brand or not item["name"].startswith(brand + " "):
                continue
            url = urlsplit(item["url"])
            if url.scheme != "https" or not url.hostname or url.username or url.password:
                continue
            profile = {k: item[k] for k in ("name", "style", "method", "fee_label", "fee_pct", "as_of", "url")}
            if key in profiles and profiles[key] != profile:
                raise ValueError("Conflicting reference versions")
            profiles[key] = profile
    return profiles


def _observation(row):
    """Keep the native exchange calendar. Never bridge listings or fill gaps."""
    kr = row["identifier"].endswith(".XKRX")
    if (row.get("asset_type") != "ETF" or
            (row.get("country"), row.get("currency")) != (("KR", "KRW") if kr else ("US", "USD"))):
        return {"issue": "상장 구간·거래 통화 확인 필요"}
    obs = row["observations"]
    valid = [r for r in obs if r["adjusted_close_usable"] and not r["flags"] & (8 | 16)]
    coverage = f"수정종가 {len(valid)}/{_WINDOW + 1}개"
    if len(valid) != _WINDOW + 1:
        return {"issue": f"수익률 보류<small>{coverage} · 누락, 거래량 또는 종목 식별 확인</small>"}
    if not row["split_covered"] or any("cash" in msg for msg in row["issues"]):
        return {"issue": f"수익률 보류<small>{coverage} · 분할·분배금 이력 확인</small>"}
    change = (valid[-1]["adjusted_close"] / valid[0]["adjusted_close"] - 1) * 100
    return {"start": valid[0]["trade_date"], "end": valid[-1]["trade_date"], "change": change,
            "coverage": coverage, "multiple": row["vs_prior_median"], "listing": row["listing_id"]}


@lru_cache(maxsize=2)
def _quotes(home, audit, digest, snapshot_id, fingerprint, ids):
    # One digest check for the entire selection. Search text never reaches a data source.
    result = history.screen(home=home, identifiers=ids, lookback=_WINDOW, audit_id=audit)
    if result["warnings"] or result["sha256"] != digest or result["snapshot_id"] != snapshot_id:
        raise ValueError("Unconfirmed price release")
    return {row["identifier"]: _observation(row) for row in result["items"]}


def _market(home, ids):
    state = history._state(home)
    audit = state.get("current")
    if not audit or state.get("last_attempt") != audit:
        raise ValueError("Missing or stale release")
    release = history._accepted_report(home, audit)["release"]
    path = Path(release["source_file"])
    with _LOCK:
        fingerprint = _fingerprint(path)
        rows = _quotes(home, audit, release["sha256"], release["snapshot_id"], fingerprint, ids)
        if _fingerprint(path) != fingerprint or history._state(home) != state:
            raise ValueError("Price release changed")
    source = f'시세 검증 {_e(audit)} · 자료 버전 {_e(release["snapshot_id"])} · 갱신 {_e(release["updated_utc"])}'
    return rows, f'<p class="caption">{source}</p>', audit


def _observations(desk, profiles):
    try:
        return _market(desk.markets.home, tuple(sorted(profiles)))
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        return {}, '<div class="notice alert">시세 대조 보류 · 최근 시세 검증과 원본 파일을 확인하세요.</div>', None


def _quote(row):
    if not row:
        return "시세 확인 보류"
    if "issue" in row:
        return row["issue"]
    return (f'<b>{row["change"]:+.2f}%</b><small>{_e(row["start"])} ~ {_e(row["end"])}</small>'
            f'<small>{row["coverage"]} · 거래량 {_ratio(row["multiple"])}</small>')


def _row(key, item, quotes):
    name = (f'<a class="blue" href="{_e(item["url"])}" target="_blank" rel="noopener noreferrer">'
            f'{_e(item["name"])}</a><small>{_e(key)} · {_e(item["style"])}</small>')
    cost = "비용 미확인" if item["fee_pct"] is None else f'{_e(item["fee_label"])} {item["fee_pct"]:g}%'
    date = _e(item["as_of"]) if item["as_of"] else '<span class="warn">자료 기준일 미표기</span>'
    return name, _e(item["method"]), f'{cost}<small>{date}</small>', _quote(quotes.get(key))


def _hypothesis(key, item):
    if key in {"390390.XKRX", "SMH.XNAS", "SOXX.XNAS", "0224D0.XKRX", "479620.XKRX", "091160.XKRX", "DRAM.BATS"}:
        return ("반도체 공정별로 비중을 나누면 특정 고객에 대한 매출 의존도가 낮아질까?",
                "같은 종목군의 동일비중안과 비교합니다. 장비와 제조 기업의 주요 고객이 같다면 분산 효과가 사라질 수 있습니다.")
    if key in {"SYLD.BATS", "472720.XKRX"}:
        return ("배당과 자사주 순매입을 함께 보면 주주환원의 지속성을 더 잘 설명할까?",
                "배당만 보는 안과 업종 비중을 맞추고 일회성 매입을 제외해도 차이가 남는지 확인합니다.")
    if item["style"] == "액티브":
        return ("운용역의 기업 선별이 업종 구성만으로 얻기 어려운 투자 효과를 만들까?",
                "같은 업종 비중의 단순 대안과 대조합니다. 비용을 빼거나 성장주 노출을 맞추면 차이가 사라질 수 있습니다.")
    return ("같은 테마에서 기업별 비중 상한을 낮추면 위험이 분산될까?",
            "기존 비중안과 비교합니다. 기업 수가 늘어도 같은 업종에 쏠리거나 조정 비용이 커질 수 있습니다.")


def opportunities(desk):
    """Recompute screening prompts on each release. No save, model or journal read."""
    profiles = _profiles()
    quotes, source, audit = _observations(desk, profiles)
    out = _section("시장에서 찾은 질문", "자동 갱신 · 검토 전 · 저장되지 않음")
    out += ('<p>시장별로 마지막 거래량이 직전 20거래일 중앙값에 비해 가장 큰 상품을 한 건씩 살펴봅니다. '
            '하루의 거래량은 순유입이나 투자 수요를 입증하지 않습니다.</p>')
    rows = []
    for domestic, market in ((True, "국내 · KRW"), (False, "미국 · USD")):
        keys = [k for k in profiles if k.endswith(".XKRX") == domestic]
        valid = [k for k in keys if quotes.get(k, {}).get("multiple") is not None]
        coverage = f'{market} · {len(valid)}/{len(keys)}건'
        if not valid:
            rows.append((coverage, "관측 보류", "수정종가 21개와 분할 이력, 거래량 비교 기준을 확인하세요."))
            continue
        key = max(sorted(valid), key=lambda k: quotes[k]["multiple"])
        quote, item = quotes[key], profiles[key]
        question, check = _hypothesis(key, item)
        ref = "OBS-" + lab_log.digest([audit, key, quote, item, question, check])[:16]
        observation = (f'<b>{_e(item["name"])}</b><small>{_e(key)} · {_e(quote["start"])} ~ {_e(quote["end"])}</small>'
                       f'거래량 {_ratio(quote["multiple"])} · 수정종가 수익률 {quote["change"]:+.2f}%')
        proposal = (f'<b>{_e(question)}</b><p>{_e(check)}</p>'
                    f'<small>관찰 근거 ID　<code class="ref-id">{ref}</code></small>')
        rows.append((coverage, observation, proposal))
    return (out + _table(("관측 가능 범위", "시장 관찰", "가설과 반례"), rows, prose=(1, 2)) + source
            + '<p class="caption">선별한 타사 자료만 조사합니다. 거래가 하루에 몰렸는지 먼저 확인하세요. '
              '제안에 인용할 때는 관찰 근거 ID와 함께 상품명, 기간, 검증 버전을 남기세요.</p>')


def render(desk, params):
    """Search design references without selecting a fund, idea, experiment or account."""
    if (params.keys() - {"peer", "theme"} or params.get("theme", "") not in ("", "light", "dark")
            or not isinstance(params.get("peer", ""), str) or len(params.get("peer", "")) > 128
            or "\0" in params.get("peer", "")):
        raise ValueError("Check peer search and theme")
    terms = [q.strip().casefold() for q in params.get("peer", "").split(",") if q.strip()]
    profiles = _profiles()
    selected = {k: p for k, p in profiles.items() if not terms or any(
        term in " ".join((k, p["name"], p["style"], p["method"])).casefold() for term in terms)}
    out = ('<header class="titleline"><div><div class="kicker">시장·전략 비교</div>'
           '<h1>국내 대안과 해외 참고 상품</h1></div>'
           f'<small>타사 자료 {len(selected)} / {len(profiles)}건 · {peer_study.RESEARCH_DATE} 조사</small></header>'
           '<p>상품명, 코드, 운용 방식이나 선정 기준으로 찾으세요. 여러 후보는 쉼표로 구분합니다. '
           '예를 들어 <b>390390, SMH, SOXX</b>를 입력하면 반도체 상품 세 개를 함께 볼 수 있습니다.</p>')
    if not selected:
        return _page(out + '<div class="empty">일치하는 조사 자료가 없습니다. 검색어를 지우면 전체 목록이 보입니다.</div>',
                     params.get("theme"))
    quotes, source, _ = _observations(desk, profiles)
    out += source
    if {"390390.XKRX", "SMH.XNAS"} <= selected.keys():
        out += ('<div class="notice"><b>같은 설계를 중복해 세고 있나요?</b>　KODEX 미국반도체와 반에크 반도체 ETF의 '
                '자료에 같은 지수명이 나옵니다. 별개 전략으로 세기 전에 당시 지수 버전과 수익률 기준을 대조하세요.</div>')
    for domestic, heading, currency in ((True, "국내 상장 대안", "KRW"), (False, "미국 상장 참고 상품", "USD")):
        rows = [_row(k, p, quotes) for k, p in selected.items() if k.endswith(".XKRX") == domestic]
        if rows:
            out += _section(heading, f'{len(rows)}건 · {currency} · 현지 {_WINDOW}거래일')
            out += _table(("상품과 원문", "선정·비중 기준", "비용과 자료일", "시장가격 수익률"), rows, prose=(1,))
    out += ('<p class="caption">현지 통화 수정종가로 계산했습니다. 국내와 미국의 거래일, 마감 시각과 비용 정의가 달라 '
            '통합 순위를 매기지 않습니다. 거래량은 마지막 날과 직전 20거래일 중앙값의 비율입니다. 순유입이나 수요를 뜻하지 않습니다.</p>')
    out += _details("새 가설을 세우기 전에",
                    '<p>같은 투자자 목적을 충족하는 대안을 골라 편입 기준, 비중, 변경 주기 중 한 가지만 바꿔 보세요. '
                    '집중도가 낮아져도 거래비용이 늘면 투자자가 얻는 이점이 사라질 수 있습니다.</p>'
                    '<p>선별한 자료만 표시합니다. 원문 날짜가 다르거나 없으면 당시 방법론을 다시 확인하세요. '
                    '상장 이력과 운용사, 롱온리 적합성을 확인한 뒤 독립적인 종목군으로 검증하세요.</p>')
    return _page(out, params.get("theme"))
