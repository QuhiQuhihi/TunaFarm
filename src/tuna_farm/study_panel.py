"""Convert verified total-return levels and information vintages to independent lab periods."""
import math
from datetime import UTC, datetime
from types import SimpleNamespace

from . import development_workspace, history, index_engine, lab
from .analysis import identity, number, required
from .lab_log import digest
from .study_evidence import METRICS, Evidence, clock, fields

VERSION = "equity-panel-v1"
_SERIES = ("benchmark", "peer", "rf")
_BASE = "data_kind currency basis hedge_policy benchmark_id peer_id periods_per_year"
_ASSUMPTIONS = "signal aum participation cost_bps as_of"


class _Levels:
    """Pin each valuation to the data available at that session's decision clock."""

    def __init__(self, data, sessions):
        self.values = {}
        self.marks = {}
        seen = set()
        self.late = 0
        for row in data["prices"]:
            fields(row, "security_id at observed_at available_at currency level source_ref",
                   "traded_value market_cap")
            required(row, "security_id source_ref")
            at, observed, known = (clock(row[k]) for k in ("at", "observed_at", "available_at"))
            if at not in sessions or observed > known or row["currency"] != data["currency"]:
                raise ValueError("시세의 평가 시각·공개 시각·거래일·통화를 확인하세요.")
            if known > at:
                self.late += 1
                continue
            if (not sessions[at] < observed <= at or observed.astimezone(at.tzinfo).date() != at.date()
                    or self.marks.setdefault(at, observed) != observed):
                raise ValueError("같은 구간의 평가 시각이 다르거나 직전 자료를 이월했습니다.")
            if number(row["level"], 0) == 0:
                raise ValueError("총수익 지수 값은 양수여야 합니다.")
            key = (row["security_id"], at)
            if (*key, known) in seen:
                raise ValueError("동일 시세와 공개 시각이 중복됩니다.")
            seen.add((*key, known))
            prior = self.values.get(key)
            if prior:
                previous = clock(prior["available_at"])
                if known < previous:
                    continue
            self.values[key] = row

    def get(self, sid, when):
        try:
            return self.values[sid, when]
        except KeyError:
            raise ValueError(f"{sid} · {when.isoformat()}까지 확인된 총수익 지수 값이 없습니다.") from None

    def change(self, sid, start, end):
        result = self.get(sid, end)["level"] / self.get(sid, start)["level"] - 1
        return number(result, -1)


def _declaration(data, spec):
    fields(data, f"schema approval_ref identity {_BASE} rf_id calendar prices universes",
           "quarters publications")
    fields(spec, f"start_at adv_days momentum_days {_ASSUMPTIONS}", "limits limits_ref methods")
    if data["schema"] != VERSION or data["data_kind"] not in ("historical", "synthetic"):
        raise ValueError("지원하는 형식의 합성 또는 과거 주식 자료를 지정하세요.")
    required(data, "approval_ref rf_id basis hedge_policy benchmark_id peer_id")
    if data["currency"] not in ("KRW", "USD") or data["basis"] not in ("total_return", "net_total_return"):
        raise ValueError("동일 통화의 총수익 지수 또는 세후 총수익 지수만 지원합니다.")
    fields(data["identity"], "universe_kind universe_id universe_provider peer_issuer benchmark_provider")
    if len({data[k + "_id"] for k in _SERIES}) < 3:
        raise ValueError("모지수·비교 상품·무위험 지수를 구분하세요.")
    for name in ("adv_days", "momentum_days"):
        if type(spec[name]) is not int or spec[name] < 1:
            raise ValueError("산출 기간은 1거래일 이상의 정수여야 합니다.")
    idea = {k: data[k] for k in _BASE.split()}
    idea.update({k: spec[k] for k in _ASSUMPTIONS.split() + ["limits", "limits_ref"] if k in spec})
    idea["input_ref"] = data["approval_ref"]
    # The actual hypothesis and idea ID come from the analyst's selected revision at registration.
    prototype = lab._idea(dict(idea, theme="검증", hypothesis="검증", counterargument="검증",
                               next_check="검증", idea_id="preview"), idea["data_kind"])
    default_methods = index_engine.generate(prototype)
    methods = spec.get("methods", default_methods)
    if not isinstance(methods, list) or not 1 <= len(methods) <= 500:
        raise ValueError("실험당 후보 1~500개가 필요합니다.")
    ids = [identity(m.get("method_id")) for m in methods if isinstance(m, dict)]
    if len(set(ids)) != len(methods):
        raise ValueError("방법론 ID가 중복되거나 누락됐습니다.")
    # Preserve even infeasible rules. Only the lab can score or mark a proposed rule as failed.
    return idea, methods


