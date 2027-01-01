"""Dated per-share research for the public ACE setting basket, with a restricted Agent projection."""

import math
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from . import issuer_risk, peer_study
from .ace_disclosure import _FUNDS
from .display_names import display_name
from .fund_monitor import _digest
from .history_source import exchange_date
from .workspace import load

ECB = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.xml"
VERSION = "P8.1"


def _file(home, filename):
    path = Path(home) / filename
    if not path.is_file():
        return {}
    result = load(path.read_text(encoding="utf-8-sig"))
    if not isinstance(result, dict):
        raise TypeError("자료 형식 확인")
    return result


def rates(home, day):
    """Use the two rates against the same euro on each date. Never roll a fixing forward."""
    doc = _file(home, "ecb_fx.json")
    if not doc:
        return {}
    if doc["url"] != ECB:
        raise ValueError("환율 출처 확인")
    out = {}
    for stamp, row in doc["rates"].items():
        if exchange_date(stamp) <= day:
            krw, usd = (float(row[c]) for c in ("KRW", "USD"))
            if not all(math.isfinite(v) and v > 0 for v in (krw, usd)):
                raise ValueError("환율 값 확인")
            out[stamp] = krw / usd
    return out


def _number(value):
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError("주당순이익 값 확인")
    return value


def _url(value):
    url = urlsplit(value)
    if url.scheme != "https" or not url.hostname or url.username or url.password:
        raise ValueError("추정치 출처 확인")
    return value


def _valid_basis(row, stamp):
    return bool(row.get("split_from") and stamp >= row["split_from"]
                and (not row.get("last_split") or stamp >= row["last_split"]))


def _direction(before, after):
    if before == after:
        return "유지"
    if before < 0 and after > 0:
        return "흑자 전환 예상"
    if before > 0 and after < 0:
        return "적자 전환 예상"
    if before < 0 and after < 0:
        return "적자 축소" if after > before else "적자 확대"
    return "상향" if after > before else "하향"


def valuation(row, record, day):
    """A single record describes one issuer, reporting currency, source, share basis and fiscal year."""
    out = {"eps": None, "prior": None, "change": None, "pct": None, "per": None, "direction": "판정 보류",
           "reason": "공개 추정치 미확보"}
    if row["asset_type"] in ("Cash", "Future", "ETF"):
        return {**out, "reason": "기업 EPS 적용 대상 외"}
    if not record:
        return out
    try:
        stamp = exchange_date(record["as_of"])
        period = record["period"]
        if re.fullmatch(r"FY[0-9]{4}", period):
            if int(period[2:]) <= int(day[:4]):
                raise ValueError("추정 연도 확인")
        elif exchange_date(period) <= day:
            raise ValueError("회계기간 확인")
        if (stamp > day or not row["identifier"] or row["currency"] != record["currency"]
                or not all(isinstance(record[k], str) and record[k].strip() for k in ("source", "basis"))):
            raise ValueError("종목·통화·출처·기준일 확인")
        if not _valid_basis(row, stamp):
            return {**out, "reason": "추정 이후 분할 또는 상장 이력 확인 필요"}
        eps = _number(record["eps"])
        out.update(eps=eps, period=period, stamp=stamp, source=record["source"], basis=record["basis"],
                   url=_url(record["url"]), age=(date.fromisoformat(day) - date.fromisoformat(stamp)).days,
                   date_method=record.get("date_method", "자료 발표일"), retrieved=record.get("retrieved"),
                   reason="같은 회계연도 이전 비교 자료 미확보")
        if row["close"] is not None and eps > 0:
            out["per"] = row["close"] / eps
        if not any(k in record for k in ("previous_as_of", "previous_eps", "previous_url")):
            return out
        before = exchange_date(record["previous_as_of"])
        if before >= stamp:
            raise ValueError("발표일 순서 확인")
        if not _valid_basis(row, before):
            return {**out, "reason": "이전 추정치의 분할·상장 기준 확인 필요"}
        prior = _number(record["previous_eps"])
        change = eps - prior
        out.update(prior=prior, prior_date=before, prior_url=_url(record["previous_url"]),
                   change=change, direction=_direction(prior, eps), reason="",
                   pct=100 * change / prior if prior > 0 and eps >= 0 else None)
        return out
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
        return {**out, "reason": "추정치 기준일·통화·단위·출처 확인 필요", "eps": None, "per": None,
                "prior": None, "change": None, "pct": None, "direction": "판정 보류"}


