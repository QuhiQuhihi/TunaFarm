"""Dated public evidence for the ACE pilot, independent of portfolio and market outcomes."""

from .ace_disclosure import _FUNDS
from .history_source import exchange_date

# Sources are the baseIndexIntro sections of the archived ACE product.json documents.
_RULE_DAY = "2026-12-23"
_RULES = {
    "469150": (
        (
            "반도체 매출이 있는 관련 기업의 3개월 평균 시가총액과 거래대금을 절반씩 반영해 "
            "20개를 고릅니다. 상위 3개 비중은 각각 25%입니다."
        ),
        "상위 세 종목의 비중 상한을 낮추면 하락 위험과 지수 회전율이 얼마나 달라질까요?",
    ),
    "446770": (
        (
            "한·미 상장사 중 메모리, 비메모리, 파운드리, 장비 대표주에 각각 20%를 배분하고 "
            "나머지 6개는 동일하게 나눕니다. 한국 상장사 대표 선정 특례는 변경 공시를 참조하세요."
        ),
        "같은 종목군에서 한국 상장사 선정 특례와 업종 분류 변경을 하나씩 적용하면 국가 쏠림과 회전율이 어떻게 달라질까요?",
    ),
    "0279G0": (
        (
            "미국 상장사 중 키워드 유사도가 1인 기업을 시가총액순으로 고릅니다. "
            "AI 모델 6개에 순위별로 20%, 12.5%, 10%씩 두 종목씩 배분하고 인프라 4개에 각각 3.75%를 배분합니다."
        ),
        "AI 모델과 인프라의 배분을 바꿔도 성장 노출을 유지하면서 상위 두 종목 의존도를 줄일 수 있을까요?",
    ),
    "0252V0": (
        (
            "미국 상장 CPU 설계 관련 키워드 점수 상위 3개에 각각 25%를 배분합니다. "
            "다른 7개는 키워드 점수와 시가총액을 8대 2로 반영하며 종목별 비중은 1~7%입니다."
        ),
        "설계 상위 세 기업의 집중도를 낮출 때 공급망 노출과 정기변경 비용은 얼마나 달라질까요?",
    ),
    "483340": (
        "언어 모델로 미국 상장 기업을 분석해 AI 클라우드와 검색엔진 관련성이 높은 기업을 고릅니다.",
        "구글과 AI 인프라에 대한 운용 가설은 비교지수의 클라우드·검색 노출로 설명되지 않는 성과를 냈을까요?",
    ),
    "483320": (
        "언어 모델을 활용해 미국 상장 기업 중 AI 반도체와 관련성이 높은 기업을 고릅니다.",
        "엔비디아 공급망에 대한 운용 판단을 비교지수의 AI 반도체 업종 효과와 분리할 수 있을까요?",
    ),
    "483330": (
        "언어 모델을 활용해 미국 상장 기업 중 생성형 AI와 관련성이 높은 기업을 고릅니다.",
        "마이크로소프트 생태계에 대한 운용 판단은 생성형 AI 공통 노출을 통제해도 유효했을까요?",
    ),
    "0127P0": (
        (
            "미국 누적 시가총액 상위 85%에서 가치·성장 점수로 성장주를 분류합니다. "
            "유동시가총액으로 가중하며 개별 종목 비중은 최대 25%입니다."
        ),
        "비교지수의 산출 계열과 원화 환산 기준을 먼저 대조하면 성장주 편향을 제외한 초과성과는 얼마일까요?",
    ),
    "494330": (
        "PBR, PER, 주주환원비율, 당기순이익 요건을 거쳐 시가총액 상위 40개를 동일 비중으로 편입합니다.",
        "비교지수 정기변경 효과를 분리해도 운용사가 선별한 주주환원 개선 기업의 기여가 남을까요?",
    ),
    "0221Z0": (
        (
            "코스닥에서 AI 바이오 연관성, 유동성, 모멘텀 등을 고려해 20개를 고릅니다. "
            "키워드 점수와 유동시가총액을 절반씩 반영합니다."
        ),
        "비교지수의 수시 편출과 운용사의 임상 위험 판단을 구분하면 종목 선정 가설은 어떻게 달라질까요?",
    ),
}


def _notice(number):
    return f"https://www.aceetf.co.kr/cs/notice/{number}"


def _event(
    announced,
    effective,
    category,
    before,
    after,
    implication,
    source,
    *,
    supplement=None,
    rule_date=None,
):
    return {
        "announced": announced,
        "effective": effective,
        "category": category,
        "before": before,
        "after": after,
        "implication": implication,
        "source": source,
        "supplement": supplement,
        "rule_date": rule_date,
        "method_change": rule_date is not None,
    }


