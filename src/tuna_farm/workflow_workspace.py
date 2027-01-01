"""Two private FINOS dashboards on a single local research connection."""
import os
import sqlite3
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

from . import development_workspace as development
from . import (
    external_peers,
    filing_search,
    history_render,
    idea_inbox,
    peer_study,
    periods,
    proposal_score,
    timing_data,
    workflow_library,
)
from . import managed_workspace as managed
from . import workflow_research as research
from .history_finos import _field
from .history_views import HistoryViews
from .research_desk import _HTML, _JSON, HISTORY_HOME, ResearchDesk, definitions

DEVELOP = "Tuna Farm · 신상품 개발"
MANAGE = "Tuna Farm · 출시 상품 관리"
_LABELS = {"inbox": "아이디어 발굴", "strategy": "전략 연구", "validation": "전략 검증",
           "venture": "VC 투자 동향", "timing": "시장 타이밍",
           "incubation": "모의 운용", "verdict": "검토와 결과", "compare": "시장·전략 비교",
           "knowledge": "팀 연구 기록", "filings": "공시 검색", "brief": "변경 브리핑", "funds": "상품 분석",
           "issuer": "종목 이슈", "evidence": "리밸런싱", "report": "판단과 보고서", "postlaunch": "출시 후 점검"}
# Only these placements determine the default apps. Retiring a placement must
# not break an existing dashboard or remove its widget from the library.
_NEW = {"inbox": ("inbox",), "venture": ("venture",), "strategy": ("strategy", "patterns"), "validation": ("validation",),
        "incubation": ("incubation",), "timing": ("timing",), "verdict": ("verdict",), "compare": ("peers",),
        "knowledge": ("knowledge",), "filings": ("filings",)}
_EXISTING = {"brief": ("brief",), "funds": ("funds",), "issuer": ("issuer", "security"),
             "evidence": ("evidence",), "report": ("report", "decision", "followup"),
             "postlaunch": ("postlaunch",), "compare_m": ("peers_m", "market", "quality"),
             "knowledge_m": ("knowledge_m", "history"), "filings_m": ("filings_m",)}
MANAGEMENT_TABS = tuple(_EXISTING)
TABS = (*_NEW, *_EXISTING)
_PREFIX = "tuna_farm_desk_"


def default_home():
    root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    return root / "Tuna Farm" / "Research" / "workspace"


def _seed(source, destination):
    """Migrate once via SQLite backup. A restart must never replace newer private work."""
    if destination.exists() or not source.is_file():
        return
    tmp = destination.with_suffix("." + uuid4().hex + ".tmp")
    try:
        uri = source.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as original, closing(sqlite3.connect(tmp)) as clone:
            original.backup(clone)
            if clone.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("이전 원장을 확인하세요.")
        try:
            os.link(tmp, destination)
        except FileExistsError:
            pass
    finally:
        tmp.unlink(missing_ok=True)


def _parameters(base):
    fund = base[_PREFIX + "funds"]["params"][0] if base else None
    stage = base[_PREFIX + "evidence"]["params"][1] if base else None
    period = _field("study_days", "비교 기간", "60", periods.options(peer_study.WINDOWS))
    selection = _field("idea_id", "테마 번호 또는 아이디어 ID")
    idea = [selection, _field("version", "제안 버전 · 비우면 최신")]
    experiment = [*idea, _field("experiment_id", "실험 ID · 선택")]
    return {
        "brief": ("변경 사항과 다음 확인", [fund] if fund else []),
        "issuer": ("종목 이슈와 관련 상품", [fund, _field("issuer", "종목명 또는 코드"), period]),
        "postlaunch": ("출시 당시 가설과 관측", [fund, period]),
        "report": ("운용 검토 보고서", [fund, stage, managed.report_form()]),
        "inbox": ("노션 리서치와 신상품 제안", [selection,
            _field("kind", "자료 구분", "all", [("all", "전체 자료"), ("theme", "테마 후보"), ("task", "리서치 작업")]),
            _field("query", "자료와 제안 검색"), research.proposal_form()]),
        "strategy": ("고객 가설과 반론", [*idea, research.proposal_form()]),
        "venture": ("VC 투자 동향", [_field("vc_query", "기업·산업·투자자 검색")]),
        "timing": ("시장과 바스켓 전망", [*experiment,
            _field("timing_method", "방법론 ID · 선택"),
            _field("timing_symbol", "섹터·대표지수", "XLK", [
                (k, f"{timing_data._NAMES[k]} ({k})") for k in timing_data.SECTORS + timing_data.MARKET]),
            _field("timing_peer", "국내 경쟁 ETF", description="6자리 종목코드"),
            _field("timing_date", "미국 기준일", description="YYYY-MM-DD · 최신 종가")]),
        "patterns": ("ACE 브랜드와 라인업 · 중복 검토", []),
        "validation": ("독립 종목군과 규칙 검증", [*experiment, development.study_form(), development.method_form()]),
        "incubation": ("고정 방법론과 등록 후 관측", [*experiment, development.method_form()]),
        "verdict": ("독립 평가와 개발 판단", [*experiment, proposal_score.form(), development.form()]),
        "peers": ("국내 경쟁 상품과 해외 참고 상품", [_field("peer", "이름·코드·방법 · 쉼표로 구분"), research.note_form()]),
        "knowledge": ("제안·판단·연구 메모 검색", [_field("query", "작성자·내용·ID 검색"), research.note_form()]),
        "filings": ("공시 본문과 재무 수치", filing_search.parameters()),
    }


