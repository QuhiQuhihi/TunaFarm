"""Dated ETF design comparisons and retrospective two-sleeve experiments for the public ACE pilot."""

import json
import math
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from . import peer_prices, research_compare
from .ace_disclosure import _FUNDS
from .fund_monitor import _digest

# Research questions, not issuer objectives. Each needs dated holding-level evidence before a new rule is adopted.
IDEAS = {
    "469150": ("국내 AI 반도체의 기업별 상한을 낮추면 하락폭도 줄어들까?",
               "종목군을 고정하고 발행사별 비중 상한만 바꿔 회전율과 하락폭을 비교하세요."),
    "446770": ("글로벌 반도체 대형주에 미국 중형주를 더하면 하락폭을 줄일 수 있을까?",
               "지역과 기업 규모 효과를 분리하고 매출 지역별 중복 노출을 확인하세요."),
    "0279G0": ("AI 모델과 인프라를 나눠 편입하면 소수 대형주 의존도가 줄어들까?",
               "선정 당시의 사업별 매출과 키워드 점수로 각 분류의 중복부터 확인하세요."),
    "0252V0": ("CPU 설계와 생산에 비중을 나누면 특정 기업의 실적 충격이 작아질까?",
               "설계·조립·메모리 매출의 기준일을 맞추고 동일 기업의 중복 편입을 제거하세요."),
    "483340": ("클라우드에 자체 칩 공급사를 더하면 성장주 공통 효과를 넘는 성과가 남을까?",
               "클라우드 부문 이익과 자체 칩 도입 시점을 대조하고 대형 기술주 효과를 분리하세요."),
    "483320": ("가속기와 메모리·패키징을 함께 선별하면 칩 설계주 편중을 보완할까?",
               "공급망별 실적 추정치 변화와 당시 보유 내역으로 엔비디아 자체의 기여를 분리하세요."),
    "483330": ("AI 구독 매출의 증가가 소프트웨어 기업 선별에 도움이 될까?",
               "구독 단가와 유료 좌석 수의 발표 시점을 구분하고 성장주 효과를 통제하세요."),
    "0127P0": ("미국 대형 성장주 중 현금흐름이 개선된 기업을 선별할 가치가 있을까?",
               "당시 공시된 잉여현금흐름으로 종목을 다시 고르고 금리와 업종 영향을 분리하세요."),
    "494330": ("주주환원 계획과 실제 자사주 소각을 구분하면 선별력이 높아질까?",
               "공시 시점과 소각 완료일을 분리하고 배당수익률과 업종 효과를 통제하세요."),
    "0221Z0": ("임상 단계가 다른 바이오 기업을 함께 담으면 단일 임상 실패의 충격이 줄어들까?",
               "과거 임상 일정과 실패 사례를 포함하고 유동성과 시가총액 효과를 분리하세요."),
}
# Proposed changes to test on a separate period, never the actual methodologies.
_PROPOSALS = {
    "469150": ("국내 AI 반도체 분산형", "같은 종목군에서 기업별 비중을 15%로 제한하고 초과분을 나머지 기업에 비례 배분한다.",
               "업종 전체가 함께 하락할 수 있다. 상한을 적용해도 최대낙폭이 줄지 않으면 기각한다."),
    "446770": ("글로벌 반도체 중형주 혼합형", "기존 대형주 비중의 20%를 미국 반도체 중형주에 동일 비중으로 배분한다.",
               "중형주 유동성이 더 낮을 수 있다. 거래비용 반영 후 최대낙폭이 줄지 않으면 기각한다."),
    "0279G0": ("AI 모델·인프라 균형형", "주요 매출원을 기준으로 기업을 두 그룹 중 하나에만 넣고 각 그룹에 절반씩 배정한다.",
               "두 그룹이 같은 기업에 의존할 수 있다. 상위 3개 기업 합산 비중이 줄지 않으면 기각한다."),
    "0252V0": ("CPU 설계·생산 분산형", "설계와 생산에 절반씩 배정하고 중복 기업은 매출이 더 큰 분야에만 넣는다.",
               "단일 고객 의존이 남을 수 있다. 주요 기업 실적 발표일의 손실 기여도가 줄지 않으면 기각한다."),
    "483340": ("클라우드 자체 칩 액티브", "클라우드 이익률 개선과 자체 칩 공급 계약을 모두 확인한 공급사에 가점을 준다.",
               "기술주 강세의 영향일 수 있다. 업종과 규모 효과를 제거한 뒤 초과수익이 남지 않으면 기각한다."),
    "483320": ("AI 가속기 공급망 액티브", "메모리와 패키징 기업 중 이익 추정치가 상향된 공급사를 선별한다.",
               "가속기 수요가 모두를 좌우할 수 있다. 엔비디아 하락일의 평균 손실이 줄지 않으면 기각한다."),
    "483330": ("AI 구독 성장 액티브", "유료 좌석 수와 좌석당 매출이 함께 늘어난 소프트웨어 기업을 우선 검토한다.",
               "단기 가격 인상 효과일 수 있다. 성장주 효과와 비용을 뺀 초과수익이 양수가 아니면 기각한다."),
    "0127P0": ("미국 현금흐름 성장 액티브", "같은 업종 안에서 잉여현금흐름률이 두 분기 연속 개선된 기업을 선별한다.",
               "투자 축소 효과일 수 있다. 자본 지출 변화를 통제한 뒤 초과수익이 남지 않으면 기각한다."),
    "494330": ("주주환원 이행 액티브", "소각 계획을 발표한 기업 중 실제 소각을 완료한 기업의 비중을 높인다.",
               "기존 고배당주 효과일 수 있다. 업종과 배당률을 맞춘 발표 기업 대비 초과수익이 없으면 기각한다."),
    "0221Z0": ("임상 단계 분산 액티브", "주력 후보물질의 임상 단계별로 그룹을 나눠 동일한 위험을 배정한다.",
               "임상 위험을 과소평가할 수 있다. 실패 공시일의 평균 낙폭이 줄지 않으면 기각한다."),
}


