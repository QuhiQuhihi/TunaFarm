"""Compare like-for-like archive targets with observations. KRX initial units are a separate baseline."""

import sqlite3
from decimal import Decimal

from . import incubation_demand as demand

# KIND, ETF 신규상장 기준가격 안내, items 1, 5 and 7. Effective day, name, units,
# KRW NAV/unit, total NAV, document path and SHA-256 of the original HTML.
_SEEDS = {
    "446770": ("2022-11-15", "ACE 글로벌반도체TOP4 Plus SOLACTIVE", 800_000, 10_000.57, 8_000_455_346,
               "2022/11/14/002933/20221114006363",
               "895bcc7d3ef382fc58f544cb0ed2934e23b379f4086975c04c2bd3a7a208e02a"),
    "469150": ("2023-10-17", "ACE AI반도체포커스", 800_000, 10_816.53, 8_653_226_353,
               "2023/10/16/000550/20231016001212",
               "f7d0ddf8ab8ecf846e6d483d43989616e22fcc842ec528a6ec00cd1f38f200e5"),
    "483320": ("2024-06-11", "ACE 엔비디아밸류체인액티브", 800_000, 10_000.70, 8_000_556_167,
               "2024/06/10/000609/20240610001563",
               "101fc804400ea9d2ad845df2ab7a701dac3549da69987a889766b0121bc2f6d3"),
    "483330": ("2024-06-11", "ACE 마이크로소프트밸류체인액티브", 800_000, 10_000.70, 8_000_556_167,
               "2024/06/10/000608/20240610001562",
               "6de91aa4ff72bb1bb710a1c94a41ed3d568b3eb326cf97e8c14a8476dc7476d8"),
    "483340": ("2024-06-11", "ACE 구글밸류체인액티브", 800_000, 10_000.70, 8_000_556_167,
               "2024/06/10/000607/20240610001560",
               "e95b4c6f7255985e6ba9a5ae9de9334e55830f5b06fb897e5507b5121fad4ad3"),
    "494330": ("2024-10-15", "ACE 라이프자산주주가치액티브", 800_000, 10_255.86, 8_204_684_961,
               "2024/10/14/000575/20241014001182",
               "236359fe3e1cc913b8d53237ac8096f9b3db32ad28582fd9587ea506b8a92138"),
    "0279G0": ("2026-12-01", "ACE 미국AI TOP6 Plus", 1_000_000, 9_894.7, 9_894_701_112,
               "2026/11/30/001283/20261130002646",
               "d6a2b8bfc75eb30550bdd8946368e3332c5979d23bb3c658ab4a5b89be74da10"),
    "0221Z0": ("2026-07-21", "ACE K바이오코스닥액티브", 2_000_000, 9_661.33, 19_322_661_338,
               "2026/07/20/000821/20260720001848",
               "a9b01efc6fddec0230c84cf6c2250cdb07e85abe5f2f578339feec6a8397f6f4"),
    "0252V0": ("2026-10-20", "ACE 미국CPU반도체TOP3+", 800_000, 9_992.07, 7_993_659_491,
               "2026/10/19/000708/20261019001550",
               "5435174c5ec9c0989c24fdce773bf40879c22164eeeb649b24736c4546386783"),
    "0127P0": ("2025-11-11", "ACE 미국대형성장주액티브", 27_900_000, 9_991.69, 278_768_102_900,
               "2025/11/10/000738/20251110001542",
               "4704e54a11efaaa4ccd0d6bf93dce2f80b210915ff8598bd1cbbdcd244d0f33a"),
}


def seed(fund):
    day, name, units, nav, assets, path, digest = _SEEDS[fund["fund_id"]]
    announced = path[:10].replace("/", "-")
    if (day != fund["listing_date"] or announced >= day
            or abs(units * Decimal(str(nav)) - assets) > Decimal(".005") * units):
        raise ValueError("신규상장 공시와 상장일·순자산 확인 필요")
    return {"date": day, "announced": announced, "name": name, "shares": units, "nav": nav, "aum": assets,
            "url": "https://kind.krx.co.kr/external/" + path + "/99401.htm", "digest": digest}


def _difference(actual, target):
    return None if actual is None or target is None else actual - target


def compare(scenarios, performance, archive):
    """No Phase 10 assumptions, interpolation or mixing NAV and price returns."""
    rows = []
    for row in scenarios:
        m = str(row["months"])
        expected = archive["horizons"].get(m, {}) if archive["status"] == "valid" else {}
        period = performance["horizons"][m]
        observed = period["return"] if period["status"] == "ok" else None
        aum = row["peer_aum"]
        rows.append({"months": int(m), "aum": aum, "date": row["peer_date"], "digest": row["peer_digest"],
                     "captured": row["peer_captured"], "note": row["peer_note"],
                     "expected_aum": expected.get("aum"), "aum_gap": None,
                     "return": observed, "expected_return": expected.get("return_pct"),
                     "return_gap": _difference(observed, expected.get("return_pct"))})
    return rows


def assess(history, home, captures, fund, performance, archive):
    initial = seed(fund)
    now = demand.assess(fund, history=history, captures=captures, reports=home / "demand10")
    result = {"seed": initial, "aum": now["aum"], "shares": None, "date": now["date"],
              "source": now["source"], "reports": now["report_url"], "fixed_aum": None,
              "unit_change": None, "unit_value": None, "unit_pct": None,
              "note": "좌수·기준가 또는 분할 이력 확인 전에는 수요 변화를 판단할 수 없습니다.",
              "rows": compare(now["scenarios"], performance, archive)}
    try:
        sessions = demand._sessions(history, fund, initial["date"], now["date"])
    except (ValueError, OSError, sqlite3.Error):
        return result
    for row in result["rows"]:
        if row["aum"] is None:
            continue
        month = demand._month(initial["date"], row["months"])
        last = max((d for d in sessions if d.replace("-", "").startswith(month)), default=None)
        if not last or last != row["date"]:
            row["note"] = "월말 거래일과 다른 관찰값 · 예상치 비교 보류"
        else:
            row["aum_gap"] = _difference(row["aum"], row["expected_aum"])
    if (now["shares"] is None or not sessions or sessions[0] != initial["date"]
            or sessions[-1] != now["date"]):
        return result
    delta = now["shares"] - initial["shares"]
    nav = Decimal(str(fund["latest"]["nav"]))
    result.update(shares=now["shares"], unit_change=delta, unit_pct=delta / initial["shares"] * 100,
                  fixed_aum=round(initial["shares"] * nav), unit_value=round(delta * nav),
                  note="공시 순자산과 기준가로 현재 좌수를 추정했습니다. 좌수 증감에 현재 기준가를 곱한 값은 "
                       "현재 평가액입니다. 실제 순유입액과 판매 실적은 설정·환매 시점별 자료로 확인하세요.")
    return result
