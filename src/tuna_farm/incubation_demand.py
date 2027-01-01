"""ACE public evidence and conditional KRW AUM scenarios. No sales forecasts or launch ranking."""

import re
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime
from decimal import ROUND_CEILING, Decimal
from hashlib import sha256
from pathlib import Path
from urllib.request import Request, build_opener

from . import lab_log
from .ace_disclosure import _FUNDS, _KST, _date, _fetch_ace, _nav, _NoRedirect
from .analysis import instant, number
from .history import _accepted_report, _actions, _state
from .history_source import _fingerprint, exchange_date
from .issuer_risk import _verify
from .workspace import load

_CAPTURES = Path("runs/ace-ai/funds/captures/ace-ai")
_REPORTS = Path("runs/research/demand10")
_ACE = "https://papi.aceetf.co.kr"
_HORIZONS = (3, 6, 12)
_MISSING = (ValueError, TypeError, KeyError, OSError, AttributeError, ArithmeticError)


def _month(day, offset):
    start = date.fromisoformat(day)
    year, month = divmod(start.year * 12 + start.month - 1 + offset, 12)
    return f"{year}{month+1:02d}"


def _listing(fund):
    ticker = fund["fund_id"]
    if (fund["scope"] != "public" or ticker not in _FUNDS or fund["currency"] != "KRW"
            or _FUNDS[ticker][:3] != (fund["issuer_fund_id"], fund["isin"], fund["strategy"])):
        raise ValueError("ACE 공개 상품 식별 확인 필요")
    return f'{_ACE}/api/funds/monthlyreport/{fund["issuer_fund_id"]}'


def _extract(raw, month, listed):
    """Capture-time extraction only. No PDF dependency on the live widget."""
    import pymupdf

    with pymupdf.open(stream=raw, filetype="pdf") as doc:
        body = doc[0].get_text()
    row = re.search(r"상장일\s*(\d{4}\.\d{2}\.\d{2})\s*순자산\(AUM\)\s*([0-9,]+)억원\s*기준가\s*([0-9,.]+)원", body)
    stamp = re.search(r"운용성과\s*\*?\s*(\d{4}\.\d{2}\.\d{2})\s*기준", body)
    if not row or not stamp or row[1].replace(".", "-") != listed:
        raise ValueError("ACE 월간 보고서 기본정보 또는 상장일 확인 필요")
    day = exchange_date(stamp[1].replace(".", "-"))
    if _month(day, 0) != month:
        raise ValueError("ACE 월간 보고서 기준일 확인 필요")
    return {"date": day, "aum": int(row[2].replace(",", "")) * 10**8, "nav": float(row[3].replace(",", "")),
            "digest": sha256(raw).hexdigest(), "captured": datetime.now(UTC).isoformat(), "page": 1}


def capture(fund, reports=_REPORTS):
    """Archive selected issuer factsheets once. Never persist expiring download URLs."""
    url = _listing(fund)
    folder = Path(reports) / fund["fund_id"]
    listed, day = fund["listing_date"], fund["snapshot_date"]
    months = {_month(listed, n) for n in _HORIZONS} | {_month(day, -1)}
    months = [m for m in sorted(months) if _month(listed, 0) <= m < _month(day, 0)
              and not (folder / f"{m}.json").exists()]
    if not months:
        return
    referer = f'https://www.aceetf.co.kr/fund/{fund["issuer_fund_id"]}'
    rows = load(_fetch_ace(url, referer).decode("utf-8-sig"))["data"]
    folder.mkdir(parents=True, exist_ok=True)
    for month in months:
        urls = [r["downloadUrl"] for r in rows if r["yyyyMm"] == month and r["fundCd"] == fund["issuer_fund_id"]]
        if not urls:
            continue
        if len(urls) != 1 or not urls[0].startswith(_ACE + "/file/download?"):
            raise ValueError("월간 보고서 원본 확인 필요")
        with build_opener(_NoRedirect()).open(Request(urls[0], headers={"Referer": referer}), timeout=30) as response:
            raw = response.read(8_000_001)
        if len(raw) > 8_000_000 or not raw.startswith(b"%PDF-"):
            raise ValueError("ACE 월간 보고서 파일 확인 필요")
        row = {**_extract(raw, month, listed), "ticker": fund["fund_id"], "url": url}
        with (folder / f"{month}.pdf").open("xb") as out:
            out.write(raw)
        with (folder / f"{month}.json").open("x", encoding="utf-8") as out:
            out.write(lab_log.encode({**row, "checksum": lab_log.digest(row)}))


