"""Retrospective ACE creation files around published dates. No time-of-day inferred."""

import hashlib
import json
from datetime import UTC, datetime, timedelta, timezone
from math import fsum
from pathlib import Path

from .ace_disclosure import _basket, _fetch_ace
from .analysis import instant
from .fund_monitor import _digest
from .workspace import load, save

_KST = timezone(timedelta(hours=9))
_ACE = "https://www.aceetf.co.kr/cs/notice/"
# Dates in published notices are navigation anchors only, never a trading calendar.
NOTICES = {
    "469150": (
        ("ACE 7563", "2026-12-09", "2026-12-14", "운용사 반영일 · 종목 교체 공지", _ACE + "7563"),
    ),
    "446770": (
        ("ACE 7202", "2026-10-22", "2026-11-05", "운용사 반영일 · 정기 리밸런싱", _ACE + "7202"),
    ),
    # No verified notice for these funds in this capture. Do not infer one from basket changes.
    "0279G0": (),
    "0252V0": (),
    "483340": (
        ("ACE 4781", "2025-12-02", "2025-12-04", "긴급 리밸런싱 · 구성종목 파일 반영 예정일", _ACE + "4781"),
    ),
    "483320": (),
    "483330": (),
    "0127P0": (),  # ACE 6342 announced a change of index name and provider only.
    "494330": (
        ("ACE 7564", "2026-12-09", "2026-12-14", "비교지수 반영일 · 종목 교체 공지", _ACE + "7564"),
    ),
    "0221Z0": (),
    "0155M0": (
        ("ACE 7223", "2026-10-27", "2026-11-02", "운용사 반영일 · 종목 교체 없음", _ACE + "7223"),
        ("ACE 6602", "2026-07-28", "2026-08-03", "운용사 반영일 · 종목 교체 공지", _ACE + "6602"),
    ),
    "0087F0": (
        ("Solactive 71788", "2026-10-21", "2026-11-05", "비교지수 변경일 · 지수 개장 기준",
         "https://www.solactive.com/announcements/71788"),
    ),
    "435040": (
        ("ACE 5383", "2026-03-05", "2026-03-12", "운용사 반영일", _ACE + "5383"),
    ),
}


def _read_day(folder, fund, date, fetch):
    code = fund["issuer_fund_id"]
    url = f"https://papi.aceetf.co.kr/api/funds/{code}/pdf?page=1&size=1000&std_dt={date.replace('-', '')}"
    path = folder / (date + ".json")
    receipt = folder / (date + ".source.json")
    if fetch:
        body = _fetch_ace(url, "https://www.aceetf.co.kr/fund/" + code)
        _basket(load(body.decode("utf-8-sig")), date)
        info = {"url": url, "retrieved_at": datetime.now(UTC).isoformat(), "sha256": hashlib.sha256(body).hexdigest()}
        folder.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(body)
        save(receipt, json.dumps(info, indent=2))
    info = load(receipt.read_text(encoding="utf-8"))
    body = path.read_bytes()
    if (set(info) != {"url", "retrieved_at", "sha256"} or info["url"] != url
            or info["sha256"] != hashlib.sha256(body).hexdigest()
            or instant(info["retrieved_at"]) > datetime.now(UTC)
            or instant(info["retrieved_at"]).astimezone(_KST).date().isoformat() < date):
        raise ValueError("Invalid ACE creation file provenance")
    raw = load(body.decode("utf-8-sig"))
    rows = _basket(raw, date)
    return {"date": date, "source": info, "count": len(rows), "weight": fsum(r["weight"] for r in rows),
            "prices": next(x for x in fund["nav"] if x["date"] == date)}, {r["security_id"]: r for r in rows}


def _compare(left, right):
    changes = []
    for sid in sorted(left.keys() | right.keys()):
        before, after = left.get(sid), right.get(sid)
        move = None if not (before and after) else after["weight"] - before["weight"]
        changes.append({"security_id": sid, "name": (after or before)["name"],
                        "before": before, "after": after, "delta": move,
                        "status": "paired" if before and after else "before_only" if before else "after_only"})
    return sorted(changes, key=lambda r: (r["delta"] is not None, -abs(r["delta"] or 0)))


def _window(folder, fund, notice, fetch):
    name, published, anchor, meaning, url = notice
    sessions = {x["date"] for x in fund["nav"]} - set(fund["market_check"]["off_calendar"])
    before = max(d for d in sessions if d < anchor)
    after = min(d for d in sessions if d > anchor)
    if any(before <= d <= after for d in fund["market_check"]["missing_nav"]):
        raise ValueError("Incomplete NAV window around the selected notice")
    first, left = _read_day(folder, fund, before, fetch)
    last, right = _read_day(folder, fund, after, fetch)
    rows = _compare(left, right)
    return {"notice": name, "published": published, "anchor": anchor, "meaning": meaning, "url": url,
            "before": first, "after": last, "rows": rows, "paired": len(left.keys() & right.keys()),
            "paired_weight_before": fsum(left[k]["weight"] for k in sorted(left.keys() & right.keys())),
            "paired_weight_after": fsum(right[k]["weight"] for k in sorted(left.keys() & right.keys()))}


def evidence(run, folder: Path, *, fetch=False):
    if run["scope"] != "public" or run["stale"] or run["history_stale"]:
        raise ValueError("Select a verified public ACE snapshot")
    funds = run["funds"]
    if not funds or any(ticker not in NOTICES or fund["fund_id"] != ticker for ticker, fund in funds.items()):
        raise ValueError("Select supported ACE funds with matching identifiers")
    result = {}
    for ticker, fund in funds.items():
        base = {k: fund[k] for k in ("fund_id", "fund_name", "strategy", "isin", "currency", "issuer_fund_id",
                                     "benchmark_id", "benchmark_name", "hedge_policy", "snapshot_date")}
        windows = [_window(folder / ticker, fund, notice, fetch) for notice in NOTICES[ticker]]
        data = {**base, "run_id": run["run_id"], "ace_sha256": run["sha256"], "ace_as_of": run["as_of"],
                "market_audit": fund["market_check"]["audit_id"], "data_kind": "historical",
                "retrospective_only": True, "windows": windows}
        result[ticker] = {**data, "evidence_sha256": _digest(data)}
    return result
