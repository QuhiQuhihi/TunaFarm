"""Local, dated comparisons from cited theme records. Never register a fund, trial or review."""
import json
import os
import re
from pathlib import Path
from uuid import uuid4

from . import idea_inbox, lab_log, proposal_score, theme_market, theme_replay
from .analysis import instant
from .workspace import load


def _symbols(case):
    return [s for s in (*case["owns"], *case["excluded"], *case.get("local", []),
                        case["us"], case["kr"], case["parent"]) if s != "-"]


def _read(home, cases, start, end):
    requested = sorted({s for c in cases for s in _symbols(c)})
    inventory = theme_market.inventory(symbols=requested, home=home)
    approved = {}
    for symbol in requested:
        rows = [r for r in inventory if r["symbol"] == symbol and r["range_start"] <= start
                and r["range_end"] >= end and r["identity"] in ("matched", "KRX")]
        if len(rows) == 1:
            approved[symbol] = rows[0]
    if not approved:
        raise ValueError("검증 가능한 상장 기록이 없습니다.")
    audit, = {r["audit_id"] for r in approved.values()}
    market = theme_market.read([r["listing_id"] for r in approved.values()], start=start, end=end, home=home,
                               audit_id=audit)
    if market["audit_id"] != audit or market["end"] != end:
        raise ValueError("시세 버전과 거래일을 확인하세요.")
    items, prices = {}, {}
    for listing_id, row in market.pop("items").items():
        key = row["symbol"]
        if approved[key]["listing_id"] != listing_id:
            raise ValueError("상장 식별자가 바뀌었습니다.")
        items[key] = {k: row[k] for k in ("symbol", "listing_id", "identifier", "asset_type", "country", "currency",
                                           "name", "provider", "asset_class", "profile_as_of", "raw_name")}
        for p in row["observations"]:
            if p["usable"]:
                prices.setdefault(p["trade_date"], {})[key] = p["adjusted_close"]
    return market, items, prices


def _measure(market, items, prices, symbols, country, fund):
    currency = "USD" if country == "US" else "KRW"
    for symbol in symbols:
        item = items.get(symbol)
        if (not item or item["country"] != country or item["currency"] != currency or
                (fund and (item["asset_type"] != "ETF" or item["asset_class"] not in ("주식", "Equity"))) or
                (not fund and item["asset_type"] not in ("Stock", "DR"))):
            return {"status": "withheld", "diagnostics": [f"{symbol} · 종목과 통화, 상장 기간 대사 필요"]}
    dates = market["calendars"][country]
    result = theme_replay.observe(dates, prices, symbols)
    result["currency"] = currency
    return result


def _delta(left, right):
    if (left and right and left["status"] == right["status"] == "ok" and left["currency"] == right["currency"]
            and left["dates"] == right["dates"]):
        return left["return_pct"] - right["return_pct"]
    return None


def _study(case, market, items, prices):
    studies = {}
    if case["owns"] and not case["references"]:
        raise ValueError("종목군 출처가 없습니다.")
    for key in ("owns", "excluded", "us", "kr", "parent"):
        if key == "parent" and case["us"] == "-" and not case["owns"]:
            continue
        if not case[key] or case[key] == "-":
            continue
        fund = key not in ("owns", "excluded")
        studies[key] = _measure(market, items, prices, [case[key]] if fund else case[key],
                                 "KR" if key == "kr" else "US", fund)
    for code in case.get("local", []):
        studies[code] = _measure(market, items, prices, [code], "KR", False)
    if case["owns"]:
        main, other = "owns", "us"
        label = f'미국 {len(case["owns"])}개 평균'
    elif "us" in studies:
        main, other = "us", "parent"
        label = case["us"]
    else:
        return studies, "종목군 검증 보류"
    if studies[main]["status"] != "ok":
        return studies, "관측 보류 · 원본 확인"
    headline = f'{label} {studies[main]["return_pct"]:+.2f}%'
    gap = _delta(studies[main], studies.get(other))
    if gap is not None:
        headline += f" · {case[other]} 대비 {gap:+.2f}%p"
    return studies, headline


