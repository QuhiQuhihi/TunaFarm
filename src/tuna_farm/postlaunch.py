"""ACE launch research. Local calculations and private records never become model context."""

from . import (
    lab_log,
    peer_study,
    postlaunch_archive,
    postlaunch_demand,
    postlaunch_methods,
    postlaunch_peers,
    postlaunch_performance,
    postlaunch_theses,
)


def study(history, home, fund, window, captures, *, personal=True):
    ticker = fund["fund_id"]
    thesis = postlaunch_theses.read(fund)
    methods = postlaunch_methods.review(fund)
    perf = postlaunch_performance.assess(history, fund, captures=captures)
    # ACE's notice names two different styles. Do not infer the continuity of the series.
    if ticker == "0127P0" and any("확인 필요" in e["category"] for e in methods["events"]):
        perf["issuer"].update(difference=None, reason="성장주·가치주 표기가 달라 비교지수 연결과 격차 해석을 보류합니다.")
    peers = postlaunch_peers.review(history, fund, window, methods)
    archive = postlaunch_archive.read(home, fund) if personal else {
        "status": "shared", "reason": "공동 화면에서는 개인 기록을 열지 않습니다.", "digest": None, "horizons": {}}
    demand = postlaunch_demand.assess(history, home, captures, fund, perf, archive)
    result = {"ticker": ticker, "name": fund["fund_name"], "style": "패시브" if fund["strategy"] == "passive" else "액티브",
              "listing": fund["listing_date"], "day": fund["snapshot_date"], "window": window,
              "as_of": fund["as_of"], "capture": fund["sha256"], "sources": fund["sources"],
              "thesis": thesis, "methods": methods, "peers": peers, "performance": perf,
              "demand": demand, "archive": archive, "proposal": peer_study.proposal(ticker, fund["fund_name"])}
    result["ref"] = f"P11-{ticker}-{window}-v1-{lab_log.digest(result)[:16]}"
    return result


def pct(value, suffix="%"):
    return "—" if value is None else f"{value:+,.2f}{suffix}"


def money(value, *, signed=False):
    if value is None:
        return "—"
    return (f"{value/1e8:+,.2f}" if signed else f"{value/1e8:,.2f}") + "억"


def aum_gap(value):
    if value is None:
        return "—"
    if abs(value) <= 50_000_000:
        return "반올림 범위 내"
    return money(value, signed=True) + " (±0.5억)"


def _direction(value, up, down):
    if value is None:
        return "판단 보류"
    return up if value > 0 else down if value < 0 else "동일"


def public_rows(data):
    """Allowlist public descriptions and directions. No reference derived from the archive."""
    peers, methods, thesis = data["peers"], data["methods"], data["thesis"]
    domestic, foreign = peers["domestic"], peers["foreign"]
    issuer = data["performance"]["issuer"]
    return [{"상품명": data["name"], "운용 방식": data["style"], "기준일": data["day"],
             "출시 전 공개 취지": thesis["thesis"] if thesis["scope"] == "before" else "출시 전 자료 미확인",
             "상장 당시 지수": thesis["benchmark"], "현재 " + methods["role"]: methods["benchmark"],
             "공시 규칙": methods["rule"], "검토한 변경": [
                 {k: e[k] for k in ("category", "announced", "rule_date", "effective", "before", "after", "method_change")}
                 for e in methods["events"]],
             "ETF 반영 전후 시장가격 방향": [
                 {label: _direction(e[key]["return"] if e[key] else None, "상승", "하락")
                  for label, key in (("이전 20거래일", "before"), ("이후 20거래일", "after"))}
                 for e in peers["events"]],
             "상장 후 공시 NAV": _direction(issuer["nav"], "상승", "하락"),
             "공시 지수와 단순 차이": _direction(issuer["difference"], "상회", "하회"),
             "최초 좌수 대비 현재 추정": _direction(data["demand"]["unit_change"], "증가", "감소"),
             "비교 기준": f'사후 선정 · 최근 {data["window"]}거래일',
             "국내 자료일": domestic["as_of"], "해외 자료일": foreign["as_of"],
             "국내 경쟁": domestic["name"], "경쟁 상품 진입": domestic["entry"], "경쟁 규칙": domestic["method"],
             "경쟁 대비 원화 수익률": {k: _direction(peers[key]["gap"] if peers[key] else None, "상회", "하회")
                              for key, k in (("early", "전반"), ("late", "후반"))},
             "해외 참고": foreign["name"], "해외 규칙": foreign["method"],
             "재검증 질문": methods["question"], "대안 가설": data["proposal"]["investor_value"]}]