def _unit_count(aum, nav, unit, rounding):
    """Infer a unique creation-unit multiple, allowing for KRW and NAV rounding."""
    if type(aum) is not int or aum <= 0 or type(unit) is not int or unit <= 0:
        raise ValueError("ACE 순자산 또는 설정 단위 확인 필요")
    price = Decimal(str(number(nav, .01)))
    # Disclosed NAV is rounded to the nearest 0.01 KRW.
    lo = (Decimal(aum) - rounding) / (price + Decimal(".005")) / unit
    hi = (Decimal(aum) + rounding) / (price - Decimal(".005")) / unit
    if not 1 <= lo.to_integral_value(rounding=ROUND_CEILING) == int(hi):
        raise ValueError("공시 순자산과 기준가로 좌수 추정 불가")
    return int(hi) * unit


def _raw(captures, fund, role):
    evidence, = [r for r in fund["sources"] if r["role"] == role]
    raw = (Path(captures) / fund["fund_id"] / f"{role}.json").read_bytes()
    if sha256(raw).hexdigest() != evidence["sha256"] or instant(evidence["retrieved_at"]) > instant(fund["as_of"]):
        raise ValueError("공시 원문 버전 확인 필요")
    return load(raw.decode("utf-8-sig"))


def _facts(fund, captures):
    basic = _raw(captures, fund, "product")
    overview = _raw(captures, fund, "overview")
    aum = overview["nastAmt"]
    if (fund["stale"] or overview["stockCd"] != fund["isin"] or overview["fundCd"] != fund["issuer_fund_id"]
            or _date(overview["stdDt"]) != fund["snapshot_date"]
            or overview["stpr"] != fund["latest"]["nav"] or aum != basic["nastAmt"]
            or type(aum) is not int or aum <= 0 or basic["set_UNIT"] != fund["creation_unit"]
            or _date(basic["listingDate"]) != fund["listing_date"]):
        raise ValueError("ACE 상품과 기준일 확인 필요")
    return aum, number(basic["total_FEE"], 0, 100)


def _report(folder, month, data, fund):
    row = load((folder / f"{month}.json").read_text(encoding="utf-8"))
    checksum = row.pop("checksum")
    if (checksum != lab_log.digest(row) or row["ticker"] != fund["fund_id"] or row["url"] != data["report_url"]
            or row["digest"] != sha256((folder / f"{month}.pdf").read_bytes()).hexdigest()
            or _month(row["date"], 0) != month or not row["date"] <= data["date"]
            or not row["date"] <= instant(row["captured"]).astimezone(_KST).date().isoformat()
            or instant(row["captured"]) > datetime.now(UTC)
            or type(row["aum"]) is not int or row["aum"] <= 0 or row["aum"] % 10**8):
        raise ValueError("ACE 월간 보고서 기준일·기준가 또는 원문 확인 필요")
    return row


def _sessions(history, fund, start, end):
    home, check = Path(history).resolve(), fund["market_check"]
    state = _state(home)
    if fund["history_stale"] or state["last_attempt"] != state["current"] or state["current"] != check["audit_id"]:
        raise ValueError("시세 검증 이력 확인 필요")
    release = _accepted_report(home, check["audit_id"])["release"]
    if release["snapshot_id"] != check["market_snapshot_id"]:
        raise ValueError("시세 자료 버전 확인 필요")
    path = Path(release["source_file"]).resolve()
    before = _fingerprint(path)
    _verify(path, release["sha256"], before, release["snapshot_id"])
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        lid = check["listing_id"]
        if not db.execute("""SELECT 1 FROM listings WHERE listing_id=? AND identifier=? AND asset_type='ETF'
            AND country='KR' AND currency='KRW' AND range_start<=? AND range_end>=?""",
                          (lid, fund["fund_id"]+".XKRX", start, end)).fetchone():
            raise ValueError("상장 식별 확인 필요")
        splits, covered, _, _ = _actions(db, "etf", lid, [start, end], "KRW")
        if not covered or splits:
            raise ValueError("좌수 분할·병합 이력 확인 필요")
        sessions = [r[0] for r in db.execute("""SELECT trade_date FROM trading_calendar
            WHERE country='KR' AND trade_date BETWEEN ? AND ? ORDER BY trade_date""", (start, end))]
    if before != _fingerprint(path) or state != _state(home):
        raise ValueError("조회 중 시세 자료 변경")
    return sessions