def proposal(ticker, name):
    title, rule, reject = _PROPOSALS[ticker]
    kr, us = catalog()[ticker]
    question, check = IDEAS[ticker]
    reference = " · ".join(p["name"].split(" (")[0] for p in (kr, us))
    return {"title": title, "investor_value": question, "reference": f"{name} · {reference}", "rule": rule,
            "counterargument": reject, "next_check": check + " 설계에 쓰지 않은 기간으로 다시 검증하세요.",
            "demand": f"기존 상품과 {title}의 조건을 제시하고 선택 이유와 감수할 비용을 따로 묻는다."}


WINDOWS = (10, 20, 60, 120)
BUDGETS = (0, 1, 2)
WEIGHTS = (25, 50, 75)
VERSION = "P7.1"
RESEARCH_DATE = "2026-12-26"


@lru_cache(maxsize=1)
def catalog():
    def read(filename):
        rows = json.loads(Path(__file__).with_name(filename).read_text(encoding="utf-8"))
        if set(rows) != set(IDEAS):
            raise ValueError("Incomplete pilot coverage")
        for row in rows.values():
            url = urlsplit(row["url"])
            if url.scheme != "https" or not url.hostname or row["style"] not in ("패시브", "액티브"):
                raise ValueError("Invalid product reference")
        return rows

    kr, us = read("kr_peers.json"), read("us_peers.json")
    return {key: (kr[key], us[key]) for key in IDEAS}


def identifiers(key):
    kr, us = catalog()[key]
    return key + ".XKRX", kr["code"] + ".XKRX", us["code"] + "." + us["mic"]


def _stats(path):
    peak = path[0]
    loss = 0.0
    for value in path:
        peak = max(peak, value)
        loss = max(loss, 1 - value / peak)
    return {"return": (path[-1] / path[0] - 1) * 100, "loss": loss * 100}


