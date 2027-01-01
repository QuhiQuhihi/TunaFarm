"""Hypothetical rebalances for ACE pilot training. Only fund identities come from the pilot."""

from copy import deepcopy
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import pairwise

_PHASES = ("forecast", "announcement", "implementation", "post")
_SPLIT_REVIEW = "분할 매수의 비용 효과는 같은 조건의 대안과 비교해야 한다."


@dataclass(frozen=True)
class _ManagerPlan:
    """Equity percentages and reasons in security order, frozen before announcement."""
    opening: tuple[int, ...]
    targets: tuple[int, ...]
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class _Scenario:
    nav: int
    manager: _ManagerPlan | None = None
    monday: date = date(2026, 10, 19)
    prior: tuple[int, ...] = (46, 35, 19, 0)
    forecast: tuple[int, ...] = (48, 32, 0, 20)
    announced: tuple[int, ...] = (47, 31, 0, 22)
    corrected: tuple[int, ...] = (49, 30, 0, 21)
    cash: int = 1
    partial: bool = False
    us_session: bool = False
    index_returns: tuple[float, ...] = (.004, -.002, .003)
    nav_returns: tuple[float, ...] = (.0039, -.0024, .0031)
    question: str = "모의 지수 변경을 어떻게 추종할까?"
    choice: str = "현금 비중을 유지하고 D를 나눠 매수하는 안을 검토한다."
    finding: str = "모의 예측에서 C가 빠지고 D가 편입된다."
    hypothesis: str = "D 편입을 나누면 시장 충격을 줄일 수 있다."
    counterargument: str = "편입 지연으로 지수와 차이가 커질 수 있다."
    next_check: str = "공시 후 D의 호가와 경매 거래대금을 확인한다."
    followup: str = "체결 비용과 지수 대비 수익률 차이는 따로 확인한다."

    @property
    def securities(self):
        return ("SIM-A", "SIM-B", "SIM-C", "SIM-D", "SIM-E", "SIM-F")[:len(self.prior)]

    def at(self, offset, clock):
        return f"{self.monday + timedelta(days=offset)}T{clock}:00+09:00"

    def reserve_cash(self, weights):
        # In passive examples, fund the cash balance from the largest position.
        return (weights[0] - self.cash, *weights[1:], self.cash)


