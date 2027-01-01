"""Integrated FINOS research desk. Calculations stay in their original source registries."""

import json
import secrets
import sqlite3
import time
import webbrowser
from contextlib import ExitStack, closing
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from . import (
    decisions,
    fund_finos,
    fund_render,
    history_finos,
    history_render,
    incubation,
    incubation_review,
    index_research,
    index_study,
    issuer_research,
    journal,
    peer_study,
    postlaunch,
    product_ideas,
    rebalance_finos,
    research_compare,
)
from .fund_monitor import PILOT_HOME, _digest
from .history import DEFAULT_HOME as HISTORY_HOME
from .history_finos import _field
from .history_views import HistoryViews
from .openbb import make_server, manager_keys
from .rebalance_demo import example_choice, outcome_comment
from .rebalance_finos import STAGES, with_participation

APP = "Tuna Farm Research"
REVIEW = "Tuna Farm Review"
RESEARCH_PORT = 7798
HOME = Path("runs/research")
PHASES = {"monitor": "공시 자료", "proposal": "운용역 제안", **{k: v for k, v in STAGES.items() if k != "monitor"}}
_HTML, _JSON = "/finos/desk/", "/tuna-farm/desk/"
_TABS = {
    "overview": ("전략 연구", "ETF 전략 비교", "ETF의 편입 기준과 전략을 비교하고 신상품 가설을 검토합니다."),
    "funds": ("상품 분석", "ACE 상품 분석", "상품별 운용 방식, 보유 내역과 지수, NAV와 성과"),
    "security": ("종목 상세", "종목 상세", "선택한 ETF 또는 직접 지정한 종목의 시세와 기업행동"),
    "market": ("ETF 거래량", "ETF 거래량", "한국·미국 ETF의 거래량을 직전 20거래일과 비교합니다."),
    "quality": ("데이터 품질", "데이터 품질", "시세 검증 결과와 확인이 필요한 상장 구간"),
    "evidence": ("전략 검증", "전략 검증", "공시와 리밸런싱 사례에서 비중 가설과 비용의 영향을 검토합니다."),
    "decision": ("판단 기록", "판단 기록", "운용 전략에 대한 가설, 반론과 재검토 조건"),
    "followup": ("검토와 결과", "검토와 결과", "독립 검토 의견과 사후 결과를 원래 판단에 연결"),
    "history": ("판단 이력", "판단 이력", "작성자·검색어·기록 시각으로 판단과 후속 의견 찾기"),
}
_REVIEW_TABS = {"evidence", "decision", "followup", "history"}
_MARKETS = {"market", "security", "quality"}
_ACTIONS = {"decision": "판단 추가", "review": "독립 검토", "outcome": "결과 추가"}


def _form(action, runs):
    name = _ACTIONS[action]
    fields = [_field("run_id", "ETF와 검토 단계", None, runs)]
    if action == "decision":
        fields += [_field(k, label) for k, label in decisions.REASONING.items()]
    else:
        fields.append(_field("target_id", "원래 판단 ID", description="판단 기록에서 d-로 시작하는 ID를 복사하세요."))
        if action == "review":
            fields.append(_field("verdict", "검토 결과", None, [
                ("checked", "확인"), ("revise", "수정 요청"), ("unresolved", "미해결")]))
        fields.append(_field("comment", decisions.COMMENTS[action]))
    if action != "review":
        fields.append(_field("source_refs", "근거 ID · 선택", description="비우면 이 단계의 전체 입력 자료를 인용합니다."))
    if action == "decision":
        fields.append(_field("resource_ids", "자료 ID · 선택"))
    fields.append({"type": "button", "paramName": "save_record", "label": "기록 저장",
                   "description": "원본을 유지하고 새 기록을 추가합니다.", "value": True})
    description = "화면과 같은 ETF와 검토 단계를 선택하세요."
    if action != "review":
        description += " 여러 ID는 쉼표로 구분하세요."
    return {"paramName": action + "_form", "type": "form", "label": name, "description": description,
            "endpoint": _JSON[1:] + "{fund_id}/{stage}/" + action, "inputParams": fields}


def _workspace_app(name, description, tabs, widgets, default_fund, prompts):
    # FINOS parameter groups are local to a saved dashboard. Never link through
    # shared server state, which could carry another analyst's selection.
    pages = {k: tab for k, tab in tabs.items() if (k in _REVIEW_TABS) == (name == REVIEW)}
    ids = [item["i"] for tab in pages.values() for item in tab["layout"]]
    groups = []
    for label, field, default in (("ETF", "fund_id", default_fund), ("검토 단계", "stage", "monitor")):
        members = [wid for wid in ids if any(p["paramName"] == field for p in widgets[wid]["params"])]
        if members:
            groups.append({"name": label, "type": "param", "paramName": field, "defaultValue": default,
                           "widgetIds": members})
    return {"name": name, "description": description, "img": "", "allowCustomization": True,
            "tabs": pages, "groups": groups, "prompts": prompts}


