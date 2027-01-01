"""A factual one-page summary of a frozen basket. No model or journal writes."""


def _gap(value, higher, lower):
    if abs(value) < .005:
        return "차이 0.01%p 미만"
    return f"{abs(value):.2f}%p {higher if value > 0 else lower}"


def build(study):
    metrics, c = study["metrics"], study["concentration"]
    actual, target, equal = metrics["basket"], metrics["seeds"], metrics["equal"]
    active = [m for m in study["contributions"] if m["weight"] > 0]
    same = (len(active) == len(study["seeds"]) and
            all(m["seed"] and abs(m["weight"] - 1/len(active)) < 1e-9 for m in active))
    te = 100 * (actual["tracking_error"] - equal["tracking_error"])
    dd = 100 * (actual["max_drawdown"] - target["max_drawdown"])
    performance = 100 * (actual["total_return"] - target["total_return"])
    if same:
        headline = "대표 종목 동일비중과 같은 구성 · 추적오차 0.00%"
    elif study["weighting"] == "optimized":
        headline = "전체 동일비중 대비 추적오차 " + _gap(te, "확대", "축소")
    else:
        headline = f"전체 동일비중 적용 · 대표 종목 대비 추적오차 {actual['tracking_error']:.2%}"
    if not same:
        headline += " · 대표 종목 대비 누적 수익률 " + _gap(performance, "상회", "하회")
    rule = "최적 비중" if study["weighting"] == "optimized" else "동일비중"
    largest = max(active, key=lambda r: abs(r["contribution"]))
    split = f"대표 {c['seed_weight']:.1%} · 추가 {1-c['seed_weight']:.1%}"
    points = [
        dict(label="비중 규칙", text=f"{split} · {rule}"),
        dict(label="주요 기여", text=f"{largest['name']} ({largest['symbol']}) "
             f"{100*largest['contribution']:+.2f}%p · 절대 기여도 최대"),
    ]
    risk = "대표 종목 동일비중 대비 최대 낙폭 " + _gap(dd, "확대", "축소")
    if same:
        risk = f"최대 낙폭 {actual['max_drawdown']:.2%}"
    return dict(headline=headline, points=points, risk=risk,
                outlook="", demand="", differentiation="")