_SCENARIOS = {
    "0155M0": _Scenario(nav=100_000_000, followup=_SPLIT_REVIEW),
    "0087F0": _Scenario(
        nav=150_000_000, cash=3, nav_returns=(.006, -.003, .005),
        manager=_ManagerPlan(
            opening=(43, 32, 22, 0), targets=(50, 27, 8, 12),
            reasons=("가상 수주 증가를 예상해 비중 확대", "가상 수익성 둔화로 비중 축소",
                     "가상 회복 가설에 따라 일부 보유", "가상 신규 사업의 불확실성을 고려해 분할 편입"),
        ),
        question="모의 지수 변경 후 C의 일부 보유를 유지할까?",
        choice="C의 일부를 유지하는 운용안을 검토한다.",
        hypothesis="C의 회복 가능성이 있어 일부 보유를 제안한다.",
        counterargument="C의 실적 악화가 이어질 수 있다.",
        next_check="C의 수주 감소가 계속되면 가설을 재검토한다.",
        followup="기간 초과수익만으로 C의 기여를 확정할 수 없어 종목별 기여도와 수주를 확인한다.",
    ),
    "435040": _Scenario(nav=200_000_000, partial=True, followup=_SPLIT_REVIEW),
    "469150": _Scenario(
        nav=120_000_000, monday=date(2026, 11, 2),
        prior=(33, 31, 26, 10), forecast=(36, 30, 25, 9),
        announced=(38, 29, 24, 9), corrected=(37, 30, 25, 8),
        index_returns=(.009, -.005, .002), nav_returns=(.0088, -.0051, .0021),
        question="모의 지수에서 SIM-A의 비중이 오를 때 현금 1%를 어떻게 확보할까?",
        choice="SIM-A의 비중을 모의 지수보다 1%포인트 낮춰 결제 현금을 확보하는 안을 검토한다.",
        finding="모의 예측에서 SIM-A의 지수 비중은 33%에서 36%로 오른다.",
        hypothesis="나머지 세 종목을 지수 비중에 맞추면 현금 확보에 따른 비중 차이를 SIM-A 한 종목에서 관리할 수 있다.",
        counterargument="SIM-A가 급등하면 이 종목에 집중된 비중 차이로 추종 성과가 악화될 수 있다.",
        next_check="발표 후 SIM-A만 줄이는 안과 네 종목을 비례해 줄이는 안의 종목별 비중 차이를 비교한다.",
    ),
    "446770": _Scenario(
        nav=200_000_000, monday=date(2026, 11, 9), partial=True, us_session=True,
        prior=(38, 31, 21, 10), forecast=(34, 28, 20, 18),
        announced=(35, 27, 19, 19), corrected=(34, 28, 18, 20),
        index_returns=(-.003, .007, .004), nav_returns=(-.0031, .0064, .0038),
        question="모의 글로벌 반도체 지수에서 SIM-D의 비중이 늘면 매수를 나눌까?",
        choice="SIM-D의 매수 물량을 나누고 미체결분에 해당하는 현금을 따로 점검하는 안을 검토한다.",
        finding="모의 예측에서 SIM-D의 지수 비중은 10%에서 18%로 오른다.",
        hypothesis="SIM-D를 여러 차례에 걸쳐 매수하면 한 번에 주문할 때보다 시장 충격을 줄일 수 있다.",
        counterargument="매수가 늦어지면 현금 비중이 계획한 1%를 넘어 지수와의 차이가 커질 수 있다.",
        next_check="발표 후 SIM-D의 매수 예정액을 당일 거래대금 및 종가 경매 거래대금과 비교한다.",
    ),
    "0279G0": _Scenario(
        nav=180_000_000, monday=date(2026, 12, 14), us_session=True,
        prior=(28, 22, 19, 15, 10, 6), forecast=(26, 23, 17, 16, 11, 7),
        announced=(25, 24, 17, 17, 10, 7), corrected=(25, 24, 17, 16, 11, 7),
        index_returns=(.012, -.008, .003), nav_returns=(.0117, -.0079, .0028),
        question="모의 미국 AI 지수의 여섯 종목을 조정할 때 매도 대금으로 매수액을 충당할 수 있을까?",
        choice="SIM-A와 SIM-C의 매도 대금으로 나머지 네 종목을 매수하고 현금 1%를 유지하는 안을 검토한다.",
        finding="모의 예측에서 SIM-A와 SIM-C의 합산 비중은 47%에서 43%로 낮아진다.",
        hypothesis="두 종목의 매도와 네 종목의 매수 시점을 맞추면 추가 현금 없이 비중을 조정할 수 있다.",
        counterargument="매도 체결이 늦거나 비용이 예상보다 크면 결제 자금이 부족해질 수 있다.",
        next_check="발표 후 여섯 종목의 예상 체결 금액과 거래 비용을 반영해 결제일별 현금 잔액을 확인한다.",
    ),
    "0252V0": _Scenario(
        nav=160_000_000, monday=date(2026, 12, 7), cash=2, us_session=True,
        prior=(41, 32, 27, 0), forecast=(39, 34, 19, 8),
        announced=(39, 32, 17, 12), corrected=(38, 33, 19, 10),
        index_returns=(-.006, .005, .008), nav_returns=(-.0059, .0047, .0078),
        question="모의 미국 CPU 지수에 SIM-D가 새로 들어오면 어떤 종목을 줄여 매수 자금을 마련할까?",
        choice="SIM-A와 SIM-C를 줄여 SIM-D를 편입하고 현금 2%를 남기는 안을 검토한다.",
        finding="모의 예측에서 SIM-D가 8%로 신규 편입되고 SIM-C의 비중은 27%에서 19%로 낮아진다.",
        hypothesis="SIM-C의 비중 축소로 마련한 자금을 SIM-D에 배분하면 결제 현금을 유지할 수 있다.",
        counterargument="SIM-D의 편입 비중이 예상보다 커지면 SIM-C 매도 대금만으로는 부족할 수 있다.",
        next_check="지수 변경 발표 후 SIM-D의 편입 비중을 확인하고 다른 종목의 조정분까지 합산해 자금을 다시 계산한다.",
    ),
    "483340": _Scenario(
        nav=200_000_000, monday=date(2026, 10, 19), cash=3, us_session=True,
        prior=(40, 27, 20, 13), forecast=(42, 26, 19, 13),
        announced=(43, 25, 18, 14), corrected=(42, 25, 18, 15),
        manager=_ManagerPlan(
            opening=(39, 25, 21, 12), targets=(36, 31, 16, 14),
            reasons=("플랫폼 집중도 완화", "클라우드 연산 수요 증가 예상",
                     "광고 매출 둔화 위험", "데이터센터 통신망 증설 수혜 예상"),
        ),
        index_returns=(.006, -.004, .005), nav_returns=(.007, -.005, .007),
        question="모의 클라우드 투자 확대에 대비해 플랫폼 비중을 줄이고 연산 장비 비중을 늘릴까?",
        choice="플랫폼 SIM-A를 39%에서 36%로 줄이고 연산 장비 SIM-B를 25%에서 31%로 늘리는 안을 검토한다.",
        finding="모의 비교지수에서 SIM-A는 40%에서 42%로 늘고 SIM-B는 27%에서 26%로 줄어들 전망이다.",
        hypothesis="클라우드 투자가 늘면 플랫폼 매출보다 연산 장비 수주가 먼저 증가할 수 있다.",
        counterargument="기존 장비의 가동률이 낮으면 클라우드 사용량이 늘어도 신규 주문은 적을 수 있다.",
        next_check="SIM-B의 신규 수주가 늘지 않으면 장비 비중 확대를 재검토한다.",
        followup="SIM-B의 수주 변화와 종목별 수익 기여도를 대조해 장비 비중 확대의 효과를 점검한다.",
    ),
    "483320": _Scenario(
        nav=180_000_000, monday=date(2026, 10, 26), cash=3, us_session=True,
        prior=(45, 25, 20, 10), forecast=(46, 24, 18, 12),
        announced=(47, 24, 17, 12), corrected=(46, 24, 17, 13),
        manager=_ManagerPlan(
            opening=(43, 26, 18, 10), targets=(37, 30, 23, 7),
            reasons=("가속기 단일 종목 집중도 완화", "고대역폭 메모리 수요 증가 예상",
                     "첨단 패키징 공급 부족 예상", "범용 부품 가격 하락 위험"),
        ),
        index_returns=(.014, -.007, .006), nav_returns=(.011, -.008, .007),
        question="모의 AI 가속기 공급망에서 메모리와 패키징의 비중을 늘릴까?",
        choice="가속기 SIM-A를 37%로 줄이고 메모리 SIM-B와 패키징 SIM-C의 합산 비중을 53%로 늘리는 안을 검토한다.",
        finding="모의 포트폴리오에서 SIM-B와 SIM-C의 합산 비중은 44%다. 모의 비교지수의 예측 비중은 42%다.",
        hypothesis="메모리와 패키징 공급이 부족하면 두 공급사의 가격 협상력이 높아질 수 있다.",
        counterargument="증설이 빨라지면 공급 부족이 풀리고 부품 가격이 하락할 수 있다.",
        next_check="메모리 계약 가격이 내리고 패키징 납기가 짧아지면 두 종목의 비중을 재검토한다.",
        followup="SIM-A를 줄인 효과와 SIM-B·SIM-C를 늘린 효과를 나눠 확인한다.",
    ),
    "483330": _Scenario(
        nav=220_000_000, monday=date(2026, 11, 2), cash=3, us_session=True,
        prior=(41, 32, 17, 10), forecast=(43, 30, 18, 9),
        announced=(44, 31, 16, 9), corrected=(42, 32, 17, 9),
        manager=_ManagerPlan(
            opening=(38, 31, 18, 10), targets=(42, 34, 14, 7),
            reasons=("기업용 AI 구독 확대 예상", "업무용 앱의 유료 전환 기대",
                     "추론 비용 상승 위험", "서버 교체 주기 장기화 예상"),
        ),
        index_returns=(-.004, .009, .003), nav_returns=(-.005, .011, .004),
        question="모의 생성형 AI 서비스의 유료 전환을 기대하고 구독형 소프트웨어 비중을 높일까?",
        choice="기업용 구독 서비스 SIM-A와 업무용 앱 SIM-B의 합산 비중을 69%에서 76%로 늘리는 안을 검토한다.",
        finding="모의 비교지수의 예측 비중을 합하면 SIM-A와 SIM-B는 73%로 현재 포트폴리오보다 4%포인트 높다.",
        hypothesis="유료 전환이 늘면 반복 매출이 증가해 추론 비용 부담을 흡수할 수 있다.",
        counterargument="기업 고객의 할인 요구가 커지면 유료 사용자가 늘어도 이익률이 낮아질 수 있다.",
        next_check="유료 전환율이 올라가도 사용자당 이익이 줄면 비중 확대를 재검토한다.",
        followup="SIM-A와 SIM-B의 실적에서 유료 전환율과 사용자당 이익이 함께 개선됐는지 확인한다.",
    ),
    "0127P0": _Scenario(
        nav=300_000_000, monday=date(2026, 11, 9), cash=4, us_session=True,
        prior=(36, 29, 21, 14), forecast=(38, 28, 20, 14),
        announced=(38, 27, 21, 14), corrected=(39, 27, 21, 13),
        manager=_ManagerPlan(
            opening=(34, 30, 22, 10), targets=(29, 25, 28, 14),
            reasons=("장기 금리 상승 위험 완화", "높은 성장 기대에 따른 가격 부담",
                     "현재 현금흐름이 견조하다고 가정", "낮은 차입 의존도 선호"),
        ),
        index_returns=(.008, .006, -.002), nav_returns=(.006, .005, -.001),
        question="모의 미국 대형 성장주 포트폴리오에서 장기 금리 상승에 대비해 비중을 조정할까?",
        choice="금리에 민감하다고 가정한 SIM-A와 SIM-B를 각각 5%포인트 줄여 SIM-C와 SIM-D에 배분하는 안을 검토한다.",
        finding="SIM-A와 SIM-B의 모의 보유 비중은 합계 64%다. 비교지수의 예측 비중은 66%다.",
        hypothesis="장기 금리가 오르면 현재 현금흐름이 견조하고 차입 부담이 낮은 기업이 상대적으로 유리할 수 있다.",
        counterargument="금리가 내리면 높은 성장 기대를 반영한 종목의 반등을 놓칠 수 있다.",
        next_check="장기 금리와 네 종목의 이익 전망을 함께 확인해 비중 조정의 근거를 재검토한다.",
        followup="금리 변동과 개별 종목의 이익 전망 변화를 구분해 SIM-A와 SIM-B의 축소 효과를 점검한다.",
    ),
    "494330": _Scenario(
        nav=160_000_000, monday=date(2026, 11, 30), cash=4,
        prior=(30, 32, 22, 16), forecast=(29, 35, 21, 15),
        announced=(30, 34, 20, 16), corrected=(29, 34, 20, 17),
        manager=_ManagerPlan(
            opening=(31, 28, 23, 14), targets=(35, 21, 30, 10),
            reasons=("자사주 소각 가능성 반영", "주주환원 이행 지연 위험",
                     "배당 재원 유지 기대", "차입을 통한 배당 위험"),
        ),
        index_returns=(.002, -.006, .004), nav_returns=(.004, -.005, .003),
        question="모의 주주환원 계획의 이행 가능성을 고려해 SIM-B 대신 SIM-A와 SIM-C를 늘릴까?",
        choice="SIM-B를 28%에서 21%로 줄이고 자사주 소각과 배당 여력을 가정한 SIM-A와 SIM-C를 늘리는 안을 검토한다.",
        finding="모의 비교지수에서 SIM-B의 예측 비중은 35%로 현재 보유 비중보다 7%포인트 높다.",
        hypothesis="자사주 소각을 실행하거나 영업현금으로 배당을 충당하는 기업이 더 꾸준히 주주에게 이익을 돌려줄 수 있다.",
        counterargument="SIM-B가 예상보다 빨리 주주환원을 이행하면 비중 축소가 불리할 수 있다.",
        next_check="소각 완료 내역과 현금흐름표를 확보한 뒤 각 기업의 주주환원 이행 여부를 비교한다.",
        followup="SIM-A의 자사주 소각 여부와 SIM-C의 배당 재원을 확인한 뒤 종목별 수익 기여도와 대조한다.",
    ),
    "0221Z0": _Scenario(
        nav=100_000_000, monday=date(2026, 12, 14), cash=5,
        prior=(36, 30, 22, 12), forecast=(39, 29, 21, 11),
        announced=(40, 28, 20, 12), corrected=(38, 31, 20, 11),
        manager=_ManagerPlan(
            opening=(37, 29, 19, 10), targets=(29, 25, 24, 17),
            reasons=("임상 결과에 따른 급락 위험 완화", "동일 적응증에 대한 노출 축소",
                     "서로 다른 개발 단계에 분산", "진단 매출을 통한 수익원 다변화"),
        ),
        index_returns=(-.012, .006, .009), nav_returns=(-.008, .005, .007),
        question="모의 코스닥 바이오 포트폴리오에서 같은 적응증의 임상 위험을 줄일까?",
        choice="SIM-A와 SIM-B의 합산 비중을 66%에서 54%로 줄이고 SIM-C와 SIM-D로 분산하는 안을 검토한다.",
        finding="모의 비교지수에서 SIM-A와 SIM-B의 예측 비중은 합계 68%로 현재 보유 비중보다 2%포인트 높다.",
        hypothesis="두 종목이 같은 질환의 치료제를 개발한다고 가정하면 개발 단계와 수익원을 나눠 동반 하락 위험을 줄일 수 있다.",
        counterargument="임상 결과가 양호하면 두 종목의 비중을 줄인 만큼 상승에 덜 참여하게 된다.",
        next_check="두 종목의 적응증과 임상 일정을 대조해 위험이 겹치는지 확인한다.",
        followup="SIM-A와 SIM-B의 동반 하락 여부와 SIM-C·SIM-D의 체결 비용을 별도로 점검한다.",
    ),
}