def definitions(catalog, *, public=True):
    with_study = public and set(catalog) <= peer_study.IDEAS.keys()
    funds = [(k, info["name"] + " · " + k) for k, info in catalog.items()]
    runs = [(rid, f"{label} · {PHASES[stage]}") for k, label in funds for stage, rid in catalog[k]["runs"].items()]
    phases = [(stage, label) for stage, label in PHASES.items() if any(stage in c["runs"] for c in catalog.values())]
    widgets, tabs = {}, {}
    market_fields = history_finos.view_params()
    market_fields["security"][0] = _field("listing", "상장 ID 또는 종목코드.시장",
                                          description="005930.XKRX처럼 입력하세요. 비우면 선택한 ETF를 조회합니다.")
    for slug, (name, title, desc) in _TABS.items():
        key = "tuna_farm_desk_" + slug
        params = []
        if slug not in ("market", "quality"):
            params.append(_field("fund_id", "ACE ETF", funds[0][0], funds))
        if slug in _MARKETS:
            params += [*market_fields[slug], _field("audit_id", "검증 ID · 선택",
                                                    description="비우면 ACE 연구에 사용한 검증 결과를 표시합니다.")]
        if slug == "overview":
            choices = [("auto", "ACE ETF 간 비교"), *funds]
            if with_study:
                choices[:0] = [("postlaunch", "출시 후 연구"),
                               ("paper", "모의 운용·출시 검토"), ("index", "지수 설계·백테스트"),
                               ("issuers", "편입 종목 연구"), ("market", "국내·해외 비교")]
            params.append(_field("peer_id", "연구 주제 또는 비교 ETF", choices[0][0], choices))
            if with_study:
                params.extend([
                    _field("study_days", "비교 기간", "60", [(str(n), f"{n}거래일") for n in peer_study.WINDOWS]),
                    _field("budget", "혼합 실험 허용 차이", "1", [(str(n), f"허용 차이 {n}%p") for n in peer_study.BUDGETS]),
                    _field("issuer", "종목명 또는 코드"),
                    _field("index_pick", "종목 선정", "default", [("default", "종목 선정 · 기본")] +
                           [(s + str(n), f"{name} {n}개") for s, name in index_study.SIGNALS.items() for n in (4, 6)]),
                    _field("index_weight", "비중 결정", "default", [("default", "비중 · 기본"),
                                                                *index_study.WEIGHTS.items()]),
                    _field("index_every", "비중 조정 주기", "20", [(str(n), f"{n}거래일마다") for n in index_study.INTERVALS])])
        if slug == "funds":
            params += [_field("view", "보기", "summary", [
                ("summary", "상품 개요"), ("positions", "보유 내역 · 지수"), ("nav", "NAV · 성과")]),
                _field("window", "NAV 표시 기간", "60", [
                    ("20", "최근 20건"), ("60", "최근 60건"), ("252", "최근 252건"), ("all", "전체")]),
                _field("page", "NAV 페이지", "1")]
            if public:
                params.append(_field("run_id", "공시 실행 ID · 선택",
                                     description="비우면 현재 연구에 연결된 공시 자료를 표시합니다."))
        if slug in ("evidence", "decision", "followup"):
            params.append(_field("stage", "검토 단계", "monitor", phases))
        if slug == "evidence":
            params.append(_field("participation", "참여율 가정", "base", [
                ("base", "등록한 참여율"), ("5", "참여율 5%"), ("10", "참여율 10%"), ("20", "참여율 20%")]))
        if slug == "history":
            params += [_field("owner", "작성자 ID"), _field("query", "내용 · 근거 · ID 검색"),
                       _field("status", "후속 상태", "all", [("all", "모든 판단"), ("open", "검토 대기"),
                            ("revisit", "수정 요청 · 미해결"), ("pending", "결과 미기록"), ("reported", "결과 기록")]),
                       _field("recorded_before", "기록 마감 시각", description="2026-12-26T09:00:00+09:00처럼 시간대를 포함하세요.")]
        defaults = {p["paramName"]: p["value"] for p in params}
        if slug == "decision":
            params.append(_form("decision", runs))
        if slug == "followup":
            params += [_form("review", runs), _form("outcome", runs)]
        widgets[key] = {"name": title, "description": desc, "category": REVIEW if slug in _REVIEW_TABS else APP,
                        "subCategory": name,
                        "type": "html", "endpoint": _HTML[1:] + slug, "params": params,
                        "gridData": {"w": 40, "h": 30}, "source": ["Tuna Farm"], "exportable": False,
                        "disableRetrievalForCopilot": True}
        tabs[slug] = {"id": slug, "name": name, "layout": [
            {"i": key, "x": 0, "y": 0, "w": 40, "h": 30, "state": {"params": defaults}}]}
    comparison = widgets["tuna_farm_desk_overview"]
    width = 22 if with_study else 25
    comparison["gridData"]["w"] = tabs["overview"]["layout"][0]["w"] = width
    prompts = []
    if public:
        # The FINOS widget validator rejects 0 and 1 ms. Use a short, accepted cache interval.
        comparison.update(raw=True, staleTime=1000, disableRetrievalForCopilot=False)
        prompts = ["선택한 두 ETF의 상위 3개 항목 비중을 기준일과 함께 비교하고, 해석의 한계를 설명해 줘.",
                   "계정 상태", "계정 연결",
                   "이 상품들을 참고해 새 ETF의 종목 선정 가설과 반론, 검증에 필요한 자료를 제안해 줘."]
        if with_study:
            prompts[0] = ("선택한 화면의 투자 가설을 검토해 줘. 출시 후 연구라면 당시 가설과 예상 수요를 실제와 대조하고 "
                          "경쟁 상품과 지수 변화를 반영한 개선안과 반론을 제안해 줘.")
    ideas = "tuna_farm_desk_ideas"
    idea_params = [_field("query", "아이디어 검색"), product_ideas.form(with_study=with_study)]
    if with_study:
        idea_params.insert(0, _field("fund_id", "예시 기준 ETF", funds[0][0], funds))
        idea_params.insert(-1, {"paramName": "paper_form", "type": "form", "label": "모의 운용",
            "description": "설계 등록에는 P9 ID, 나머지 작업에는 P10 ID를 쓰세요. 금액은 수요 가정에만 사용합니다.",
            "endpoint": "tuna-farm/desk/paper", "inputParams": [
                _field("paper_ref", "P9 또는 P10 ID · 필수"),
                _field("operation", "작업", "update", [("update", "신규 관측 반영"), ("start", "설계 등록"),
                                                        ("scenario", "수요 가정 저장")]),
                _field("monthly", "월 순유입액(억 원)", "5", description="순유출은 음수로 입력하세요."),
                _field("target", "목표 순자산(억 원)", "200"),
                {"type": "button", "paramName": "save_record", "label": "선택한 작업 실행", "value": True,
                 "description": "기존 기록을 유지하고 선택한 작업만 반영합니다."}]})
    widgets[ideas] = {"name": "신상품 아이디어", "description": "투자 가설과 수요를 구분하고 수정 이력을 남깁니다.",
                      "category": APP, "subCategory": "전략 연구", "type": "html", "endpoint": "finos/desk/ideas",
                      "params": idea_params,
                      "gridData": {"w": 40-width, "h": 30}, "source": ["Tuna Farm"], "exportable": False,
                      "disableRetrievalForCopilot": True}
    tabs["overview"]["layout"].append({"i": ideas, "x": width, "y": 0, "w": 40-width, "h": 30,
                                       "state": {"params": {p["paramName"]: p["value"] for p in idea_params
                                                            if p["type"] != "form"}}})
    research = _workspace_app(APP, "ETF 전략과 상품을 비교하고 신상품 가설을 세웁니다.",
                              tabs, widgets, funds[0][0], prompts)
    review = _workspace_app(REVIEW, "공시와 리밸런싱 사례를 검증하고 판단과 후속 결과를 기록합니다.",
                            tabs, widgets, funds[0][0], [])
    # Keep adjacent tasks together in the backend widget library as well.
    ordered = {item["i"]: widgets[item["i"]] for tab in tabs.values() for item in tab["layout"]}
    return ordered, [research, review]