def summary(data):
    issuer = data["performance"]["issuer"]
    demand, peers, methods = data["demand"], data["peers"], data["methods"]
    result = [f'{data["listing"]} 상장 → {data["day"]} 공시 NAV {pct(issuer["nav"])} · '
              f'{methods["role"]} {pct(issuer["benchmark"])} · '
              + (issuer["reason"] or f'단순 차이 {pct(issuer["difference"], "%p")}')]
    if data["style"] == "패시브":
        result.append("분배금·비용과 지수 산출 기준을 맞춰 복제 차이를 점검하세요. 누적 격차로 추적오차를 판단할 수 없습니다.")
    else:
        result.append("비교지수 비중은 운용 목표와 다를 수 있습니다. 당시 비중과 요인별 기여도를 확인하기 전에는 종목 선정 효과를 단정할 수 없습니다.")
    result.append(f'최초 순자산 {money(demand["seed"]["aum"])} → 현재 {money(demand["aum"])} · '
                  f'좌수 증감률 추정 {pct(demand["unit_pct"])} · 순유입액은 별도 확인')
    if data["archive"]["status"] != "valid":
        result.append(data["archive"]["reason"] + " 예상 수요 오차는 보류합니다.")
    else:
        for row in demand["rows"]:
            if row["expected_aum"] is not None or row["expected_return"] is not None:
                result.append(f'{row["months"]}개월 실제 − 예상　순자산 {aum_gap(row["aum_gap"])} · '
                              f'수정종가 수익률 {pct(row["return_gap"], "%p")} (— 비교 불가)')
    result.append(f'{peers["domestic"]["name"]} 대비 {data["window"]}거래일 · '
                  + (peers["issue"] or f'전반 {pct(peers["early"]["gap"], "%p")} → 후반 {pct(peers["late"]["gap"], "%p")}'))
    if not peers["events"]:
        result.append("검토한 공시에서 지수 산출 규칙 변경을 확인하지 못했습니다.")
    for event in peers["events"]:
        label = f'{event["category"]} · {event["effective"] or "반영일 미확인"}'
        result.append(label + " · " + (event["issue"] or
                      f'ETF 반영 전후 20거래일 {pct(event["before"]["return"])} → {pct(event["after"]["return"])} '
                      "(시장가격 기준, 변경 효과 판단 보류)"))
    return result


def evidence(data):
    """Keep the source fingerprint and public observations, not the personal forecast."""
    if data["archive"]["status"] == "valid":
        rows = [{k: v for k, v in row.items() if k not in ("expected_aum", "expected_return", "aum_gap", "return_gap")}
                for row in data["demand"]["rows"]]
        data = {**data, "demand": {**data["demand"], "rows": rows},
                "archive": {"status": "redacted", "digest": data["archive"]["digest"],
                            "reason": "팀 기록은 원문 식별값만 보존했습니다."}}
    head = [data["ref"], data["name"] + " · " + data["style"], data["thesis"]["thesis"], *summary(data),
            data["methods"]["question"], data["proposal"]["counterargument"]]
    return "\n".join(head) + "\n\n저장 시점의 근거 원문과 계산 결과\n" + lab_log.encode(data)