def _match(rows, query):
    q = query.strip().casefold()
    if not q:
        return next((r for r in rows if r["rank"] == 1), max(rows, key=lambda r: r["weight"]))
    exact, partial = [], []
    for row in rows:
        labels = [s.casefold() for s in (row["name"], row["code"], row["identifier"],
                                       (row["identifier"] or "").split(".")[0]) if s]
        if q in labels:
            exact.append(row)
        elif any(q in label for label in labels):
            partial.append(row)
    candidates = exact or partial
    return candidates[0] if len(candidates) == 1 else None


def _band(value):
    if value is None:
        return "산출 보류"
    if value < 10:
        return "10배 미만"
    for floor, ceiling in ((10, 20), (20, 30), (30, 50)):
        if value < ceiling:
            return f"{floor}배 이상 {ceiling}배 미만"
    return "50배 이상"


def study(history, home, fund, window, query=""):
    code = fund["fund_id"]
    if (fund["scope"] != "public" or code not in peer_study.IDEAS or fund["isin"] != _FUNDS[code][1]
            or fund["strategy"] != _FUNDS[code][2] or not isinstance(query, str) or len(query) > 96):
        raise ValueError("공시 종목 확인 필요")
    day = exchange_date(fund["snapshot_date"])
    warnings, sources = [], {}
    try:
        fx = rates(home, day)
    except (KeyError, AttributeError, TypeError, ValueError, OSError, ArithmeticError):
        fx = {}
    risk = issuer_risk.read(history, fund, window, fx=fx)
    risk_currencies = {r["currency"] for r in risk["rows"].values() if r["asset_type"] in ("Stock", "DR", "Preferred")}
    for currency, file in (("KRW", "kr_earnings.json"), ("USD", "us_earnings.json")):
        if currency not in risk_currencies:
            continue
        try:
            sources[currency] = _file(home, file)
            if not sources[currency]:
                warnings.append(currency + " 추정치 자료 미등록")
        except (TypeError, ValueError, OSError):
            warnings.append(currency + " 추정치 자료 오류")
    rows = []
    for i, item in enumerate(fund["basket"], 1):
        key = item["security_id"]
        row = risk["rows"][key]
        val = valuation(row, sources.get(row["currency"], {}).get(key), day)
        rows.append({**row, "number": i, "code": key, "name": display_name(item["name"], key),
                     "estimate": val, "rank": None})
    combined = risk["combined"]
    if any(r["currency"] == "USD" for r in rows) and day not in fx:
        warnings.append("기준일 환율 미확인 · 미국 종목 포함 원화 분석 보류")
    ranked = sorted((r for r in rows if r["krw_contribution"] is not None),
                    key=lambda r: r["krw_contribution"], reverse=True)
    for i, row in enumerate(ranked, 1):
        row["rank"] = i
    focus = _match(rows, query)
    total = risk["total_weight"]
    measured = combined["weight"] if combined else 0
    if window == 10:
        warnings.append("10일은 관찰용입니다. 위험 기여도는 20일 이상에서 확인하세요.")
    elif not combined:
        warnings.append("공통 거래일 또는 원화 환산 자료 부족 · 종합 위험 보류")
    elif measured < total - 1e-8:
        warnings.append(f"부분 분석 · 제외 비중 {(total-measured)*100:.2f}% · 전체 위험 판단 보류")
    if abs(total - 1) > .005:
        warnings.append(f"공시 합계 {total*100:.2f}% · 선물 등 포함, 순자산 비중으로 해석 금지")
    coverage = {}
    for metric in ("eps", "change", "per"):
        available = [r for r in rows if r["estimate"][metric] is not None]
        coverage[metric] = {"count": len(available), "weight": math.fsum(r["weight"] for r in available)}
    data = {"fund": fund["fund_name"], "ticker": code, "day": day, "window": window, "total": total,
            "style": "패시브" if fund["strategy"] == "passive" else "액티브", "benchmark": fund["benchmark_name"],
            "url": "https://www.aceetf.co.kr/fund/" + _FUNDS[code][0], "hypothesis": peer_study.proposal(code, fund["fund_name"]),
            "rows": rows, "focus": focus, "combined": combined, "groups": risk["groups"], "coverage": coverage,
            "warnings": warnings, "audit": fund["market_check"]["audit_id"], "snapshot": fund["market_check"]["market_snapshot_id"],
            "fx": _digest(fx) if fx and any(r["currency"] == "USD" for r in rows) else None, "version": VERSION}
    if focus:
        data["ref"] = f'P8-{code}-{window}-{focus["number"]}-{_digest(data)[:12]}'
    return data