def _summary(ctx):
    """Preserve the numeric context for a decision when a different cohort is later opened."""
    run = ctx["run"]
    header = run["context"]
    row = {"case_id": run["case_id"], "run_id": run["run_id"], "input_sha256": run["input_sha256"],
           "as_of": header["as_of"], "stage": header["phase"], "benchmark_id": header["benchmark_id"],
           "strategy": header["strategy"], "data_kind": header["data_kind"], "fund_id": header["fund_id"],
           "currency": header["currency"], "version": run["version"]}
    if ctx["view"] is None:
        f = ctx["fund"]
        row.update(scope=f["scope"], date=f["snapshot_date"], nav=f["latest"]["nav"],
                   premium_bp=f["latest"]["premium_bps"], unresolved=f["status"] == "unresolved")
        track = f["review"]["tracking"]
    else:
        if row["stage"] == "monitor":
            row["stage"] = "proposal"
        portfolio = run.get("portfolio", {}).get("summary", {})
        row.update(index_turnover=run.get("index", {}).get("one_way_turnover"),
                   active_share=portfolio.get("active_share"), target_turnover=portfolio.get("target_turnover"))
        ex = run.get("execution")
        if ex and ex.get("fills_complete"):
            row.update(fill_pct=ex["totals"]["coverage_pct"], cost_bp=ex["totals"]["realized_cost_nav_bps"])
        track = run.get("tracking")
    if track:
        row.update(difference_bp=track["difference_bps"], risk_bp=track["annual_error_bps"],
                   start_at=track["start_at"], end_at=track["end_at"], basis=track["basis"])
    return row


def _remember(db, row):
    payload = json.dumps(row, ensure_ascii=False, sort_keys=True, allow_nan=False)
    digest = _digest(row)
    existing = db.execute("SELECT payload,digest FROM decision_context WHERE run_id=?", (row["run_id"],)).fetchone()
    if existing:
        if existing != (payload, digest):
            raise ValueError("The saved decision context differs from the selected run")
        return
    db.execute("INSERT INTO decision_context VALUES(?,?,?,?)", (row["run_id"], row["fund_id"], payload, digest))