def _proposal(case):
    return {"title": case["name"], "investor_value": case["investor"], "reference": case["difference"],
            "rule": case["construction"], "counterargument": case["contrary"], "demand": case["demand"],
            "next_check": case["issue"] + " " + case["next"], "market": case["market"], "assets": case["assets"]}


def build(desk, spec):
    if desk.personal or not desk.team_home:
        raise ValueError("비공개 연구 폴더가 필요합니다.")
    cases = spec["cases"]
    codes = [c["code"] for c in cases]
    if (not cases or len(codes) != len(set(codes)) or len({c["source_id"] for c in cases}) != len(cases)
            or not all(re.fullmatch("T[0-9]{2}", key) for key in codes)):
        raise ValueError("후보 번호 또는 원본이 중복됐습니다.")
    sources = {s["source_id"]: s for s in idea_inbox.read(desk.inbox_path)}
    guide = spec["guide"]
    policy = sources[guide["source_id"]]
    if (policy["kind"] != "task" or policy["url"] != guide["url"]
            or instant(guide["edited_at"]).replace(microsecond=0) != instant(policy["edited_at"]).replace(microsecond=0)):
        raise ValueError("노션 지침서 버전을 다시 확인하세요.")
    market, items, prices = _read(desk.markets.home, cases, spec["start"], spec["end"])
    results = []
    for case in cases:
        source = sources[case["source_id"]]
        if (source["kind"] != "theme" or source["title"] != case["title"]
                or instant(source["edited_at"]).date().isoformat() >= spec["start"]
                or case.get("source_version") != source["version"]):
            raise ValueError("인용한 테마와 검토 기준일을 대조하세요.")
        for ref in case["references"]:
            idea_inbox._metadata({"title": ref["title"], "url": ref["url"]})
            if instant(ref["edited_at"]).date().isoformat() >= spec["start"]:
                raise ValueError("관측 전 자료인지 확인하세요.")
        studies, headline = _study(case, market, items, prices)
        score = proposal_score.total(case["ratings"])
        row = {**case, "source": source, "status": source["status"], "proposal": _proposal(case),
               "score": score, "band": proposal_score.band(score), "headline": headline, "observations": studies,
               "replay": studies.get("owns") if studies.get("owns", {}).get("status") == "ok" else None}
        results.append(row)
    meta = {k: market[k] for k in ("audit_id", "audit_status", "snapshot_id", "sha256", "first_seen_at", "updated_utc")}
    body = {"method": "theme-observation-v1", "start": spec["start"], "as_of": spec["end"], "market": meta,
            "instruments": items, "guide": {**guide, "version": policy["version"]}, "cases": results}
    return {**body, "id": lab_log.digest(body), "created_at": lab_log.now()}


def verify(batch):
    data = {k: v for k, v in batch.items() if k not in ("id", "created_at")}
    if lab_log.digest(data) != batch["id"] or batch["method"] != "theme-observation-v1":
        raise ValueError("검토본의 내용과 버전을 대조하세요.")
    return batch


def save(desk, batch):
    """Publish immutable content first, then atomically change only the private view pointer."""
    if desk.personal or not desk.team_home:
        raise ValueError("비공개 검토본만 지원합니다.")
    folder = Path(desk.team_home) / "theme-review"
    verify(batch)
    pointer = idea_inbox._private_path(folder / "current")
    path = idea_inbox._private_path(folder / (batch["id"] + ".json"))
    path.parent.mkdir(exist_ok=True, parents=True)
    if path.exists():
        batch = verify(load(path.read_text(encoding="utf8")))
        if path.stem != batch["id"]:
            raise ValueError("검토본의 파일명을 확인하세요.")
    else:
        with path.open("x", encoding="utf8") as stream:
            json.dump(batch, stream, ensure_ascii=False, allow_nan=False)
    tmp = pointer.with_name(uuid4().hex + ".tmp")
    tmp.write_text(batch["id"], encoding="ascii")
    os.replace(tmp, pointer)
    return batch