def public_rows(data):
    """Public basket plus categories, no source numbers, private inputs or free-form local text."""
    out = []
    for row in data["rows"]:
        val = row["estimate"]
        rc = row["krw_contribution"]
        out.append({"상품명": data["fund"], "기준일": data["day"], "운용": data["style"], "종목": row["name"],
                    "공시 코드": row["code"], "선택": row == data["focus"], "공시 비중(%)": round(row["weight"]*100, 4),
                    "회계기": val.get("period") if val["eps"] is not None else None, "EPS 변화": val["direction"],
                    "이전 자료일": val.get("prior_date"), "비교 자료일": val.get("stamp") if val["eps"] is not None else None,
                    "예상 PER": _band(val["per"]), "원화 위험 기여 순위": row["rank"],
                    "기여 방향": "미산출" if rc is None else "음" if rc < 0 else "양" if rc > 0 else "0"})
    return out


def fmt(number, suffix="", *, sign=False):
    if number is None:
        return "—"
    return (f"{number:+,.2f}" if sign else f"{number:,.2f}") + suffix


def figures(row):
    val = row["estimate"]
    eps = val["eps"]
    out = [f'{row["name"]} · 공시 비중 {row["weight"]*100:.2f}%']
    if eps is not None:
        old = "" if val["prior"] is None else f'{val["prior_date"]} {fmt(val["prior"])} → '
        out.append(f'{val["period"]} EPS ({row["currency"]}) · {old}{val["stamp"]} {fmt(eps)}')
        if val["prior"] is not None:
            pct = "" if val["pct"] is None else " · " + fmt(val["pct"], "%", sign=True)
            out.append(f'{val["direction"]} · 변화 {fmt(val["change"], sign=True)}{pct}')
        if val["per"] is not None:
            out.append(f'예상 PER {fmt(val["per"], "배")} · 동일 종가에서 EPS 10% 하락 가정 시 {fmt(val["per"]/.9, "배")}')
        else:
            out.append("예상 PER 보류 · " + ("EPS가 0 이하" if eps <= 0 else "종가 미확인"))
    if val["reason"]:
        out.append(val["reason"])
    if row["krw_contribution"] is not None:
        out.append(f'원화 변동성 기여 {fmt(row["krw_contribution"], "%p", sign=True)} · 분석 범위 내 {fmt(row["krw_share"], "%")}')
    else:
        out.append("위험 기여도 보류 · " + (row["issue"] or "공통 관측치 확인 필요"))
    return out


def scope(data):
    group = data["combined"]
    if not group:
        return "원화 위험 기여도 보류"
    return (f'원화 연환산 변동성 {group["volatility"]:.2f}% · {group["n"]}개 수익률 · '
            f'분석 비중 {group["weight"]*100:.2f}% / 공시 합계 {data["total"]*100:.2f}%')


def evidence(data):
    row = data["focus"]
    val = row["estimate"]
    lines = [data["ref"], f'{data["fund"]} · {data["day"]} · {data["window"]}거래일 · 설정 바스켓',
             scope(data), *data["warnings"], *figures(row), data["url"]]
    if val["eps"] is not None:
        lines += [val["source"], val["basis"], val.get("prior_url", ""), val["url"]]
    return "\n".join([*lines, data["hypothesis"]["investor_value"], data["hypothesis"]["counterargument"],
                     data["snapshot"], data["audit"], data["fx"] or "원화 환산 자료 없음", VERSION])