def _history(path, ticker, run_id=None, *, status="all", **filters):
    rows = decisions.history(path, ticker, run_id=run_id, **filters)
    predicates = {
        "all": lambda d: True,
        "open": lambda d: not d["reviews"],
        "revisit": lambda d: bool(d["reviews"]) and d["reviews"][-1]["verdict"] != "checked",
        "pending": lambda d: not d["outcomes"],
        "reported": lambda d: bool(d["outcomes"]),
    }
    if status not in predicates:
        raise ValueError("Unknown review filter")
    rows = [r for r in rows if predicates[status](r)]
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        contexts = {k: (json.loads(p), digest) for k, p, digest in db.execute(
            "SELECT run_id,payload,digest FROM decision_context WHERE fund_id=?", (ticker,))}
    for row in rows:
        for item in [row, *row["reviews"], *row["outcomes"]]:
            snap, digest = contexts[item["run_id"]]
            if _digest(snap) != digest or any(snap[k] != item[k] for k in
                                              ("input_sha256", "fund_id", "case_id", "run_id", "as_of")):
                raise ValueError("Decision evidence does not match the record")
            item["snapshot"] = snap
    return rows


def _example(path, start, end):
    """Add an illustrative proposal and the measured simulation outcome, never a review."""
    initial, final = start["view"], end["view"]
    ticker = initial["fund_id"]
    if initial["case_id"] != f"SIM-{ticker}-v1" or initial["data_kind"] != "synthetic":
        return
    memo = next((n for n in initial["notes"] if n["id"] == initial["case_id"] + "-memo"), None)
    if not memo or "tracking" not in final["result"]:
        return
    choice = example_choice(ticker)
    data = {k: memo[k] for k in ("finding", "hypothesis", "counterargument", "next_check", "source_refs", "run_id")}
    data.update(action="decision", choice=choice)
    result = decisions.submit(path, memo["owner"], data, fund_id=ticker, run_id=initial["run_id"])
    track = final["result"]["tracking"]
    ex = final["result"]["execution"]
    if not ex.get("fills_complete"):
        return
    left = sum(r["unfilled_quantity"] for r in ex["orders"])
    note = outcome_comment(ticker, left)
    followup = {"action": "outcome", "target_id": result["id"], "comment": note, "run_id": final["run_id"],
                "source_refs": [final["result"]["context"]["input_ref"], track["source_ref"]]}
    decisions.submit(path, memo["owner"], followup, fund_id=ticker, run_id=final["run_id"])