def _stock(sid, member, filing, levels, days, i, spec, universe):
    start, end = days[i:i + 2]
    # Use the preceding session for all price-derived signals. Never buy a close
    # on information first published between that valuation and its delivery.
    base = levels.get(sid, days[i - 1])
    cap = number(base.get("market_cap"), 0)
    if not cap:
        raise ValueError("발행사 시가총액은 양수여야 합니다.")
    window = [levels.get(sid, day) for day in days[i - spec["adv_days"]:i]]
    adv = math.fsum(number(price.get("traded_value"), 0) for price in window) / len(window)
    if not adv:
        raise ValueError("일평균 거래대금이 0입니다.")
    known = max(clock(x["available_at"]) for x in (universe, filing, base))
    observed = datetime.fromisoformat(filing["period_end"]).replace(tzinfo=start.tzinfo)
    if observed > known:
        raise ValueError("회계기와 자료 공개 시각을 대조하세요.")
    row = {
        "security_id": sid, "issuer_id": member["issuer_id"], "sector": member["sector"],
        "observed_at": observed.isoformat(), "available_at": known.isoformat(), "adv": adv,
        "quality": filing["operating_income"] / filing["revenue"],
        "value": filing["net_income"] / cap,
        "momentum": levels.change(sid, days[i - 1 - spec["momentum_days"]], days[i - 1]),
        "return": levels.change(sid, start, end),
    }
    for factor in index_engine.FACTORS:
        number(row[factor], -math.inf)
    evidence = {k: v for k, v in filing.items() if k not in METRICS}
    evidence.update({k: member[k] for k in ("listing_id", "source_revision") if k in member})
    evidence["signal_close"] = base["at"]
    evidence["adv_sources"] = [r["source_ref"] for r in window]
    evidence["momentum_base"] = levels.get(sid, days[i - 1 - spec["momentum_days"]])["source_ref"]
    return row, evidence


def compile_study(workspace, data, spec):
    """Build a reproducible training request. No save, experiment, model call or decision."""
    idea, methods = _declaration(data, spec)
    days = [clock(value) for value in data["calendar"]]
    start = clock(spec["start_at"])
    if (not days or sorted(set(days)) != days or start not in days or days[-1] != clock(spec["as_of"])
            or len({d.date() for d in days}) != len(days) or start >= days[-1]):
        raise ValueError("중복·역순 없는 거래일, 검증 시작일과 마지막 기준 시각을 확인하세요.")
    first = days.index(start)
    if first < max(spec["adv_days"], spec["momentum_days"] + 1):
        raise ValueError("첫 구간의 일평균 거래대금 또는 모멘텀 산출 이력이 부족합니다.")
    sessions = dict(zip(days, [datetime.min.replace(tzinfo=UTC), *days[:-1]], strict=True))
    levels = _Levels(data, sessions)
    evidence = Evidence(workspace, data)
    periods, trace = [], []
    previous = set()
    series = {k: data[k + "_id"] for k in _SERIES}
    for i in range(first, len(days) - 1):
        begin, end = days[i:i + 2]
        try:
            levels.get(series["benchmark"], begin)
            source, selection = evidence.at(levels.marks[begin])
            if previous - selection.keys():
                raise ValueError("이전 종목의 편출·평가 근거가 필요합니다. 누락을 전량 매도로 가정하지 않습니다.")
            previous = set(selection)
            if previous.intersection(series.values()):
                raise ValueError("비교 지표와 개별 주식의 식별자가 겹칩니다.")
            stocks, filings = [], {}
            for sid, (member, filing) in selection.items():
                row, filings[sid] = _stock(sid, member, filing, levels, days, i, spec, source)
                stocks.append(row)
            returns = {k: levels.change(sid, begin, end) for k, sid in series.items()}
        except ValueError as exc:
            raise ValueError(f"{begin.isoformat()} 시작 구간 · {exc}") from exc
        provenance = {"universe": source, "filings": filings, "start_at": begin.isoformat(),
                      "start_valuation": levels.marks[begin].isoformat(),
                      "at": end.isoformat(), "valuation": levels.marks[end].isoformat(),
                      "levels": {s: [levels.get(s, d)["source_ref"] for d in (begin, end)]
                                 for s in sorted(previous.union(series.values()))}}
        trace.append(provenance)
        periods.append({"start_at": begin.isoformat(), "at": end.isoformat(), "available_at": end.isoformat(),
                        "source_ref": f"{idea['input_ref']}-period-{len(trace)}", "stocks": stocks, **returns})
    desk = SimpleNamespace(catalog={}, markets=SimpleNamespace(home=history.DEFAULT_HOME))
    development_workspace._check_origin(desk, data["identity"], idea, periods)
    return {"action": "study", "identity": data["identity"], "idea": idea, "methods": methods,
            "periods": periods, "provenance": {"version": VERSION, "data": digest(data), "spec": spec,
                                               "late_prices": levels.late, "periods": trace}}
