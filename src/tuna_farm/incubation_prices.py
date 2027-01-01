"""Extend the frozen ACE research universe using only subsequent accepted releases."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta, timezone
from math import isfinite
from pathlib import Path
from urllib.request import urlopen
from xml.etree import ElementTree

from . import fund_monitor, index_baskets, index_prices, issuer_research, lab_log
from .ace_disclosure import _FUNDS
from .analysis import instant
from .history import _accepted_report, _state
from .history_source import _fingerprint, exchange_date
from .issuer_risk import _verify
from .workspace import load

_ECB = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml"
_KST = timezone(timedelta(hours=9))


def _fx_rates(doc):
    captured = instant(doc["captured"])
    if doc["url"] != _ECB or captured > datetime.now(UTC):
        raise ValueError("ECB 출처 또는 수집 시각 확인 필요")
    rates = {}
    for node in ElementTree.fromstring(doc["xml"]).iter():
        if "time" not in node.attrib:
            continue
        day = exchange_date(node.attrib["time"])
        each = [c for c in node if c.get("currency") in ("KRW", "USD")]
        pairs = {c.get("currency"): float(c.attrib["rate"]) for c in each}
        if (day in rates or day > captured.astimezone(UTC).date().isoformat() or len(each) != 2
                or len(pairs) != 2 or not all(isfinite(v) and v > 0 for v in pairs.values())):
            raise ValueError("ECB 환율 날짜·통화·값 확인 필요")
        rates[day] = pairs["KRW"] / pairs["USD"]
    if not rates:
        raise ValueError("ECB 환율 없음")
    return rates


def _fx(home, start, end):
    # Never replace the Phase 8/9 file. Keep the first observed vintage of each later fixing.
    rates = issuer_research.rates(home, start)
    sources = {}
    for path in sorted((Path(home) / "fx10").glob("*.json")):
        doc = load(path.read_text(encoding="utf-8"))
        if path.stem != lab_log.digest(doc):
            raise ValueError("ECB 환율 수집본 변경")
        for day, value in _fx_rates(doc).items():
            if day > end:
                continue
            if day in rates and value != rates[day]:
                raise ValueError("ECB 환율 정정 확인 필요")
            if day > start and (day not in sources or instant(doc["captured"]) < instant(sources[day]["captured"])):
                sources[day] = {"captured": doc["captured"], "digest": path.stem}
                rates[day] = value
    return rates, sources


def capture_fx(home):
    """Explicitly archive the ECB 90-day XML. Reads of the workspace never use the network."""
    with urlopen(_ECB, timeout=20) as response:
        if response.geturl() != _ECB:
            raise ValueError("ECB 환율 주소 변경")
        xml = response.read(1_000_000).decode("utf-8")
    doc = {"url": _ECB, "xml": xml, "captured": datetime.now(UTC).isoformat()}
    new = _fx_rates(doc)
    end = max(new)
    # A refreshed Phase 8 file is not a timestamped receipt for a forward fixing.
    # Deduplicate only against observations captured by this append-only archive.
    base = issuer_research.rates(home, end)
    known, _ = _fx(home, "0001-01-01", end)
    if any(new[d] != prior[d] for prior in (base, known) for d in new.keys() & prior.keys()):
        raise ValueError("ECB 환율 정정 확인 필요")
    if not new.keys() <= known.keys():
        folder = Path(home) / "fx10"
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / (lab_log.digest(doc) + ".json")).open("x", encoding="utf-8") as stream:
            stream.write(lab_log.encode(doc))
    return end


def _releases(history, state, anchor):
    # A later file must descend from the original accepted run. A successful audit
    # in an unrelated directory cannot supersede the pinned Phase 9 registration.
    audit = state["current"]
    if not audit or audit != state["last_attempt"]:
        raise ValueError("시세 자료 갱신 확인 필요")
    releases, later = {}, None
    while audit:
        if audit in releases:
            raise ValueError("시세 검증 이력 순환")
        report = _accepted_report(history, audit)
        release = report["release"]
        checked = instant(report["checked_at"])
        if checked > datetime.now(UTC) or max(instant(release["updated_utc"]), instant(release["first_seen_at"])) > checked:
            raise ValueError("미래 시세 자료")
        if later and (checked > instant(later["checked_at"])
                      or instant(release["updated_utc"]) > instant(later["release"]["updated_utc"])
                      or any(end > later["release"]["through"][c] for c, end in release["through"].items())):
            raise ValueError("시세 자료 시점 역전")
        releases[audit] = report
        if audit == anchor["audit_id"]:
            if release["snapshot_id"] != anchor["market_snapshot_id"]:
                raise ValueError("원본 시세 자료 버전 불일치")
            return releases
        later, audit = report, report["replaces"]
    raise ValueError("원본 시세 검증 이력 누락")


def _sources(fund, funds):
    if funds is None:
        return [fund]
    current = fund_monitor.read_run(funds)
    chain = []
    seen = set()
    while current["run_id"] != fund["run_id"]:
        if (current["scope"] != "public" or current["run_id"] in seen or not current["previous"]
                or current["data_kind"] != "historical"):
            raise ValueError("공개 ACE 공시 이력 확인 필요")
        seen.add(current["run_id"])
        row = current["funds"][fund["fund_id"]]
        chain.append({**row, **{k: current[k] for k in ("run_id", "as_of", "scope", "stale", "history_stale")}})
        current = fund_monitor.read_run(funds, current["previous"])
    if current["sha256"] != fund["sha256"] or current["scope"] != "public" or current["stale"]:
        raise ValueError("공시 원본 버전 또는 갱신 확인 필요")
    return [fund, *reversed(chain)]


def _baskets(home, fund, funds, releases):
    ticker = fund["fund_id"]
    issuer, isin, strategy = _FUNDS[ticker][:3]
    docs = index_baskets.load(home, ticker)
    for doc in docs.values():
        doc["available_at"] = doc["captured"]
    previous = None
    for row in _sources(fund, funds):
        day = exchange_date(row["snapshot_date"])
        known = instant(row["as_of"])
        market = row["market_check"]
        release = releases[market["audit_id"]]["release"]
        source, = [s for s in row["sources"] if s["role"] == "basket"]
        captured = instant(source["retrieved_at"])
        if (row["scope"] != "public" or row["stale"] or row["history_stale"] or "records_sha256" in row
                or row["fund_id"] != ticker or row["isin"] != isin or row["strategy"] != strategy
                or row["issuer_fund_id"] != issuer or source["url"] != index_baskets._url(ticker, day)
                or market["market_snapshot_id"] != release["snapshot_id"] or day > release["through"]["KR"]
                or day > captured.astimezone(_KST).date().isoformat() or known > datetime.now(UTC)
                or known < max(captured, instant(release["first_seen_at"])) or (previous and known < previous)
                or day < max(docs) or day in market["mismatches"] or day in market["off_calendar"]):
            raise ValueError("공시·시세·기준 시각 일치 여부 확인 필요")
        previous = known
        if day in docs:
            if docs[day]["basket"] != row["basket"]:
                raise ValueError("같은 기준일의 공시 정정 확인 필요")
            continue
        docs[day] = {"url": source["url"], "digest": source["sha256"], "captured": source["retrieved_at"],
                     "run_id": row.get("run_id"),
                     "available_at": row["as_of"], "basket": row["basket"]}
    return docs


def _calendar(path, through, fund, docs):
    members = tuple((day, tuple((r["security_id"], r["name"]) for r in doc["basket"]))
                    for day, doc in sorted(docs.items()))
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        listings = db.execute("""
            SELECT listing_id FROM etf_master WHERE symbol=? AND isin=? AND country='KR'
            AND currency='KRW' AND management_flag=? AND identifier=?
        """, (fund["fund_id"], fund["isin"], fund["strategy"], fund["fund_id"] + ".XKRX")).fetchall()
        if len(listings) != 1:
            raise ValueError("공시 ETF와 신규 시세 상장 정보 불일치")
        markets = index_prices._resolve(db, members)[3]
        cross = "US" in markets
        end = min(through["KR"], through["US"]) if cross else through["KR"]
        sessions = {r[0] for r in db.execute(
            "SELECT trade_date FROM trading_calendar WHERE country='KR' AND trade_date BETWEEN ? AND ?",
            (fund["snapshot_date"], end))}
        if cross:
            sessions.intersection_update(r[0] for r in db.execute("SELECT trade_date FROM trading_calendar WHERE country='US'"))
        return listings[0]["listing_id"], sessions, cross


def read(history, home, fund, *, funds=None):
    """Read the fresh market branch while preserving the original study and dated universes."""
    try:
        if fund["scope"] != "public" or fund["fund_id"] not in index_baskets.DATES:
            raise ValueError("공개 ACE 연구 대상 확인 필요")
        history = Path(history).resolve()
        state = _state(history)
        fund_state = _state(Path(funds)) if funds is not None else None
        releases = _releases(history, state, fund["market_check"])
        report = releases[state["current"]]
        release = report["release"]
        docs = _baskets(home, fund, funds, releases)
        path = Path(release["source_file"]).resolve()
        before = _fingerprint(path)
        _verify(path, release["sha256"], before, release["snapshot_id"])
        lid, dates, cross = _calendar(path, release["through"], fund, docs)
        if state["current"] == fund["market_check"]["audit_id"] and lid != fund["market_check"]["listing_id"]:
            raise ValueError("원본 ETF 상장 식별자 불일치")
        rates, fx_docs = {}, {}
        issues = []
        if cross:
            rates, fx_docs = _fx(home, fund["snapshot_date"], release["through"]["US"])
            missing = sorted(dates - rates.keys())
            if missing:
                issues.append("한·미 거래일 중 ECB 환율 부재로 제외 · " + ", ".join(missing))
            dates.intersection_update(rates)
        if not dates:
            raise ValueError("설계 기준일 이후 공통 시세·환율 부족")
        end = max(dates)
        if cross and end < release["through"]["KR"]:
            issues.append(f"한·미 공통 시세와 ECB 환율은 {end}까지 확인했습니다.")
        if max(docs) > end:
            issues.append("공통 평가일 이후의 공시 반영을 보류했습니다.")
            docs = {d: v for d, v in docs.items() if d <= end}
        check = {"audit_id": state["current"], "listing_id": lid, "market_snapshot_id": release["snapshot_id"]}
        panel = index_prices.read(history, {**fund, "snapshot_date": end, "market_check": check}, docs, rates)
        if (before != _fingerprint(path) or state != _state(history)
                or (fund_state is not None and fund_state != _state(Path(funds)))):
            raise ValueError("조회 중 시세 또는 공시 버전 변경")
        last = max(docs)
        times = [report["checked_at"], release["first_seen_at"], release["updated_utc"], docs[last]["available_at"]]
        times.extend(v["captured"] for day, v in fx_docs.items() if day <= end)
        meta = {"audit": state["current"], "market": release["snapshot_id"], "digest": release["sha256"],
                "available_at": max(times, key=instant), "market_at": report["checked_at"],
                "through": release["through"], "end": end, "fx_through": max(rates, default=None),
                "fx_digest": lab_log.digest(rates), "fx_sources": fx_docs if cross else {},
                "basket_day": last, "basket_at": docs[last]["available_at"], "issues": issues,
                "fund_run_id": docs[last].get("run_id")}
        return {"panel": panel, "baskets": docs, "meta": meta}
    except (OSError, sqlite3.Error, KeyError, TypeError, AttributeError, ElementTree.ParseError) as exc:
        raise ValueError("공개 시세·공시·환율 자료 확인 필요") from exc
