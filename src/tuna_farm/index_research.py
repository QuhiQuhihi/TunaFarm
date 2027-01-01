"""Public, retrospective ACE index design. Only an explicit draft save reveals the final period."""

from . import index_baskets, index_prices, issuer_research, lab_log
from . import index_study as engine
from .ace_disclosure import _FUNDS


def study(history, home, fund, params):
    ticker = fund["fund_id"]
    if (fund["scope"] != "public" or ticker not in index_baskets.DATES or fund["isin"] != _FUNDS[ticker][1]
            or fund["strategy"] != _FUNDS[ticker][2]):
        raise ValueError("ACE 공개 자료 확인 필요")
    passive = fund["strategy"] == "passive"
    rule = engine.rule_for(params, passive)
    baskets = index_baskets.load(home, ticker)
    fx = issuer_research.rates(home, fund["snapshot_date"])
    panel = index_prices.read(history, fund, baskets, fx)
    train = engine.train(panel, baskets)
    sources = {day: {k: doc[k] for k in ("url", "digest", "captured")} for day, doc in baskets.items()}
    manifest = {"version": engine.VERSION, "catalog": engine.RULES, "settings": engine.ASSUMPTIONS,
                "ticker": ticker, "name": fund["fund_name"], "style": "패시브" if passive else "액티브",
                "sources": sources, "market": fund["market_check"]["market_snapshot_id"],
                "audit": fund["market_check"]["audit_id"], "panel_digest": lab_log.digest(panel),
                "fx_digest": lab_log.digest(fx), "fund_digest": fund["sha256"], "skipped": panel["skipped"]}
    family = f"P9-{ticker}-{engine.VERSION}-{lab_log.digest(manifest)[:16]}"
    return {"manifest": manifest, "family": family, "panel": panel, "baskets": baskets, "train": train, "rule": rule}


def ref(data, rule):
    engine.label(rule)
    return data["family"].replace("-" + engine.VERSION + "-", f"-{rule}-{engine.VERSION}-")


def public_rows(data):
    m = data["manifest"]
    return [{"상품명": m["name"], "방식": m["style"], "설계안": engine.label(data["rule"]),
             "자료": "ACE 과거 설정 바스켓 표본 · 최초 공개 시각 미확인 · 원화 사후 모의분석"}]


def project(data):
    tr, panel, rule = data["train"], data["panel"], data["rule"]
    methods = {r: {k: v for k, v in t.items() if k in ("status", "return", "loss", "turnover", "reason")}
               for r, t in tr["trials"].items()}
    names = {k: row["name"] for k, row in panel["rows"].items()}
    return {"manifest": data["manifest"], "ref": ref(data, rule), "rule": rule, "names": names,
            **{k: tr[k] for k in ("dates", "end", "reserved", "stats", "failed", "ace", "simple")},
            "trials": methods, "selected": tr["trials"][rule]}


def summary(result):
    if result["status"] == "failed":
        return "산출 보류 · " + result["reason"]
    return f'수익률 {result["return"]:+.2f}% · 최대 낙폭 {result["loss"]:.2f}%'


def differences(result):
    selected = result["selected"]
    if "net" not in selected:
        return []
    lines = []
    for name, other in (("ACE ETF", result["ace"]), ("전체 동일비중", result["simple"])):
        if "net" in other:
            gain = selected["return"] - other["return"]
            loss = selected["loss"] - other["loss"]
            lines.append(f"{name} 대비 수익률 차이 {gain:+.2f}%p · 최대 낙폭 차이 {loss:+.2f}%p")
    return lines


def comparison(result):
    selected, ace, simple = result["selected"], result["ace"], result["simple"]
    lines = ["설계안 순" + summary(selected) if "net" in selected else summary(selected),
             "ACE ETF " + summary(ace), "전체 동일비중 " + summary(simple), *differences(result)]
    if "net" in selected:
        lines.append(f'누적 회전율 {selected["turnover"]:.2f}% · 합산 비용 {selected["cost_bp"]:.2f}bp · '
                     f'거래대금 절반 가정 시 최대 {selected["stress_days"]:.2f}일')
        if selected["status"] == "review":
            lines.append("유동성 점검 필요 · 하루에 비중을 조정하기 어려울 수 있습니다.")
    return lines


def _evidence(data, result, reused):
    tr, rule = data["train"], data["rule"]
    m = data["manifest"]
    def period(days):
        return f"{days[0]} ~ {days[-1]} · {len(days)-1}일"
    return "\n".join([
        f'{m["name"]} · {m["style"]} · {ref(data, rule)}', engine.label(rule),
        "원화 사후 모의분석 · 설정 바스켓 최초 공개 시각 미확인 · 100억 원 · 거래금액당 10bp",
        f'설계 구간 {period(tr["dates"])} · {len(tr["trials"])}개 규칙 중 {tr["failed"]}개 실패',
        *comparison({**tr, "selected": tr["trials"][rule]}),
        f'검증 구간 {period(result["dates"])} · ' + ("재사용 · 탐색용" if reused else "첫 저장 · 규칙 고정 후 계산"),
        *comparison(result),
        "기간이 짧아 가설 채택을 보류합니다. 새 자료에서 다시 검증하세요.",
    ])


def freeze(path, owner, data, draft):
    """Commit a rule and the analyst's thesis fingerprint before computing the continuation."""
    tr, rule, m = data["train"], data["rule"], data["manifest"]
    # Group all releases for this ETF to flag repeated use even if a source was recaptured.
    exp = "P9-" + m["ticker"]
    key = lab_log.digest([owner, ref(data, rule), draft])
    trial = tr["trials"][rule]
    failed = trial["status"] == "failed"
    lab_log.append(path, "historical", exp, owner, [(key, "failed" if failed else "frozen", {
        "selection": key, "ref": ref(data, rule), "rule": rule, "manifest": m, "train": tr,
        "draft_digest": lab_log.digest(draft),
    })])
    if failed:
        return (f'{m["name"]} · {ref(data, rule)}\n{engine.label(rule)}\n'
                f'설계 실패 · {trial["reason"]}\n검증 구간은 열지 않았습니다.')
    records = lab_log.history(path, "historical", exp)
    for row in records:
        if row["event"] == "checked" and row["selection"] == key:
            return row["evidence"]
    reused = next(r for r in records if r["event"] == "frozen")["selection"] != key
    result = engine.validate(data["panel"], data["baskets"], tr, rule)
    evidence = _evidence(data, result, reused)
    lab_log.append(path, "historical", exp, owner, [(key + "-test", "checked", {
        "selection": key, "validation": result, "reused": reused, "evidence": evidence,
    })])
    return evidence