class ResearchDesk:
    demo = False
    read_routes = frozenset({"/", "/widgets.json", "/apps.json", "/agents.json", _HTML + "ideas",
                             *(prefix + slug for prefix in (_HTML, _JSON) for slug in _TABS)})

    def __init__(self, sources, home, *, examples=False, history=HISTORY_HOME, personal=True):
        self.personal = personal
        self.sources = sources
        self.markets = HistoryViews(history)
        # Keep original public read contracts separate from the pinned desk and its journal.
        # No secondary app manifests, sockets or caches are needed.
        self.reader_routes = (fund_finos.VIEW_ROUTES | history_finos.VIEW_ROUTES | rebalance_finos.VIEW_ROUTES
                              if sources.scope == "public" else frozenset())
        self.read_routes = self.read_routes | self.reader_routes
        self.path = Path(home) / "decisions.sqlite"
        if examples and sources.scope != "public":
            raise ValueError("Examples are restricted to the public pilot")
        sources.register(self.path)
        self.catalog = {}
        self.idea_path = Path(home) / "ideas.sqlite"
        self.study_home = Path(home)
        self.displayed = None
        self.write_routes = {_JSON + "ideas": (None, None, "ideas")}
        for ticker in sources.tickers:
            stages = {stage: sources.context(ticker, stage) for stage in sources.available(ticker)}
            self.catalog[ticker] = {"name": stages["monitor"]["fund"]["fund_name"],
                                    "strategy": stages["monitor"]["fund"]["strategy"],
                                    "runs": {k: d["run"]["run_id"] for k, d in stages.items()}}
            with journal.transaction(self.path) as db:
                db.execute("""CREATE TABLE IF NOT EXISTS decision_context (
                              run_id TEXT PRIMARY KEY, fund_id TEXT NOT NULL, payload TEXT NOT NULL,
                              digest TEXT NOT NULL)""")
                for stage, ctx in stages.items():
                    _remember(db, _summary(ctx))
                    for action in _ACTIONS:
                        self.write_routes[f"{_JSON}{ticker}/{stage}/{action}"] = (ticker, stage, action)
            if examples and {"forecast", "post"}.issubset(stages):
                _example(self.path, stages["forecast"], stages["post"])
        widgets, apps = definitions(self.catalog, public=sources.scope == "public")
        self.with_study = sources.scope == "public" and set(self.catalog) <= peer_study.IDEAS.keys()
        if self.with_study:
            self.write_routes[_JSON + "paper"] = (None, None, "paper")
        self.discovery = {"/": {"name": APP, "demo": False, "finos": True, "scope": sources.scope},
                          "/widgets.json": widgets, "/apps.json": apps, "/agents.json": {}}

    def _select(self, ticker, stage):
        if ticker not in self.catalog or stage not in self.catalog[ticker]["runs"]:
            raise ValueError("선택한 펀드에 이 단계가 없습니다.")
        ctx = self.sources.context(ticker, stage)
        if ctx["run"]["run_id"] != self.catalog[ticker]["runs"][stage]:
            raise ValueError("실행이 바뀌었습니다. 다시 연결하세요.")
        return ctx

    def submit(self, owner, route, data):
        ticker, stage, action = self.write_routes[route]
        if action == "paper":
            return incubation.submit(self, owner, data)
        if action == "ideas":
            if self.with_study and isinstance(data, dict) and "study_ref" in data:
                fields = data.copy()
                ref = fields.pop("study_ref")
                if not isinstance(ref, str) or len(ref) > 64:
                    raise ValueError("ETF 전략 비교에서 분석 근거 ID를 다시 복사하세요.")
                ref = ref.strip()
                if ref:
                    parts = ref.split("-")
                    if (len(parts) != 5 or parts[0] not in ("P7", "P8", "P9", "P11")
                            or parts[1] not in self.catalog
                            or (parts[0] == "P9" and parts[2] not in index_study.RULES)
                            or (parts[0] != "P9" and not parts[2].isdecimal())
                            or (parts[0] in ("P7", "P8") and not parts[3].isdecimal())):
                        raise ValueError("ETF 전략 비교에서 P7, P8, P9, P11로 시작하는 분석 근거 ID를 복사하세요.")
                    if parts[0] == "P9":
                        rule = parts[2]
                        study = self.index({"fund_id": parts[1], "index_pick": rule[:2],
                                            "index_weight": rule[2], "index_every": rule[3:]})
                        if ref != index_research.ref(study, rule):
                            raise ValueError("지수 설계 자료가 변경됐습니다. 최신 분석 근거 ID를 확인하세요.")
                        path = self.idea_path.with_name("index_trials.sqlite")
                        return product_ideas.submit(self.idea_path, owner, fields, evidence=lambda draft:
                                                    index_research.freeze(path, owner, study, draft))
                    params = {"fund_id": parts[1], "study_days": parts[2]}
                    if parts[0] == "P11":
                        study = self.postlaunch(params)
                        evidence = postlaunch.evidence
                    elif parts[0] == "P8":
                        study = self.issuers(params, number=int(parts[3]))
                        evidence = issuer_research.evidence
                    else:
                        study = self.study({**params, "budget": parts[3]})
                        evidence = peer_study.evidence
                    if ref != study["ref"]:
                        raise ValueError("비교 근거가 달라졌습니다. 현재 화면의 결과와 ID를 확인하세요.")
                    return product_ideas.submit(self.idea_path, owner, fields, evidence=evidence(study))
                data = fields
            return product_ideas.submit(self.idea_path, owner, data)
        if not isinstance(data, dict) or "action" in data or data.get("save_record") is not True:
            raise ValueError("기록 양식을 확인하세요.")
        ctx = self._select(ticker, stage)
        row = {**data, "action": action}
        for k in ("resource_ids", "source_refs"):
            if isinstance(row.get(k), str):
                row[k] = [s.strip() for s in row[k].split(",")] if row[k].strip() else []
        if action != "review" and row.get("source_refs") in (None, []):
            row["source_refs"] = [ctx["run"]["context"]["input_ref"]]
        result = decisions.submit(self.path, owner, row, fund_id=ticker, run_id=ctx["run"]["run_id"])
        result["message"] += " " + result["id"]
        return result

    _comparison_fields = frozenset({"theme", "fund_id", "peer_id", "raw", "study_days", "budget", "issuer",
                                    "index_pick", "index_weight", "index_every"})

    def postlaunch(self, params):
        if not self.with_study or params.keys() - self._comparison_fields:
            raise ValueError("Unsupported launch study")
        ticker = params.get("fund_id") or next(iter(self.catalog))
        fund = self._select(ticker, "monitor")["fund"]
        return postlaunch.study(self.markets.home, self.study_home, fund, int(params.get("study_days", "60")),
                                self.sources.funds / "captures" / "ace-ai", personal=self.personal)

    def paper(self, params):
        if not self.with_study or params.keys() - self._comparison_fields:
            raise ValueError("Unsupported paper study")
        return incubation_review.view(self, params)

    def index(self, params):
        if not self.with_study or params.keys() - self._comparison_fields:
            raise ValueError("Unsupported index study")
        fund = self._select(params.get("fund_id") or next(iter(self.catalog)), "monitor")["fund"]
        return index_research.study(self.markets.home, self.idea_path.parent, fund, params)

    def issuers(self, params, *, number=None):
        if not self.with_study or params.keys() - self._comparison_fields:
            raise ValueError("Unsupported basket study")
        ticker = params.get("fund_id") or next(iter(self.catalog))
        fund = self._select(ticker, "monitor")["fund"]
        query = params.get("issuer", "")
        if number is not None:
            if not 1 <= number <= len(fund["basket"]):
                raise ValueError("편입 종목 연구에서 종목을 다시 선택하고 분석 근거 ID를 복사하세요.")
            query = fund["basket"][number-1]["security_id"]
        return issuer_research.study(self.markets.home, self.study_home, fund, int(params.get("study_days", "60")), query)

    def study(self, params):
        if not self.with_study or params.keys() - self._comparison_fields:
            raise ValueError("Unsupported peer study")
        ticker = params.get("fund_id") or next(iter(self.catalog))
        fund = self._select(ticker, "monitor")["fund"]
        return peer_study.study(self.markets.home, fund, int(params.get("study_days", "60")), int(params.get("budget", "1")))

    def _comparison(self, params):
        # Both the visible widget and FINOS raw rows use this projection. Never load the manager journal here.
        if params.keys() - self._comparison_fields:
            raise ValueError("Unexpected comparison parameter")
        ticker = params.get("fund_id") or next(iter(self.catalog))
        peer = params.get("peer_id") or "auto"
        fund = self._select(ticker, "monitor")["fund"]
        if peer == "auto":
            others = [k for k in self.catalog if k != ticker]
            peer = next((k for k in others if self.catalog[k]["strategy"] == fund["strategy"]),
                        others[0] if others else None)
        rows = [research_compare.project(fund)]
        if peer and peer != ticker:
            rows.append(research_compare.project(self._select(peer, "monitor")["fund"]))
        return rows

    def _data(self, slug, params):
        ticker = params.get("fund_id") or next(iter(self.catalog))
        if ticker not in self.catalog:
            raise ValueError("Unknown fund")
        fields = {"theme", "fund_id"}
        if slug in _MARKETS:
            if slug != "security" and "fund_id" in params:
                raise ValueError("Use market filters for this view")
            check = self._select(ticker, "monitor")["fund"]["market_check"]
            query = dict(params)
            query.pop("fund_id", None)
            if not query.get("audit_id", "").strip():
                query["audit_id"] = check["audit_id"]
            linked = slug == "security" and not query.get("listing", "").strip()
            if linked:
                # A listing ID belongs to one release. Resolve by venue on other audits.
                query["listing"] = (str(check["listing_id"]) if query["audit_id"] == check["audit_id"]
                                    else ticker + ".XKRX")
            result = self.markets.get(slug, query)
            if result["audit_id"] == check["audit_id"] and result["snapshot_id"] != check["market_snapshot_id"]:
                raise ValueError("Market release differs from the fund check")
            return result
        if slug == "funds":
            if params.keys() - fields - {"run_id", "window", "view", "page"}:
                raise ValueError("Unexpected monitor parameter")
            if params.get("view") == "nav":
                fund_render.nav_window(params)
            return self.sources.fund_view(ticker, params.get("view") or "summary", params.get("run_id"))
        if slug == "evidence":
            fields.add("participation")
        if slug == "history":
            fields.update(("owner", "query", "recorded_before", "status"))
        elif slug != "overview":
            fields.add("stage")
        if params.keys() - fields:
            raise ValueError("Unexpected workspace parameter")
        base = {"fund_id": ticker, "fund_name": self.catalog[ticker]["name"], "scope": self.sources.scope}
        if slug == "history":
            options = {k: v for k, v in params.items() if k not in ("theme", "fund_id") and v}
            return {**base, "decisions": _history(self.path, ticker, **options), "filters": options}
        stage = params.get("stage") or "monitor"
        ctx = self._select(ticker, stage)
        run = ctx["run"]
        base.update(stage=stage, summary=_summary(ctx), refs=ctx["refs"])
        if stage == "monitor":
            f = ctx["fund"]
            base.update(stale=f["stale"] or f["history_stale"], pinned=f["pinned"])
        if slug == "overview":
            team = []
            for key in self.catalog:
                f = (ctx if key == ticker else self._select(key, "monitor"))["fund"]
                rows = decisions.history(self.path, key)
                team.append({"fund_id": key, "name": f["fund_name"], "strategy": f["strategy"],
                             "nav": f["latest"]["nav"], "date": f["snapshot_date"], "status": f["status"],
                             "gap_count": len(f["market_check"]["missing_nav"]), "decisions": len(rows),
                             "unreviewed": sum(not r["reviews"] for r in rows)})
            return {**base, "team": team, "fund": ctx["fund"], "nav": ctx["nav"]}
        if slug == "evidence":
            if stage == "monitor":
                return {**base, "fund": ctx["fund"], "nav": ctx["nav"], "event": ctx["event"]}
            return {**base, "view": with_participation(ctx["view"], params.get("participation"))}
        records = _history(self.path, ticker, run["run_id"])
        base.update(decisions=records, notes=ctx["view"]["notes"] if ctx["view"] else [],
                    question=ctx["view"]["question"] if ctx["view"] else None)
        if slug == "decision":
            base["resources"] = [{k: r[k] for k in ("id", "title", "category", "version")}
                                 for r in journal.records(self.path, kind="resource")]
        return base

    def get(self, route, params):
        if route in self.discovery:
            return self.discovery[route]
        if route not in self.read_routes:
            raise LookupError
        if route in self.reader_routes:
            if route in history_finos.VIEW_ROUTES:
                return history_finos.read_view(route, params, self.markets)
            if route in fund_finos.VIEW_ROUTES:
                return fund_finos.read_view(route, params, self.sources.funds, self.sources.default_fund, public_only=True)
            return rebalance_finos.read_view(route, params, self.sources.registry)
        slug = route.rsplit("/", 1)[1]
        html = route.startswith(_HTML)
        if "raw" in params and (route != _HTML + "overview" or self.sources.scope != "public"
                                or params["raw"] not in ("true", "false")):
            raise ValueError("Raw rows unavailable")
        # Only successful visible renders can confirm a grouped ETF selection.
        guard = self.displayed if route == _HTML + "overview" and params.get("raw") != "true" else None
        if guard is not None:
            start = time.time_ns() // 1_000_000
        try:
            result = self._get(slug, params, html)
        except (ValueError, OSError, KeyError, TypeError, ArithmeticError, sqlite3.Error) as exc:
            if not html or params.get("raw") == "true":
                raise ValueError("Check fund, stage, cutoff and registered sources") from exc
            if guard is not None:
                guard.record(None, start, time.time_ns() // 1_000_000)
            if slug in _MARKETS:
                return history_render.error_page(ValueError("시세 검증 ID, 종목과 거래일을 확인하세요."), params.get("theme"))
            messages = {
                "ideas": "예시 ETF와 검색어를 확인하세요. 검색어는 256자까지 입력할 수 있습니다.",
                "overview": "선택한 ETF와 비교 대상, 분석 기간을 확인한 뒤 다시 조회하세요.",
                "funds": "ETF와 공시 실행 ID를 확인하세요. NAV 페이지는 1부터 입력합니다.",
                "evidence": "선택한 ETF의 검토 단계와 참여율 가정을 확인하세요.",
                "history": "검색 조건을 확인하세요. 기록 마감에는 시간대까지 입력하세요. 예) 2026-12-26T09:00:00+09:00",
            }
            message = messages.get(slug, "선택한 ETF와 검토 단계, 등록 자료를 확인하세요.")
            return history_render._page(f'<div class="notice alert" role="alert">조회 보류 · {message}</div>',
                                        params.get("theme"))
        if guard is not None:
            guard.record(params, start, time.time_ns() // 1_000_000)
        return result

    def _get(self, slug, params, html):
        agent = self.displayed is not None and self.sources.scope == "public"
        if slug == "overview" and params.get("peer_id") == "postlaunch":
            from .postlaunch_render import render

            data = self.postlaunch(params)
            if params.get("raw") == "true":
                return {"results": postlaunch.public_rows(data)}
            return render(data, params.get("theme"), agent=agent) if html else data
        if slug == "overview" and params.get("peer_id") == "paper":
            from .incubation_render import render

            data = self.paper(params)
            if params.get("raw") == "true":
                return {"results": incubation_review.public_rows(data)}
            return render(data, params.get("theme"), agent=agent) if html else data
        if slug == "overview" and params.get("peer_id") == "index":
            from .index_render import render

            study = self.index(params)
            if params.get("raw") == "true":
                return {"results": index_research.public_rows(study)}
            data = index_research.project(study)
            return render(data, params.get("theme"), agent=agent) if html else data
        if slug == "overview" and params.get("peer_id") == "issuers":
            from .issuer_render import render

            data = self.issuers(params)
            if params.get("raw") == "true":
                return {"results": issuer_research.public_rows(data)}
            return render(data, params.get("theme"), agent=agent) if html else data
        if slug == "overview" and html:
            if params.get("peer_id") == "market":
                from .peer_render import render_study

                study = self.study(params)
                if params.get("raw") == "true":
                    return {"results": peer_study.public_rows(study)}
                return render_study(study, params.get("theme"), agent=agent)
            rows = self._comparison(params)
            if params.get("raw") == "true":
                return {"results": rows}
            return research_compare.render(rows, params.get("theme"), agent=agent)
        if slug == "ideas":
            fields = params.copy()
            example = None
            if self.with_study:
                ticker = fields.pop("fund_id", None) or next(iter(self.catalog))
                example = peer_study.proposal(ticker, self.catalog[ticker]["name"])
            return product_ideas.render(product_ideas.read(self.idea_path, fields), params.get("theme"),
                                        example=example)
        if slug == "overview" and params.get("peer_id") == "market":
            study = self.study(params)
            for product in study["products"]:
                del product["prices"], product["dates"]
            return study
        data = self._data(slug, params)
        if not html:
            return data
        if slug in _MARKETS:
            return history_render.render(data, params.get("theme"))
        if slug == "funds":
            return fund_render.render(params.get("view") or "summary", data, params)
        from .research_render import render
        return render(slug, data, params.get("theme"))


def _pilot_key(home, name="finos-manager.key"):
    path = home / name
    try:
        with path.open("x", encoding="ascii") as stream:
            stream.write(secrets.token_urlsafe(36))
    except FileExistsError:
        pass
    key = path.read_text(encoding="ascii").strip()
    if len(key) < 32 or not key.isprintable() or any(ch.isspace() for ch in key):
        raise ValueError("Restore the dedicated local FINOS key")
    return key


def _running(port, origin, *, workflow):
    check = "inbox" if workflow else "overview"
    expected_workspace = "workflow" if workflow else None
    try:
        with closing(HTTPConnection("127.0.0.1", port, timeout=2)) as conn:
            conn.request("OPTIONS", _HTML + check, headers={"Origin": origin})
            response = conn.getresponse()
            return (response.status == 204 and response.getheader("Access-Control-Allow-Origin") == origin
                    and response.getheader("Access-Control-Allow-Methods") == "GET, OPTIONS"
                    and response.getheader("X-Tuna-Workspace") == expected_workspace)
    except (OSError, HTTPException, ValueError):
        return False


def _dashboard(home, origin, tab="overview", *, workflow=False):
    bookmark = home / "finos-app.id"
    review = home / "finos-review.id"
    review_tabs = _REVIEW_TABS
    if workflow:
        from .workflow_workspace import MANAGEMENT_TABS
        review_tabs = MANAGEMENT_TABS
        tab = {"market": "compare_m", "quality": "compare_m", "security": "issuer", "decision": "report",
               "followup": "report", "history": "knowledge_m", "overview": "inbox"}.get(tab, tab)
    if tab in review_tabs and review.is_file():
        bookmark = review
    if bookmark.is_file():
        return origin + "/app/" + str(UUID(bookmark.read_text(encoding="ascii").strip())) + "?tab=" + tab
    return origin + "/app"


def configure(commands):
    from .workflow_workspace import TABS

    parser = commands.add_parser("research", help="integrated FINOS ETF research and decision history")
    parser.add_argument("--funds", type=Path, default=PILOT_HOME / "funds")
    parser.add_argument("--rebalance", type=Path, default=PILOT_HOME / "rebalance")
    parser.add_argument("--history", type=Path, default=HISTORY_HOME, help="verified market history registry")
    parser.add_argument("--out", type=Path, help="separate folder for the manager journal")
    parser.add_argument("--local", action="store_true", help="public ACE and synthetic pilot only")
    parser.add_argument("--paper", choices=("enroll", "refresh"), help="register public P9 pilots or ingest new observations")
    parser.add_argument("--agent", action="store_true", help="enable personal FINOS agents for public ACE data")
    parser.add_argument("--workflow", action="store_true", help="private development and launched ETF dashboards")
    parser.add_argument("--team-keys", action="store_true", help="use configured manager IDs even in the pilot")
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--tab", choices=tuple(dict.fromkeys((*_TABS, *TABS))), default="overview",
                        help="open a saved Research or Review tab")
    parser.add_argument("--port", type=int, default=RESEARCH_PORT)
    parser.add_argument("--origin", default="http://localhost:3000")


def command(args):
    from .research_sources import ResearchSources

    workflow = getattr(args, "workflow", False)
    if workflow and (args.agent or args.paper):
        raise ValueError("팀 연구 화면에서는 개인 Agent와 공개 모의 운용을 실행할 수 없습니다.")
    if not 0 <= args.port <= 65535:
        raise ValueError("Invalid port")
    if args.local and urlsplit(args.origin).hostname not in {"localhost", "127.0.0.1"}:
        raise ValueError("Local pilot requires a loopback origin")
    if args.agent and (not args.local or args.team_keys):
        raise ValueError("Personal agents require a single-user public pilot")
    if not args.local and (not args.out or args.out.resolve().is_relative_to(HOME.resolve())):
        raise ValueError("Provide a private --out folder outside the public workspace")
    home = args.out or HOME
    keys = manager_keys() if not args.local or args.team_keys else None
    unregistered = workflow and args.local and not args.funds.exists() and not args.rebalance.exists()
    sources = None if unregistered else ResearchSources(args.funds, args.rebalance, local=args.local)
    if args.paper:
        if not args.local or args.agent or args.team_keys or args.open:
            raise ValueError("Use research --local --paper enroll or refresh on its own")
        desk = ResearchDesk(sources, home, history=args.history)
        for pid, message in incubation.batch(desk, enroll=args.paper == "enroll"):
            print(pid, message)
        return 0
    if workflow:
        from .workflow_workspace import WorkflowDesk, default_home

        team = args.out or default_home()
        home = HOME
        desk = WorkflowDesk(sources, home, team, history=args.history)
        if not keys:
            keys = {"local-analyst": _pilot_key(team, "workspace-manager.key")}
    else:
        desk = ResearchDesk(sources, home, examples=args.local, history=args.history, personal=not args.team_keys)
    if not keys:
        keys = {"pilot-manager": _pilot_key(home)}
    reader_key = _pilot_key(home, "finos-reader.key") if args.local and sources is not None else None
    agent_key = _pilot_key(home, "finos-agent.key") if args.agent else None
    if agent_key and (agent_key in keys.values() or agent_key == reader_key):
        raise ValueError("Use separate agent, reader and manager keys")
    try:
        server = make_server(desk, args.port, keys=keys, origin=args.origin, reader_key=reader_key)
    except OSError:
        if not (args.local and args.open and _running(args.port, args.origin, workflow=workflow)):
            raise
        webbrowser.open(_dashboard(home, args.origin, args.tab, workflow=workflow))
        return 0
    with server, ExitStack() as stack:
        if args.agent:
            from .research_agent import serve

            stack.enter_context(serve(desk, agent_key))
            print("FINOS Agent · http://localhost:7799", flush=True)
        scope = "비공개 연구" if workflow else sources.scope
        print(f"{APP} · {scope} · http://localhost:{server.server_port}", flush=True)
        if args.open:
            webbrowser.open(_dashboard(home, args.origin, args.tab, workflow=workflow))
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0