def _trial(a, b, weight, passive, budget):
    # Buy at the first close of each independent interval. Weights drift thereafter.
    path = [weight / 100 * x / a[0] + (1 - weight / 100) * y / b[0] for x, y in zip(a, b, strict=True)]
    portfolio = _stats(path)
    base = _stats(a if passive else b)
    gain = portfolio["return"] - base["return"]
    relief = base["loss"] - portfolio["loss"]
    primary, secondary = (relief, gain) if passive else (gain, relief)
    passed = primary > 1e-9 and secondary >= -budget - 1e-9
    return {**portfolio, "gain": gain, "relief": relief, "passed": passed}


def trials(a, b, passive, budget):
    if len(a) != len(b) or len(a) < 21 or any(not math.isfinite(v) or v <= 0 for v in (*a, *b)):
        return []
    mid = (len(a) - 1) // 2
    rows = []
    for weight in WEIGHTS:
        full = _trial(a, b, weight, passive, budget)
        early = _trial(a[:mid+1], b[:mid+1], weight, passive, budget)
        late = _trial(a[mid:], b[mid:], weight, passive, budget)
        rows.append({"weight": weight, **full, "early": early["passed"], "late": late["passed"]})
    return rows


def _fee(value, label, as_of):
    return f"{label} {value:g}% · {as_of or '기준일 미표기'}" if value is not None else "확인 필요"


def _profile(profile, series, day):
    fee = profile["fee_pct"]
    stamp = profile["as_of"]
    declared = _fee(fee, profile["fee_label"], stamp)
    if stamp and stamp > day:
        declared += " · 시세 기준일 이후"
    mkt_fee = series.get("fee_pct")
    if mkt_fee is not None and (fee is None or not math.isclose(mkt_fee, fee, abs_tol=1e-8)):
        declared += f" · 시세 DB {mkt_fee:g}% ({series['fee_as_of']}) · 산식·적용일 대조 필요"
    return {**profile, "terms": declared}


def study(home, fund, window, budget):
    ticker, day = fund["fund_id"], fund["snapshot_date"]
    if (fund["scope"] != "public" or ticker not in IDEAS or fund["isin"] != _FUNDS[ticker][1]
            or fund["strategy"] != _FUNDS[ticker][2] or window not in WINDOWS or budget not in BUDGETS):
        raise ValueError("Invalid peer study")
    passive = fund["strategy"] == "passive"
    basket = research_compare.project(fund)
    check = fund["market_check"]
    keys = identifiers(ticker)
    all_keys = tuple(dict.fromkeys(k for key in IDEAS for k in identifiers(key)))
    try:
        if fund["history_stale"] or fund["stale"]:
            raise ValueError("stale")
        quotes = peer_prices.read(home, check, day, all_keys, window)
        a, b, c = (quotes[k] for k in keys)
        if a["listing_id"] != check["listing_id"]:
            raise ValueError("wrong listing")
    except (ValueError, KeyError, OSError):
        a = b = c = {"issue": "등록 시세 또는 공시 검증 필요", "dates": [], "prices": [], "count": 0}
    ace = {"code": ticker, "name": fund["fund_name"], "style": basket["운용 방식"],
           "method": fund["benchmark_name"], "url": "https://www.aceetf.co.kr/fund/" + _FUNDS[ticker][0],
           "fit": "기초지수" if passive else "비교지수 · 운용역 목표와 구분",
           "terms": _fee(a.get("fee_pct"), "총보수", a.get("fee_as_of"))}
    kr, us = catalog()[ticker]
    products = []
    for role, key, item, series in zip(("기준", "국내 경쟁", "해외 참고"), keys,
                                       (ace, _profile(kr, b, day), _profile(us, c, day)), (a, b, c), strict=True):
        stats = {} if series["issue"] else _stats(series["prices"])
        products.append({**item, **stats, "role": role, "id": key, "currency": "USD" if role == "해외 참고" else "KRW",
                         "count": series["count"], "issue": series["issue"], "dates": series["dates"],
                         "prices": series["prices"]})
    rule = (f"ACE 단독보다 최대낙폭이 작고 수익률 열위가 {budget}%p 이내인가?" if passive else
            f"국내 경쟁 ETF 단독보다 수익률이 높고 최대낙폭 확대가 {budget}%p 이내인가?")
    why = next((f'{p["name"]} · {p["issue"]} (수정종가 {p["count"]}/{window+1}개)'
                for p in products[:2] if p["issue"]), "")
    if not why and (a["dates"] != b["dates"] or len(a["dates"]) != window + 1):
        why = "국내 두 상품의 거래일이 다릅니다."
    if not why and window < 20:
        why = "10거래일은 관찰용입니다. 판정에는 20거래일 이상을 선택하세요."
    rows = [] if why else trials(a["prices"], b["prices"], passive, budget)
    if not why and not rows:
        why = "유효한 수정종가가 부족합니다."
    dates = a["dates"] or b["dates"] or c["dates"]
    title, next_test = IDEAS[ticker]
    result = {"ticker": ticker, "day": day, "start": dates[0] if dates else None,
              "window": window, "budget": budget, "basket": basket, "products": products,
              "rule": rule, "trials": rows, "issue": why, "idea": title, "next_test": next_test,
              "snapshot": check["market_snapshot_id"], "audit": check["audit_id"], "version": VERSION}
    result["ref"] = f"P7-{ticker}-{window}-{budget}-{_digest(result)[:10]}"
    return result