def _original_widgets(has_funds):
    """Stable IDs, sections and original FINOS heights, independent of today's layout."""
    yield "inbox", DEVELOP, "inbox", 30
    yield "venture", DEVELOP, "venture", 24
    yield "timing", DEVELOP, "timing", 42
    yield "strategy", DEVELOP, "strategy", 16
    yield "patterns", DEVELOP, "strategy", 21
    for slug in ("validation", "incubation", "verdict"):
        yield slug, DEVELOP, slug, 30
    yield "peers", DEVELOP, "compare", 30
    yield "knowledge", DEVELOP, "knowledge", 30
    yield "filings", DEVELOP, "filings", 30
    yield "brief", MANAGE, "brief", 30
    if has_funds:
        yield "funds", MANAGE, "funds", 30
        yield "issuer", MANAGE, "issuer", 16
        yield "security", MANAGE, "issuer", 21
        yield "evidence", MANAGE, "evidence", 30
        yield "report", MANAGE, "report", 16
        yield "decision", MANAGE, "report", 21
        yield "followup", MANAGE, "report", 21
        yield "postlaunch", MANAGE, "postlaunch", 30
    yield "peers_m", MANAGE, "compare", 16 if has_funds else 30
    if has_funds:
        yield "market", MANAGE, "compare", 21
        yield "quality", MANAGE, "compare", 21
    yield "knowledge_m", MANAGE, "knowledge", 16 if has_funds else 30
    if has_funds:
        yield "history", MANAGE, "knowledge", 21
    yield "filings_m", MANAGE, "filings", 30


def _html_widget(slug, title, params, description):
    return {"name": title, "type": "html", "source": ["Tuna Farm"], "params": deepcopy(params),
            "endpoint": _HTML[1:] + slug, "description": description}


def widget_catalog(catalog, public):
    """Build the complete team catalog, retaining the original IDs and grid defaults."""
    base = definitions(catalog, public=public)[0] if catalog else {}
    extra = _parameters(base)
    widgets = {}

    def register(wid, widget, category, section, height):
        if wid in widgets:
            raise ValueError("Duplicate team widget ID")
        widget.update(category=category, subCategory=section, staleTime=1000, exportable=False,
                      disableRetrievalForCopilot=True, gridData={"w": 40, "h": height})
        widgets[wid] = widget

    for key, app, section, height in _original_widgets(bool(catalog)):
        wid, slug, label = _PREFIX + key, key.removesuffix("_m"), _LABELS[section]
        if slug in extra:
            title, params = extra[slug]
            widget = _html_widget(slug, title, params, label + " · " + title)
        else:
            widget = deepcopy(base[wid])
            if slug == "evidence":
                widget["name"] = "리밸런싱 근거와 비용"
            if slug == "followup":
                widget["name"] = "독립 검토와 사후 결과"
        register(wid, widget, app, label, height)

    # Reuse the exact selector labels, values and options without copying forms.
    fields = {p["paramName"]: p for p in extra["strategy"][1] if p["type"] != "form"}
    if catalog:
        fields.update({p["paramName"]: p for p in base[_PREFIX + "funds"]["params"]})
    for slug, view in workflow_library.VIEWS.items():
        if "fund_id" in view.fields and not catalog:
            continue
        params = [fields[k] for k in view.fields if k != "run_id" or public]
        register(_PREFIX + slug, _html_widget(slug, view.name, params, view.description),
                 "Tuna Farm · 위젯 라이브러리", view.category, 24)
    return widgets