def _scenarios(seed, monthly, target):
    if (any(type(v) is not int or abs(v) > 10**15 for v in (seed, monthly, target))
            or seed < 1 or target < 1):
        raise ValueError("초기 자금과 목표액은 양수, 월 순유입액은 부호가 있는 정수 원으로 입력하세요.")
    rows = []
    for months in _HORIZONS:
        center = seed + monthly * months
        spread = abs(monthly) * months
        rows.append({"months": months, "low": max(0, center - (spread + 1)//2),
                     "base": max(0, center), "high": max(0, center + (spread + 1)//2),
                     "required": max(0, (target - seed + months - 1)//months),
                     "peer_aum": None, "peer_date": None, "peer_digest": None, "peer_captured": None,
                     "peer_note": "자료 확인 필요"})
    return rows


def assess(fund, *, seed=10_000_000_000, monthly=500_000_000, target=20_000_000_000,
           captures=_CAPTURES, reports=_REPORTS, history=Path("runs/history")):
    """Conditional KRW amounts assume flat NAV and monthly net inflows ±50% of |input|."""
    url = _listing(fund)
    day = exchange_date(fund["snapshot_date"])
    data = {"date": day, "aum": None, "fee_pct": None, "shares": None, "delta_shares": None,
            "flow": None, "flow_days": 0, "flow_start": None, "direction": "확인 보류",
            "source": f'https://www.aceetf.co.kr/fund/{fund["issuer_fund_id"]}', "report_url": url,
            "report_digest": None, "report_captured": None, "seed": seed, "monthly": monthly, "target": target,
            "scenarios": _scenarios(seed, monthly, target), "timing": None, "probability": None,
            "note": "ACE 공시의 기준일·순자산·기준가 확인 필요"}
    try:
        data["aum"], data["fee_pct"] = _facts(fund, captures)
        unit = fund["creation_unit"]
        rows, _ = _nav(_raw(captures, fund, "nav"), fund["listing_date"], day)
        nav = {row["date"]: row["nav"] for row in rows}
        if nav[day] != fund["latest"]["nav"]:
            raise ValueError("기준가 검증 필요")
        data["shares"] = _unit_count(data["aum"], fund["latest"]["nav"], unit, 1)
    except _MISSING:
        return data
    folder = Path(reports) / fund["fund_id"]
    for scenario in data["scenarios"]:
        month = _month(fund["listing_date"], scenario["months"])
        if month >= _month(day, 0):
            scenario["peer_note"] = "평가 월말 전"
            continue
        try:
            row = _report(folder, month, data, fund)
        except _MISSING:
            continue
        if nav.get(row["date"]) != row["nav"]:
            scenario["peer_note"] = "공시 기준가 불일치"
            continue
        scenario.update(peer_aum=row["aum"], peer_date=row["date"], peer_digest=row["digest"],
                        peer_captured=row["captured"], peer_note="월간 보고서 · 억 원 단위 반올림")
    period = _month(day, -1)
    if period < _month(fund["listing_date"], 0):
        data["note"] = "신규 상장으로 전월 말 보고서가 없어 좌수 변화를 추정할 수 없습니다."
        return data
    try:
        report = _report(folder, period, data, fund)
        start = report["date"]
        if nav.get(start) != report["nav"]:
            raise ValueError("공시 기준가 불일치")
        data.update(report_digest=report["digest"], report_captured=report["captured"])
        shares = _unit_count(report["aum"], report["nav"], unit, 50_000_000)
    except _MISSING:
        data["note"] = "전월 보고서의 순자산·기준가와 설정 단위를 확인해야 합니다."
        return data
    try:
        sessions = _sessions(history, fund, start, day)
        if (len(sessions) < 2 or sessions[0] != start or sessions[-1] != day
                or any(d not in nav for d in sessions)):
            raise ValueError("기간 내 기준가 확인 필요")
    except (*_MISSING, sqlite3.Error):
        data["note"] = "분할·병합 여부와 전체 거래일의 기준가를 확인해야 합니다."
        return data
    change = data["shares"] - shares
    data.update(flow_start=start, flow_days=len(sessions)-1, delta_shares=change,
                flow=round(change * Decimal(str(nav[day]))),
                direction="설정 우위 추정" if change > 0 else "환매 우위 추정" if change < 0 else "좌수 변동 없음",
                note="전월 말과 기말의 순자산÷기준가로 좌수를 추정하고 증감분에 기말 기준가를 곱했습니다. "
                     "설정·환매 시점의 가격과 실제 순유입액은 확인되지 않았습니다.")
    return data
