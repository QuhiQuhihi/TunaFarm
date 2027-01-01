"""Retrospective comparisons. Method notices and competitors are not causal controls."""

import sqlite3
from contextlib import closing
from math import isfinite
from pathlib import Path

from . import peer_study, postlaunch_performance
from .ace_disclosure import _FUNDS
from .history import _accepted_report, _state, _watchlist
from .history_source import _fingerprint, exchange_date
from .issuer_risk import _verify

_EVENT_INTERVALS = 20


def _profile(product):
    return {k: product[k] for k in ("name", "code", "url", "method", "fit", "as_of", "currency")}


def _valid(product, day, currency):
    dates, prices = product["dates"], product["prices"]
    return (not product["issue"] and product["currency"] == currency and len(dates) == len(prices)
            and len(dates) > 1 and dates == sorted(set(dates)) and dates[-1] == day
            and all(isfinite(p) and p > 0 for p in prices))


def _foreign(product, day):
    result = {**_profile(product), "start": None, "end": None, "return": None, "loss": None,
              "issue": product["issue"] or "미국 거래일·수정종가 확인 필요"}
    if _valid(product, day, "USD"):
        result.update(start=product["dates"][0], end=day, issue="", **peer_study._stats(product["prices"]))
    return result


def _compare(study, conflicts):
    ace, peer = study["products"][:2]
    dates, day, n = ace["dates"], study["day"], study["window"]
    empty = {"full": None, "early": None, "late": None}
    if study["issue"]:
        return {**empty, "issue": study["issue"]}
    if (n < 20 or not _valid(ace, day, "KRW") or not _valid(peer, day, "KRW")
            or dates != peer["dates"] or len(dates) != n + 1 or conflicts.intersection(dates)):
        return {**empty, "issue": "국내 두 상품의 공통 거래일과 원화 수정종가를 확인하세요."}

    def interval(start, stop):
        a, b = (peer_study._stats(row["prices"][start:stop+1]) for row in (ace, peer))
        return {"start": dates[start], "end": dates[stop], "ace": a["return"], "peer": b["return"],
                "gap": a["return"] - b["return"], "ace_loss": a["loss"], "peer_loss": b["loss"]}

    return {"full": interval(0, n), "early": interval(0, n//2), "late": interval(n//2, n), "issue": ""}


def _entry(db, through, peer_id, fund):
    day = fund["snapshot_date"]
    item, _, issue = next(_watchlist(db, through, day, (), (peer_id,), None, "ETF"))
    if issue or item["asset_type"] != "ETF" or item["country"] != "KR" or item["currency"] != "KRW" or (
            item["identity"] not in ("matched", "KRX", "exchange_match", "confirmed_rename", "latest_metadata")):
        return None
    records = db.execute("""
        SELECT listing_date FROM etf_master WHERE listing_id=? AND identifier=? AND country='KR'
          AND currency='KRW' AND listing_date <= ? AND listing_date = date(listing_date, '+0 days')
    """, (item["listing_id"], peer_id, day)).fetchall()
    if len(records) == 1:
        return exchange_date(records[0][0])
    return None


def _event(db, through, fund, event, conflicts):
    day = event["effective"]
    result = {"effective": day, "category": event["category"], "before": None, "after": None,
              "issue": "ETF 반영일과 앞뒤 20거래일 시세를 확인하세요."}
    if not day or not fund["listing_date"] <= day <= fund["snapshot_date"]:
        return result
    item, _, issue = next(_watchlist(db, through, day, (fund["market_check"]["listing_id"],), (), None, "ETF"))
    if (issue or item["identifier"] != fund["fund_id"] + ".XKRX" or item["country"] != "KR"
            or item["currency"] != "KRW" or item["asset_type"] != "ETF"
            or item["identity"] not in ("matched", "KRX", "exchange_match", "confirmed_rename", "latest_metadata")):
        return {**result, "issue": "반영일의 ACE 상장 종목 확인 필요"}
    dates = [r[0] for r in db.execute("""
        SELECT trade_date FROM trading_calendar WHERE country='KR' AND trade_date BETWEEN ? AND ?
        ORDER BY trade_date
    """, (max(item["range_start"], fund["listing_date"]), min(item["range_end"], fund["snapshot_date"])))]
    if day not in dates:
        return result
    mid, n = dates.index(day), _EVENT_INTERVALS
    if mid < n or mid + n >= len(dates):
        return result
    # Anchor both paths on the disclosed ETF application day's close, not the index announcement.
    paths = [postlaunch_performance._period(db, item, sample, sample[-1], None, conflicts)
             for sample in (dates[mid-n:mid+1], dates[mid:mid+n+1])]
    for path in paths:
        if path["status"] != "ok":
            return {**result, "issue": path["reason"]}
    before, after = ({k: row[k] for k in ("start", "end", "return", "loss")} for row in paths)
    return {**result, "issue": "", "before": before, "after": after}


def review(history, fund, window, methods):
    ticker, check = fund["fund_id"], fund["market_check"]
    if (fund["scope"] != "public" or "records_sha256" in fund or fund["currency"] != "KRW"
            or fund["history_stale"] or fund["stale"] or type(window) is not int or window not in peer_study.WINDOWS
            or _FUNDS.get(ticker) != tuple(fund[k] for k in (
                "issuer_fund_id", "isin", "strategy", "benchmark_id", "benchmark_name"))
            or methods["benchmark"] != fund["benchmark_name"] or methods["as_of"] > fund["snapshot_date"]):
        raise ValueError("ACE 공개 상품·지수·기준일 확인 필요")
    home = Path(history).resolve()
    state = _state(home)
    if not state.get("current") or state["current"] != state.get("last_attempt"):
        raise ValueError("시세 등록 상태 확인 필요")
    release = _accepted_report(home, check["audit_id"])["release"]
    if release["snapshot_id"] != check["market_snapshot_id"] or fund["snapshot_date"] > release["through"]["KR"]:
        raise ValueError("시세 원본 버전과 기준일 확인 필요")
    path = Path(release["source_file"]).resolve()
    before = _fingerprint(path)
    _verify(path, release["sha256"], before, release["snapshot_id"])
    study = peer_study.study(home, fund, window, 1)
    _, kr, us = study["products"]
    conflicts = set(check["mismatches"]) | set(check["unconfirmed_closes"])
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        listed = _entry(db, release["through"], kr["id"], fund)
        events = [_event(db, release["through"], fund, e, conflicts) for e in methods["events"]
                  if e["method_change"] is True and e["announced"] <= methods["as_of"]]
    if before != _fingerprint(path) or state != _state(home):
        raise ValueError("조회 중 시세 자료 변경")
    entry = "상장일 확인 필요"
    if listed:
        start = fund["listing_date"]
        entry = "ACE 상장 후 진입" if listed > start else "ACE와 동시 상장" if listed == start else "ACE보다 먼저 상장"
    return {"window": window, "ref": study["ref"], **_compare(study, conflicts),
            "domestic": {**_profile(kr), "listing_date": listed, "entry": entry},
            "foreign": _foreign(us, study["day"]), "events": events,
            "note": "현재 선정한 경쟁 상품과 과거 원화 수정종가를 비교했습니다. 차이는 ACE 수익률에서 국내 경쟁 상품 "
                    "수익률을 뺀 값입니다. 미국 상품은 달러 기준입니다. ETF 반영일 종가 전후 20거래일의 성과 차이만으로 "
                    "지수 변경 효과를 판단할 수 없습니다."}