def _apps(catalog, widgets):
    """Only placed widgets participate in the default layouts and parameter groups."""
    apps = []
    for app, desc, pages in ((DEVELOP, "팀 리서치에서 제안, 검증, 모의 운용과 개발 판단까지 이어갑니다.", _NEW),
                             (MANAGE, "출시한 ACE ETF의 공시, 이슈, 리밸런싱 사례와 이후 결과를 검토합니다.", _EXISTING)):
        tabs, members = {}, {}
        for key, slugs in pages.items():
            layout = []
            for slug in slugs:
                wid = _PREFIX + slug
                if not catalog and wid not in widgets:
                    continue
                widget = widgets[wid]
                values = {p["paramName"]: p["value"] for p in widget["params"] if p["type"] != "form"}
                for field in values:
                    members.setdefault(field, []).append(wid)
                layout.append({"i": wid, "x": 0, "y": sum(item["h"] for item in layout),
                               **widget["gridData"], "state": {"params": values}})
            if layout:
                tabs[key] = {"id": key, "name": _LABELS[key.removesuffix("_m")], "layout": layout}
        groups = [{"name": name, "type": "param", "paramName": field, "defaultValue": default,
                   "widgetIds": members[field]}
                  for name, field, default in (("ETF", "fund_id", next(iter(catalog), "")), ("검토 단계", "stage", "monitor"),
                                               ("테마 번호 또는 아이디어 ID", "idea_id", ""), ("제안 버전", "version", ""),
                                               ("실험", "experiment_id", ""))
                  if field in members]
        apps.append({"name": app, "description": desc, "tabs": tabs, "groups": groups,
                     "prompts": [], "img": "", "allowCustomization": True})
    return apps


def dashboards(catalog, public):
    widgets = widget_catalog(catalog, public)
    return widgets, _apps(catalog, widgets)


class WorkflowDesk(ResearchDesk):
    def __init__(self, sources, pilot_home, team_home, *, history=HISTORY_HOME):
        self.pilot_home = Path(pilot_home).resolve()
        self.team_home = Path(team_home).resolve()
        if self.team_home.is_relative_to(self.pilot_home) or self.pilot_home.is_relative_to(self.team_home):
            raise ValueError("공개 자료와 별도의 팀 연구 폴더를 지정하세요.")
        self.inbox_path = idea_inbox._private_path(self.team_home / "notion.sqlite")
        self.team_home.mkdir(parents=True, exist_ok=True, mode=0o700)
        public = sources is not None and sources.scope == "public"
        if public:
            for name in ("decisions.sqlite", "ideas.sqlite"):
                _seed(self.pilot_home / name, self.team_home / name)
        if sources is None:
            self.sources = self.displayed = None
            self.personal = self.with_study = False
            self.markets = HistoryViews(history)
            self.catalog, self.discovery = {}, {}
            self.idea_path = self.team_home / "ideas.sqlite"
            self.path = self.team_home / "decisions.sqlite"
            self.write_routes = {_JSON + "ideas": (None, None, "ideas")}
            self.reader_routes = frozenset()
        else:
            super().__init__(sources, self.team_home, history=history, personal=False)
        self.study_home = self.pilot_home
        widgets, apps = dashboards(self.catalog, public)
        self.discovery.update({"/": {"name": "Tuna Farm", "scope": "workspace", "demo": False, "finos": True},
                               "/widgets.json": widgets, "/apps.json": apps, "/agents.json": {}})
        self.read_routes = frozenset(self.discovery) | self.reader_routes | {
            "/" + widget["endpoint"] for widget in widgets.values()}
        self.write_routes.pop(_JSON + "paper", None)
        for ticker, fund in self.catalog.items():
            for stage in fund["runs"]:
                self.write_routes[f"{_JSON}{ticker}/{stage}/report"] = (ticker, stage, "report")
        for slug in ("verdict", "score", "study", "method", "note"):
            self.write_routes[_JSON + slug] = (None, None, slug)

    def submit(self, owner, route, data):
        ticker, stage, action = self.write_routes[route]
        if action == "report":
            return managed.save_report(self, owner, ticker, stage, data)
        handler = {"ideas": research.save_proposal, "note": research.save_note, "study": development.submit_study,
                   "method": development.submit_method, "verdict": development.submit,
                   "score": proposal_score.submit}.get(action)
        if handler:
            return handler(self, owner, data)
        return super().submit(owner, route, data)

    def _get(self, slug, params, html):
        if slug == "timing":
            from . import timing_view
            return timing_view.view(self, params)["html"]
        if slug == "venture":
            return research.venture(self, params)
        if slug in workflow_library.VIEWS:
            definition = self.discovery["/widgets.json"][_PREFIX + slug]
            return workflow_library.render(self, slug, params, definition)
        if slug in development._PAGES:
            try:
                return development.render(self, slug, params)
            except ValueError:
                return history_render._page('<div class="notice alert" role="alert">조회 보류 · 아이디어 ID와 제안 버전, '
                                            '연결된 실험 ID를 확인하세요. 선택을 비워 목록을 볼 수 있습니다.</div>',
                                            params.get("theme"))
        if slug == "patterns":
            from . import house_patterns
            return house_patterns.render(self, params)
        handler = {"inbox": research.inbox, "peers": external_peers.render, "knowledge": research.knowledge,
                   "issuer": managed.issuer, "postlaunch": managed.postlaunch, "report": managed.report,
                   "brief": managed.brief, "filings": filing_search.render}.get(slug)
        if handler:
            return handler(self, params)
        return super()._get(slug, params, html)