def example_choice(ticker):
    """Return the illustrative proposal for the forecast, independent of later fills."""
    return _SCENARIOS[ticker].choice


def outcome_comment(ticker, left=0):
    """State the observed fill status and leave attribution for a separate check."""
    scenario = _SCENARIOS[ticker]
    if left:
        note = f"미체결 {left:,.0f}주가 남았다. 잔여 주문과 호가를 다시 대조한다."
        if not scenario.manager:
            return note
    else:
        note = "주문 수량을 모두 체결했다."
    return f"{note} {scenario.followup}"


def _versions(case_id, scenario):
    # A fixed valuation basis isolates the hypothetical correction from price moves.
    rows = (
        ("prior_drifted", scenario.at(0, "15:40"), scenario.prior),
        ("forecast", scenario.at(0, "16:00"), scenario.forecast),
        ("announced", scenario.at(1, "16:00"), scenario.announced),
        ("corrected", scenario.at(2, "10:00"), scenario.corrected),
        ("effective", scenario.at(3, "15:35"), scenario.corrected),
    )
    files = {}
    for name, available_at, weights in rows:
        vector = {sid: value / 100 for sid, value in zip(scenario.securities, weights, strict=True)}
        files[name] = {"source_ref": f"{case_id}-{name}", "available_at": available_at,
                       "weights": {**vector, "CASH": 0}}
    return files