def verdict(trial):
    if not trial["passed"]:
        return "미충족"
    return "전체·전반·후반 충족" if trial["early"] and trial["late"] else "전체 충족 · 구간별 차이"


def summary(data):
    if data["issue"]:
        return "판정 보류 · " + data["issue"]
    return " / ".join(f'ACE {t["weight"]}% {verdict(t)}' for t in data["trials"])


def labels(row):
    return ["충족" if row[k] else "미달" for k in ("passed", "early", "late")]


def result_lines(data):
    if data["issue"]:
        return [summary(data)]
    return [f'ACE {r["weight"]}% · {r["return"]:+.2f}% / {r["loss"]:.2f}% · {" / ".join(labels(r))}'
            for r in data["trials"]]


def evidence(data):
    """Immutable text captured only when the user explicitly attaches the displayed reference."""
    out = [data["ref"] + " · " + data["version"], data["idea"], data["rule"],
           f'{data["start"] or "시작일 미확인"} ~ {data["day"]} · 한국 {data["window"]}거래일 · 수정종가',
           "국내 두 ETF 매수 후 보유 · 추가 거래비용 제외 · 미국은 달러 참고용", summary(data)]
    for item in data["products"]:
        metric = item["issue"] or f'수익률 {item["return"]:+.2f}% · 최대낙폭 {item["loss"]:.2f}%'
        out.append(f'{item["name"]} ({item["id"]}) · {item["currency"]} · {metric} · {item["url"]}')
        out.append(f'{item["style"]} · {item["method"]} · {item["terms"]} · {item["fit"]}')
    if data["trials"]:
        out += ["ACE 비중 · 수익률 / 최대낙폭 · 전체 / 전반 / 후반", *result_lines(data)]
    return "\n".join([*out, data["next_test"], data["snapshot"], data["audit"]])


def public_rows(data):
    """Public design facts for FINOS. Never forward price series, DB fee metadata or private notes."""
    return [{"구분": p["role"], "상품명": p["name"], "종목코드": p["code"], "운용 방식": p["style"],
             "방법": p["method"], "비교 범위": p["fit"], "통화": p["currency"], "출처": p["url"],
             "자료 기준일": p.get("as_of") or (data["day"] if i == 0 else "미표기"),
             "비용": _fee(p.get("fee_pct"), p.get("fee_label"), p.get("as_of")) if i else "국내 총보수는 화면 참조",
             "비교 기준일": data["day"], "한국 거래일": data["window"], "검증 조건": data["rule"],
             "검증 결과": summary(data), "실험별 전체·전반·후반": " / ".join(
                 f'ACE {t["weight"]}% {"·".join(labels(t))}' for t in data["trials"])}
            for i, p in enumerate(data["products"])]