# Record the announced application date separately from the index rule's effective date.
# A composition, name or provider notice alone is insufficient to confirm a rule change.
_EVENTS = {
    "446770": (
        _event(
            "2024-07-01",
            "2024-08-08",
            "종목 선정 기준 변경",
            "업종별 유동시가총액 1위가 각 업종을 대표했습니다.",
            "편입 후보 중 한국 상장사 유동시가총액 1위가 해당 업종을 대표합니다. "
            "메모리 후보 업종에서 다각화 기술 하드웨어를 제외했습니다.",
            "7월 9일 지수 규정 시행 후 8월 8일 인텔을 빼고 SK하이닉스를 넣는다고 공지했습니다. "
            "종목 교체와 비중 조정이 국가별 노출에 미친 영향을 구분하세요.",
            "https://www.solactive.com/announcements/37156",
            supplement=_notice(2321),
            rule_date="2024-07-09",
        ),
        _event(
            "2025-09-29",
            "2025-09-30",
            "상품명 변경",
            "ACE 글로벌반도체TOP4 Plus SOLACTIVE",
            "ACE 글로벌반도체TOP4 Plus",
            "동일 상품의 이름을 연결하고 지수 산출사 표기 삭제를 규칙 변경으로 집계하지 않습니다.",
            _notice(4361),
        ),
        _event(
            "2026-10-22",
            "2026-11-05",
            "기초지수 정기변경",
            "기초지수 10종목",
            "11월에는 10종목을 유지하고 비중만 조정한다고 공지했습니다.",
            "종목이 같아도 비중은 바뀔 수 있습니다. 변경 전후 공식 지수 비중을 비교하세요.",
            _notice(7202),
        ),
    ),
    "469150": (
        _event(
            "2026-02-25",
            "2026-03-05",
            "상품·기초지수 명칭 변경",
            "ACE AI반도체포커스 · FnGuide AI 반도체 포커스",
            "ACE AI반도체TOP3+ · FnGuide AI 반도체 TOP3+",
            "명칭에 상위 세 종목이 드러납니다. 이 공시만으로 집중 비중이 늘었다고 볼 수 없습니다.",
            _notice(5343),
            supplement="https://kind.krx.co.kr/external/2026/02/25/000043/20260225000072/68629.htm",
        ),
        _event(
            "2026-12-09",
            "2026-12-14",
            "기초지수 정기변경",
            "테크윙·ISC·파두 편출",
            "코리아써키트·피에스케이홀딩스·SFA반도체 편입으로 20종목 유지",
            "기존 규칙으로도 편입 종목은 바뀝니다. 교체 종목과 상위 세 종목의 비중 효과를 나눠 검증하세요.",
            _notice(7563),
        ),
    ),
    "483340": (
        _event(
            "2025-12-02",
            "2025-12-04",
            "운용사 수시변경 공지",
            "구글과 공급망 외에도 동반성장이 기대되는 경쟁사를 포함했습니다.",
            "운용사는 구글이 직접 투자한 기업으로 범위를 조정하고 12월 4일 설정 바스켓에 반영할 예정이라고 공지했습니다.",
            "비교지수 규칙과 별개인 운용사 공지입니다. 실제 보유와 매매 시점은 별도 자료로 확인하세요.",
            _notice(4781),
        ),
    ),
    "0127P0": (
        _event(
            "2026-06-29",
            "2026-07-28",
            "비교지수 산출사·명칭 확인 필요",
            "CRSP 미국 대형 성장주 가격지수",
            "모닝스타의 CRSP 인수에 따른 명칭 변경 공지입니다. 대상은 성장주이나 공지 표에는 가치주(Value)가 적혀 있습니다.",
            "변경 전후 지수 식별자와 가격지수 시계열 연속성을 확인할 때까지 두 시계열을 연결해 초과성과를 계산하지 마세요.",
            _notice(6342),
        ),
    ),
    "494330": (
        _event(
            "2026-12-09",
            "2026-12-14",
            "비교지수 정기변경",
            "비교지수에서 현대모비스·금호석유화학·DB하이텍·LS 편출",
            "서울보증보험·팬오션·강원랜드·iM금융지주 편입으로 비교지수 40종목 유지",
            "변경 전후 비교지수 구성과 실제 보유 내역을 대조해야 종목 선정 효과를 구분할 수 있습니다.",
            _notice(7564),
        ),
    ),
}


def review(fund):
    """Return selected post-listing notices in announcement order, frozen at the pilot cutoff."""
    ticker = fund["fund_id"]
    identity = tuple(
        fund[key]
        for key in (
            "issuer_fund_id",
            "isin",
            "strategy",
            "benchmark_id",
            "benchmark_name",
        )
    )
    if fund["scope"] != "public" or ticker not in _RULES or identity != _FUNDS[ticker]:
        raise ValueError("ACE 공개 상품과 지수 식별자가 일치해야 합니다.")
    start = exchange_date(fund["listing_date"])
    cutoff = min(exchange_date(fund["snapshot_date"]), _RULE_DAY)
    rule, question = _RULES[ticker]
    events = []
    for event in _EVENTS.get(ticker, ()):
        if not start <= event["announced"] <= cutoff:
            continue
        # The fund reflection date was first confirmed here by ACE notice 2321.
        if event["supplement"] == _notice(2321) and cutoff < "2024-07-30":
            event = dict(
                event,
                effective=None,
                supplement=None,
                implication="ETF 반영일을 별도로 확인하세요.",
            )
        events.append(event.copy())
    active = fund["strategy"] == "active"
    coverage = (
        f"{cutoff}까지 확인한 일부 공개 공시입니다. 누락된 변경이 있을 수 있습니다. "
        "반영일은 공시 기준이며 실제 매매와 성과 원인을 입증하지 않습니다."
    )
    if active:
        coverage += (
            " 비교지수의 구성과 비중만으로 운용사의 목표나 판단을 추정할 수 없습니다."
        )
    return {
        "benchmark": fund["benchmark_name"],
        "role": "비교지수" if active else "기초지수",
        "rule": rule
        if cutoff == _RULE_DAY
        else "이 기준일의 지수 규칙 원문을 확인해야 합니다.",
        "source": f"https://www.aceetf.co.kr/fund/{fund['issuer_fund_id']}",
        "as_of": cutoff,
        "coverage": coverage,
        "events": events,
        "question": question
        if cutoff == _RULE_DAY
        else "해당 시점의 지수 규정과 운용 가설을 어떻게 대조할까요?",
    }