def _opening(case_id, scenario, prior, opening, targets):
    sectors = ("가상 산업 1", "가상 산업 1", "가상 산업 2", "가상 산업 3", "가상 산업 2", "가상 산업 3")
    reasons = {"SIM-A": "결제 현금 확보를 위해 가상 A 비중 축소"}
    if scenario.manager:
        reasons = dict(zip(scenario.securities, scenario.manager.reasons, strict=True))
    reasons["CASH"] = "가상 결제 자금 확보"
    rows = []
    for i, sid in enumerate((*scenario.securities, "CASH")):
        cash = sid == "CASH"
        row = {
            "security_id": sid, "is_cash": cash, "sector": "현금" if cash else sectors[i],
            "issuer_id": "CASH" if cash else f"SIM-ISSUER-{sid[-1]}",
            "name": "현금" if cash else f"가상 종목 {sid[-1]}",
            "fund_weight": opening[i] / 100, "benchmark_weight": prior[sid],
        }
        if sid in reasons:
            row["rationale"] = reasons[sid]
        if scenario.manager:
            row["target_weight"] = targets[i] / 100
        rows.append(row)
    return {"source_ref": f"{case_id}-opening", "observed_at": scenario.at(0, "15:30"),
            "available_at": scenario.at(0, "15:45"), "rows": rows}


def _trading(case_id, scenario, opening, targets):
    # Simulated no-flow book. Quoted weight uses gross absolute trade value, including sales.
    trades = [(targets[i] - opening[i]) * scenario.nav // 100 for i in range(len(scenario.securities))]
    gross = sum(map(abs, trades))
    # All marks use the simulated KRW close. Overseas examples fill later in the US session (KST).
    fill_day, fill_time, report_time = (3, "23:45", "23:50") if scenario.us_session else (4, "10:15", "10:20")
    basket, observations, orders, fills = [], [], [], []
    for i, sid in enumerate(scenario.securities):
        value = trades[i]
        price = (50000, 25000, 40000, 20000, 30000, 15000)[i]
        quantity, remainder = divmod(abs(value), price)
        if remainder:
            raise ValueError("simulated trade must use whole units")
        basket.append({"security_id": sid, "weight": abs(value) / gross, "trade_value": value})
        for day, mark, half_spread, millions in (
            (2, price + (100, -200, 150, -100, 50, -90)[i], 10, (250, 320, 400, 350, 240, 180)[i]),
            (3, price, (15, 10, 10, 20, 10, 15)[i], (200, 300, 320, 150, 200, 210)[i]),
        ):
            observed_at = scenario.at(day, "15:30")
            observations.append({
                "security_id": sid, "source_ref": f"{case_id}-quotes-{observed_at[8:10]}",
                "observed_at": observed_at, "available_at": scenario.at(day, "15:35"),
                "price": mark, "bid": mark - half_spread, "ask": mark + half_spread,
                "daily_value": millions * 1_000_000, "auction_value": millions * 100_000,
                "volatility": (.22, .19, .25, .31, .26, .34)[i] if day == 2 else (.23, .18, .27, .37, .24, .33)[i],
            })
        order_id = f"{case_id}-order-{i + 1}"
        side = "buy" if value > 0 else "sell"
        orders.append({"order_id": order_id, "security_id": sid, "side": side, "quantity": quantity,
                       "reference_price": price, "estimated_cost_bps": (6, 8, 8, 12, 7, 9)[i]})
        filled = quantity // 2 if scenario.partial and sid == "SIM-D" else quantity
        fills.append({
            "fill_id": f"{case_id}-fill-{i + 1}", "order_id": order_id, "security_id": sid,
            "side": side, "quantity": filled, "price": price + (25, 5, -30, 40, 10, 15)[i],
            "fees": filled * price // 10000, "executed_at": scenario.at(fill_day, fill_time),
            "available_at": scenario.at(fill_day, report_time),
        })
    market = {
        "basket": basket, "observations": observations, "currency": "KRW",
        "baseline_at": scenario.at(2, "15:45"), "current_at": scenario.at(3, "15:45"),
        "basket_available_at": scenario.at(2, "11:00"), "participation_rate": .10, "max_age_hours": 1,
    }
    execution = {
        "orders": orders, "fills": [], "fills_complete": False, "nav": scenario.nav,
        "currency": "KRW", "benchmark": "가상 효력일 종가", "estimate_frozen_at": scenario.at(2, "11:00"),
        "reference_available_at": scenario.at(3, "15:40"),
    }
    return market, execution, fills


def _tracking(case_id, scenario):
    def series(values):
        return [{"start_at": scenario.at(start, "15:30"), "end_at": scenario.at(end, "15:30"),
                 "available_at": scenario.at(end, "17:00"), "return": value}
                for (start, end), value in zip(pairwise((2, 3, 4, 7)), values, strict=True)]

    return {"source_ref": f"{case_id}-returns", "basis": "price", "frequency": "daily",
            "periods_per_year": 252, "index_returns": series(scenario.index_returns),
            "nav_returns": series(scenario.nav_returns)}


def demo_case(fund):
    """Build independent stage inputs, without reading public positions, dates or performance."""
    ticker = fund["fund_id"]
    case_id = f"SIM-{ticker}-v1"
    scenario = _SCENARIOS[ticker]
    active = scenario.manager is not None
    if fund["strategy"] != ("active" if active else "passive"):
        raise ValueError("Fund strategy differs from the simulated mandate")
    reference = {"currency": fund["currency"], "benchmark_id": fund["benchmark_id"]}
    context = {
        **reference, "data_kind": "synthetic", "fund_id": ticker, "strategy": fund["strategy"],
        "fund_name": fund["fund_name"], "hedge_policy": "모의 환헤지 없음 · 원화 환산",
        "mandate": "모의 액티브 · 비교지수 대비 초과수익 추구" if active else f"모의 패시브 · 현금 {scenario.cash}% 유지 가정",
        "owner": "sim-active-pm" if active else "sim-passive-pm", "reviewer": "sim-reviewer",
        "announcement_at": scenario.at(1, "16:00"), "effective_at": scenario.at(3, "15:30"),
    }
    files = _versions(case_id, scenario)
    if scenario.manager:
        opening = (*scenario.manager.opening, scenario.cash)
        targets = (*scenario.manager.targets, scenario.cash)
    else:
        opening = scenario.reserve_cash(scenario.prior)
        targets = scenario.reserve_cash(scenario.corrected)
    portfolio = _opening(case_id, scenario, files["prior_drifted"]["weights"], opening, targets)
    market, execution, fills = _trading(case_id, scenario, opening, targets)
    runs = []
    cutoffs = (scenario.at(0, "17:00"), scenario.at(1, "17:00"), scenario.at(3, "16:00"), scenario.at(7, "18:00"))
    for phase, cutoff in zip(_PHASES, cutoffs, strict=True):
        index = {k: v for k, v in files.items() if v["available_at"] <= cutoff}
        run = {
            "case_id": case_id, "run_id": f"{case_id}-{phase}",
            "context": {**context, "phase": phase, "as_of": cutoff, "input_ref": f"{case_id}-{phase}-input"},
            "portfolio": {**reference, **portfolio},
            "index": {"valuation_basis": "동일한 가상 원화 평가 가격 · 미편입 0 확인", **index},
        }
        if phase in ("implementation", "post"):
            run.update(market=market, execution=execution)
        if phase == "post":
            run["execution"] = {**execution, "fills_complete": True, "fills": fills}
            run["tracking"] = {**reference, **_tracking(case_id, scenario)}
        runs.append(deepcopy(run))

    note = {
        "id": f"{case_id}-memo", "kind": "note", "origin": "human", "owner": context["owner"],
        "run_id": runs[0]["run_id"], "source_refs": [files["forecast"]["source_ref"], portfolio["source_ref"]],
        "finding": scenario.finding,
        "hypothesis": scenario.hypothesis,
        "counterargument": scenario.counterargument,
        "next_check": scenario.next_check,
    }
    return {
        **reference, "schema": "ace-rebalance-v1", "case_id": case_id, "data_kind": "synthetic",
        "fund_id": ticker, "strategy": fund["strategy"], "isin": fund["isin"],
        "question": scenario.question,
        "horizon": "모의 예측부터 효력일 이후 두 거래일까지", "runs": runs, "note": note,
    }
