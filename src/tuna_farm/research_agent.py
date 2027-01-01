"""FINOS personal agents. Only the current question and the public ETF comparison cross the model boundary."""

import json
import secrets
import sqlite3
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler
from threading import BoundedSemaphore, Lock, Thread

from . import agent_accounts as accounts
from . import agent_guardrails as guardrails
from . import (
    agent_settings,
    incubation_review,
    index_research,
    index_study,
    issuer_research,
    peer_study,
    postlaunch,
    research_compare,
)
from .openbb import _WorkspaceServer
from .workspace import load

_WIDGET = "tuna_farm_desk_overview"
_INDEX_FIELDS = ("index_pick", "index_weight", "index_every")
_FIELDS = ("fund_id", "peer_id", "study_days", "budget", "issuer", *_INDEX_FIELDS)
_STATUS = {"connected": "연결됨", "missing": "CLI 설치 필요", "login": "로그인 필요", "error": "상태 확인 실패"}
_PATHS = {f"/v1/{name}/query": name for name in accounts.LABELS}
_BUSY = BoundedSemaphore(1)


def agents():
    return {
        "tuna_" + provider: {
            "name": accounts.LABELS[provider],
            "description": f"{guardrails.NOTICE} ‘계정 상태’로 연결을 확인하세요.",
            "endpoints": {"query": path},
            "features": {"streaming": True, "widget-dashboard-select": True, **agent_settings.features(provider)},
        }
        for path, provider in _PATHS.items()
    }


class DisplayedComparison:
    """Work around stale grouped fund parameters in FINOS alpha, only within one public desktop."""

    def __init__(self, dashboard=None, *, bookmark=None):
        self._dashboard = dashboard
        self._bookmark = bookmark
        self._lock = Lock()
        self._latest = None

    def _registered(self):
        from uuid import UUID

        # A missing or changed registration requires a fresh visible render.
        try:
            value = self._dashboard
            if self._bookmark is not None:
                with self._bookmark.open(encoding="ascii") as stream:
                    value = stream.read(128)
                if len(value) == 128:
                    return None
            if not isinstance(value, str):
                return None
            uid = UUID(value.strip())
            return str(uid) if uid.int and str(uid) == value.strip().lower() else None
        except (OSError, ValueError):
            return None

    def record(self, params, start, end):
        choice = {k: params.get(k, "") for k in _FIELDS} if params is not None else None
        with self._lock:
            if self._latest is None or start >= self._latest[0]:
                self._latest = start, end, choice, self._registered()

    def confirm(self, values, widget, state):
        with self._lock:
            latest = self._latest
            dashboard = self._registered()
        if not dashboard or not isinstance(state, dict) or state.get("current_dashboard_uuid") != dashboard:
            raise ValueError("open the registered research dashboard")
        if latest is None or latest[2] is None or latest[3] != dashboard:
            raise ValueError("refresh the comparison")
        start, end, shown, _ = latest
        if any(shown[k] != values.get(k, "") for k in shown if k != "fund_id"):
            raise ValueError("refresh the selection")
        if shown["fund_id"] == values["fund_id"]:
            return values
        # A text filter can leave the previous ETF in current_value AND executed_value.
        # Accept the actual render only when FINOS identifies the same grouped widget
        # and its refresh time matches this request. Otherwise ask for a fresh render.
        stamp = widget["metadata"]["lastUpdated"]
        groups = state["current_dashboard_info"]["groups"]
        grouped = any(g.get("name") == "ETF" and isinstance(g.get("widget_uuids"), list)
                      and widget["uuid"] in g["widget_uuids"] for g in groups)
        if (not grouped or not shown["fund_id"] or type(stamp) is not int
                or not start - 250 <= stamp <= end + 1500):
            raise ValueError("ambiguous render")
        return {**values, "fund_id": shown["fund_id"]}


def selection(widgets, *, displayed=None, state=None):
    """Accept only the selected dashboard instance. Never execute posted endpoints or use supplied data."""
    if displayed is None:
        raise ValueError("refresh the comparison")
    if not isinstance(displayed, DisplayedComparison):
        raise TypeError("invalid comparison guard")
    selected = None
    for tier in ("primary", "secondary"):
        matches = [w for w in widgets.get(tier, []) if w.get("widget_id") == _WIDGET]
        if not matches:
            continue
        if len(matches) != 1 or not isinstance(matches[0].get("uuid"), str) or not matches[0]["uuid"].strip():
            raise ValueError("ambiguous comparison")
        values = {}
        for field in matches[0]["params"]:
            name = field["name"]
            if name not in _FIELDS:
                continue
            current = field.get("current_value")
            if name == "issuer" and current is None:
                current = ""
            if (name in values or not isinstance(current, str) or (not current and name != "issuer")
                    or field.get("executed_value") not in (None, "", current)):
                raise ValueError("uncommitted selection")
            values[name] = current
        if not {"fund_id", "peer_id"} <= values.keys():
            raise ValueError("missing selection")
        if values["peer_id"] == "market" and not {"study_days", "budget"} <= values.keys():
            raise ValueError("missing experiment")
        if values["peer_id"] in ("issuers", "postlaunch") and "study_days" not in values:
            raise ValueError("missing risk window")
        if values["peer_id"] in ("index", "paper") and not set(_INDEX_FIELDS) <= values.keys():
            raise ValueError("missing index method")
        if selected is None:
            selected = values, matches[0]
        elif selected[0] != values or selected[1]["uuid"] != matches[0]["uuid"]:
            raise ValueError("conflicting comparison widgets")
    if selected is None:
        raise ValueError("select the comparison widget")
    return displayed.confirm(*selected, state)


def _prompt(question, rows):
    fields = ("상품명", "종목코드", "기준일", "운용 방식", "비교지수", "자료", "항목 수", "공시 합계(%)",
              "상위 3개 합계(%)", *(f"{i}위{suffix}" for i in (1, 2, 3) for suffix in ("", " 코드", " 비중(%)")))
    data = {"공시": [{k: row[k] for k in fields if k in row} for row in rows], "질문": question}
    if len(rows) == 2:
        data["검산"] = research_compare.difference(rows)
    return (
        guardrails.instructions("comparison")
        + "첫 번째가 기준 상품입니다. 설정 바스켓을 실제 보유 내역, 지수 비중이나 투자 성과로 해석하지 마세요. "
        "공시의 차이가 시사하는 가설과 반론, 필요한 검증을 제시하세요. 한 상품이면 그 상품만 설명하세요.\n"
        + json.dumps(data, ensure_ascii=False, allow_nan=False)
    )


def _basket_facts(rows):
    facts = []
    for row in rows:
        line = f'- {row["상품명"]} · {row.get("기준일") or "기준일 미확인"}'
        if row["갱신 실패"]:
            line += " · 갱신 실패"
        else:
            total = research_compare.top_three(row)
            if total is not None:
                line += f" · 상위 3개 합계 {total:.2f}%"
            weights = []
            for i in (1, 2, 3):
                name, weight = row.get(f"{i}위"), row.get(f"{i}위 비중(%)")
                if name and weight is not None:
                    weights.append(f"{name} {weight:.2f}%")
            if weights:
                line += " · " + ", ".join(weights)
        facts.append(line)
    return "\n".join(facts)


def _comparison_reply(provider, rows, text):
    names = (r.get(key) for r in rows for key in ("상품명", "1위", "2위", "3위"))
    draft = guardrails.narrative("comparison", text, names)
    facts = _basket_facts(rows)
    if len(rows) == 2:
        facts += "\n\n" + research_compare.difference(rows)
    return (f"**ACE 설정 바스켓 · 공시 기준**\n\n{facts}\n\n"
            f"**{accounts.LABELS[provider]} 연구 초안**\n\n{draft}\n\n*실제 보유 내역은 별도로 확인하세요.*")


def _study_prompt(question, study):
    rows = [{k: v for k, v in row.items() if k != "출처"} for row in peer_study.public_rows(study)]
    basket = study["basket"]
    data = {"상품": rows, "ACE 설정 바스켓": {k: basket.get(k) for k in ("기준일", "1위", "2위", "3위", "상위 3개 합계(%)")},
            "연구 질문": study["idea"], "추가 검증": study["next_test"], "사용자 질문": question}
    return (
        guardrails.instructions("market")
        + "세 상품은 자료에 나온 상품명을 그대로 쓰고 투자자가 겪는 문제와 차별화할 설계를 제시하세요. "
        "기준 상품이 패시브면 지수 선정·비중 규칙, 액티브면 운용 가설·선별 신호와 대안 설명을 구체화하세요. "
        "신상품 가설, 반론, 미사용 기간에서 기각할 조건과 필요 자료, 수요 확인 방법을 구분하세요. "
        "실험은 최초 ACE 25·50·75%와 나머지 국내 경쟁 ETF를 보유한 과거 모의 비교입니다. "
        "전체·전반·후반의 차이를 정성적으로만 해석하고 보류 시 결과를 만들지 마세요. "
        "혼합 결과만으로 새 규칙, 초과성과 원인이나 시장 수요를 입증할 수 없습니다. "
        "설정 바스켓을 실제 잔고로 해석하거나 통화별 수익률과 서로 다른 기준의 비용을 서열화하지 마세요. "
        "상품 설명은 현재 참고용이며 당시 규칙으로 단정하지 마세요.\n"
        + json.dumps(data, ensure_ascii=False, allow_nan=False)
    )


def _study_reply(provider, study, text):
    basket = study["basket"]
    text = guardrails.narrative("market", text, (p["name"] for p in study["products"]))
    result = "\n".join("- " + line for line in peer_study.result_lines(study))
    legend = "ACE 비중 · 수익률 / 최대낙폭 · 전체 / 전반 / 후반\n\n" if study["trials"] else ""
    return (f'**{accounts.LABELS[provider]} · {basket["상품명"]} · {basket["운용 방식"]}**  \n'
            f'{study["day"]} 기준 · 한국 {study["window"]}거래일 · 연구 초안\n\n{text}\n\n'
            f'**Tuna Farm 국내 혼합 실험**  \n{study["rule"]}\n\n{legend}{result}\n\n'
            f'원화 수정종가 · 추가 거래비용 제외 · 표본 내 관찰  \n비교 근거 ID `{study["ref"]}`')


def _issuer_prompt(question, data):
    group = data["combined"]
    stats = issuer_research.public_rows(data)
    columns = ("종목", "공시 코드", "선택", "공시 비중(%)", "회계기", "EPS 변화", "이전 자료일",
               "비교 자료일", "예상 PER", "원화 위험 기여 순위", "기여 방향")
    payload = {"기준 상품": data["fund"], "운용 방식": data["style"], "기준 지수": data["benchmark"],
               "기준일": data["day"], "거래일": data["window"], "선택 종목": data["focus"]["name"],
               "위험 계산 범위": "보류" if not group else (
                   "일부 항목" if group["count"] < len(stats) else "공시 항목 전부"),
               "미검증 연구 예시": data["hypothesis"]["investor_value"],
               "열": columns, "종목별 관찰": [[row[key] for key in columns] for row in stats], "질문": question}
    return (
        guardrails.instructions("issuers")
        + "선택한 종목명을 그대로 첫 문장에 쓰세요. 공시 설정 바스켓에서 EPS 추정 방향, 예상 PER 구간, "
        "원화 변동성 기여 순위와 비중을 정성적으로 해석하세요. PER만으로 고평가·저평가를 단정하지 마세요. "
        "실제 보유·성과 기여·알파·지수 편입 비중으로 해석하지 마세요. 추정치는 두 자료일의 동일 회계기 비교이며 "
        "분석 거래일과 다릅니다. 누락값과 손실 기업은 추론하지 말고 확인할 자료를 제시하세요. "
        "순위는 측정 가능 부분에만 적용됩니다. 패시브면 지수 규칙과 집중, 액티브면 종목 선별과 업종 공통 효과를 구분하세요. "
        "선택 기업에 대한 구체적인 투자 가설 하나와 반론·검증 지표·기각 조건을 구분해 제시하세요. "
        "주당순이익·배수와 기여도 수치는 서버가 붙입니다. 주어지지 않은 수치나 사건은 만들지 마세요.\n"
        + json.dumps(payload, ensure_ascii=False, allow_nan=False)
    )


def _issuer_reply(provider, data, text):
    row = data["focus"]
    text = guardrails.narrative("issuers", text, (data["fund"], row["name"]))
    items = [*issuer_research.figures(row), issuer_research.scope(data), *data["warnings"]]
    facts = "\n".join("- " + line for line in items)
    return (f'**{accounts.LABELS[provider]} · {data["fund"]} · {data["style"]}**  \n'
            f'{data["day"]} · 설정 바스켓 · {data["window"]}거래일 · 연구 초안\n\n{text}\n\n'
            f'**Tuna Farm 검산 · {row["name"]}**\n\n{facts}\n\n'
            f'공시 비중 고정 · 실제 잔고와 구분  \n분석 근거 ID `{data["ref"]}`')


def _index_prompt(question, data):
    return (
        guardrails.instructions("index")
        + "JSON 객체 하나로 답하세요. 키는 rule, thesis, counter, reject입니다. "
        "thesis에는 투자자에게 의미 있는 가설과 설계 근거, counter에는 다른 설명을 쓰세요. "
        "reject에는 동일비중 또는 ACE 대비 기각 조건을 쓰세요. 성과를 추측하지 마세요. "
        "패시브는 지수 설계 효과, 액티브는 매니저의 가설을 규칙으로 근사할 때의 한계를 다루세요. "
        "rule은 다음 문법으로만 만드세요. "
        "첫 글자 L=과거 20일 저변동 우선, M=과거 20일 원화 수익률 상위, W=설정 바스켓 공시 비중 상위. "
        "둘째 글자 4 또는 6은 기업 수, 셋째 E=동일비중, R=순위 선형 가중 상한 30%, C=순위 가중 상한 20%. "
        "끝은 5 또는 20 거래일마다 조정. 예 M6R5. 4개와 C 조합은 불가능하다. "
        "현재 안 검토나 백테스트 요청은 화면의 rule을 그대로 쓰세요. 새 가설이나 변경 요청은 그 뜻에 맞게 설계하세요. "
        "실적·밸류에이션 등 지원하지 않는 신호, 기간이나 조건을 요구하면 대체하지 말고 rule=null을 쓰세요.\n"
        + json.dumps({"화면": index_research.public_rows(data)[0], "rule": data["rule"], "질문": question},
                     ensure_ascii=False)
    )


def _index_reply(provider, data, text):
    try:
        proposal = guardrails.draft("index", text)
        rule = proposal["rule"]
        if rule is None:
            return ("요청한 조건은 현재 자료로 검증할 수 없습니다. 저변동·추세·공시 비중 중 하나와 "
                    "기업 4개 또는 6개, 동일·순위 가중, 5일 또는 20일 주기로 설계해 주세요.")
        label = index_study.label(rule)
    except (ValueError, TypeError, RecursionError):
        return "AI 제안이 연구 기준에 맞지 않아 계산을 보류했습니다. 규칙을 지정해 다시 질문하세요."
    m, tr = data["manifest"], data["train"]
    selected = tr["trials"][rule]
    name = "화면 규칙" if rule == data["rule"] else "변경 제안 · 위젯은 그대로 유지"
    lines = [f'**{m["name"]} · {m["style"]}**  \n{name} · {label}',
             f'**{accounts.LABELS[provider]} 가설**　{proposal["thesis"]}',
             f'**반론**　{proposal["counter"]}  \n**기각 조건**　{proposal["reject"]}',
             f'**로컬 계산 · 설계 구간**  \n{tr["dates"][0]} ~ {tr["dates"][-1]} · 원화 · 거래금액당 10bp']
    if selected["status"] == "failed":
        lines.append("산출 보류 · " + selected["reason"])
    else:
        lines.append("\n".join("- " + s for s in index_research.comparison({**tr, "selected": selected})))
        latest = selected["events"][-1]
        lines.append(f'**{latest["day"]} 모의 편입**  \n' + " · ".join(
            f'{data["panel"]["rows"][k]["name"]} {w:.2%}' for k, w in latest["weights"].items()))
    lines.append('과거 설정 바스켓 표본을 이용한 사후 모의분석입니다. 최초 공개 시각과 장기 유효성은 미확인입니다. '
                 + (f'남은 {tr["reserved"]}일은 아이디어 저장 후 별도로 검증합니다.' if "net" in selected
                    else "실패한 규칙은 검증하지 않습니다."))
    lines.append(f'분석 근거 ID　`{index_research.ref(data, rule)}`')
    return "\n\n".join(lines)


def _paper_prompt(question, data):
    return (
        guardrails.instructions("paper")
        + "출시 검토용 JSON 객체 하나로 답하세요. 키는 portfolio, demand, next입니다. "
        "portfolio에는 규칙을 반박할 관측을 제시하세요. 패시브는 복제 비용, 액티브는 매니저 가설의 한계를 다루세요. "
        "등록 전 모의 결과로 성과를 단정하지 마세요. demand에는 기준 ETF의 좌수 변화가 신상품 수요와 무관할 수 있는 "
        "이유를 쓰세요. next에는 추가로 확인할 자료와 담당 역할을 제안하세요. "
        "출시 여부나 시점을 결정하거나 수익률과 수요를 예측하지 마세요.\n"
        + json.dumps({"화면": incubation_review.public_rows(data)[0], "질문": question}, ensure_ascii=False))


def _postlaunch_prompt(question, data):
    return (
        guardrails.instructions("postlaunch")
        + "출시 후 연구를 위한 JSON 객체 하나로 답하세요. 키는 challenge, improve, test, demand입니다. "
        "challenge에는 출시 취지와 관찰 방향을 비교하고 성과의 다른 원인을 짚으세요. improve에는 국내 경쟁 상품과 "
        "확인된 규칙에 근거해 바꿔 볼 조건 하나를 제안하세요. 명칭 변경과 정기 교체는 방법론 변경과 구분하세요. "
        "test에는 패시브의 복제 비용·쏠림 또는 액티브의 운용 가설·요인 노출을 구분할 기각 조건을 쓰세요. "
        "demand에는 좌수 변화의 대체 설명과 확인할 수요 자료를 쓰세요. "
        "판매 실적, 수요 달성, 인과관계를 단정하지 마세요. 예상치 대조는 로컬에서만 합니다.\n"
        + json.dumps({"화면": postlaunch.public_rows(data)[0], "질문": question}, ensure_ascii=False))


def _postlaunch_reply(provider, data, text):
    try:
        obj = guardrails.draft("postlaunch", text)
        draft = (f'**{accounts.LABELS[provider]} 개선안 · 검토 전**\n\n{obj["improve"]}\n\n'
                 f'**다른 설명**　{obj["challenge"]}\n\n**기각 조건**　{obj["test"]}\n\n'
                 f'**수요 검증**　{obj["demand"]}')
    except (ValueError, TypeError, RecursionError):
        draft = "AI 초안이 검토 기준에 맞지 않아 기존 연구 질문을 표시합니다. " + data["methods"]["question"]
    results = "\n".join("- " + s for s in postlaunch.summary(data))
    return (f'**{data["name"]} · {data["style"]} 출시 후 연구**\n\n'
            f'**출시 취지**　{data["thesis"]["thesis"]}\n\n{results}\n\n{draft}\n\n'
            f'아이디어 작성 → 분석 근거 ID　`{data["ref"]}`')


def _paper_reply(provider, data, text):
    label = index_study.label(data["rule"])
    title = f'**{data["name"]} · {data["style"]}**  \n{label}'
    try:
        obj = guardrails.draft("paper", text)
        draft = (f'**{accounts.LABELS[provider]} 검토 초안**\n\n{obj["portfolio"]}\n\n'
                 f'**수요 반론**　{obj["demand"]}\n\n**다음 검증**　{obj["next"]}')
    except (ValueError, TypeError, RecursionError):
        draft = "AI 초안이 검토 기준에 맞지 않아 로컬 검증 결과만 표시합니다."
    local = "\n".join("- " + s for s in incubation_review.summary(data))
    status = "공동 검토" if data["review"]["status"] == "review" else "시점 보류"
    return (f'{title}\n\n**출시 {status} · 로컬 검증**\n\n{local}\n\n{draft}\n\n'
            f'모의 운용 ID　`{data["id"]}` · 담당자 검토 전')


def _account(provider, state, *, connect=False):
    name = accounts.LABELS[provider]
    if connect and state == "login":
        accounts.login(provider)
        return (f"**{name}** 로그인 절차를 시작했습니다. 공식 로그인 화면에서 직접 인증한 뒤 "
                "이 패널에 **계정 상태**를 입력하세요. 인증 코드나 비밀번호는 채팅에 넣지 마세요.")
    if state == "connected":
        return f"**{name} · 연결됨**\n\n전략 연구에서 기준 ETF를 선택하고 질문하세요. 현재 질문과 공개 비교 자료만 전달합니다."
    return f"**{name} · {_STATUS[state]}**" + (
        "\n\n**연결**을 입력하면 이 PC에서 공식 로그인이 시작됩니다." if state == "login"
        else "\n\n이 PC에서 해당 CLI의 설치와 실행 상태를 확인하세요.")


def _personal_pilot(desk):
    return (getattr(desk, "personal", True) is True and getattr(desk, "team_home", None) is None
            and desk.sources.scope == "public")


def answer(desk, provider, body):
    if not _personal_pilot(desk) or provider not in accounts.LABELS:
        raise ValueError("invalid scope")
    last = body["messages"][-1]
    question = last["content"]
    if last["role"] != "human" or not isinstance(question, str) or not 0 < len(question.strip()) <= 3000:
        return "현재 질문을 3,000자 이내의 글로 입력하세요."
    question = question.strip()
    if question in ("상태", "계정 상태", "연결 상태"):
        lines = [f"- {name} · {_STATUS[accounts.status(key)]}" for key, name in accounts.LABELS.items()]
        return (f"**현재 선택한 계정 · {accounts.LABELS[provider]}**\n\n" + "\n".join(lines)
                + "\n\n입력창 아래에서 계정을 고른 뒤 **계정 연결**을 입력하세요. "
                "질문을 보내면 선택한 서비스에 현재 질문과 공개 ETF 비교 자료가 전달됩니다.")
    if question in ("연결", "계정 연결", "로그인"):
        return _account(provider, accounts.status(provider), connect=True)
    try:
        settings = agent_settings.AgentSettings.from_request(provider, body)
    except ValueError as exc:
        return str(exc)
    if question == "모델 설정":
        return f"**{accounts.LABELS[provider]} · 선택한 설정**  \n" + settings.summary()
    if body.get("documents") or body.get("context"):
        return "첨부 자료를 빼고 공개 ETF 비교에 대해 질문해 주세요."
    try:
        params = selection(body.get("widgets", {}), displayed=getattr(desk, "displayed", None),
                           state=body.get("workspace_state"))
    except (KeyError, AttributeError, TypeError, ValueError, OSError):
        return "화면에서 선택한 ETF를 확인할 수 없습니다. **전략 연구**를 새로고침하고 **ETF 전략 비교**에서 다시 선택하세요."
    if warning := guardrails.question_warning(question, params["peer_id"]):
        return warning
    try:
        study = desk.study(params) if params["peer_id"] == "market" else None
        index = desk.index(params) if params["peer_id"] == "index" else None
        paper = desk.paper(params) if params["peer_id"] == "paper" else None
        launch = desk.postlaunch(params) if params["peer_id"] == "postlaunch" else None
        if paper and not paper["registered"]:
            return incubation_review.summary(paper)[0] + " " + paper.get("ref", "")
        issuer = desk.issuers(params) if params["peer_id"] == "issuers" else None
        if issuer and not issuer["focus"]:
            return "선택한 ETF에서 종목 한 개를 특정할 수 없습니다. **종목명 또는 코드**에 정확한 이름을 입력하거나 비워 주세요."
        rows = None if issuer or index or paper or launch else [study["basket"]] if study else desk._comparison(params)
    except (KeyError, AttributeError, TypeError, ValueError, sqlite3.Error, OSError):
        return "현재 상품과 분석 자료를 확인할 수 없습니다. **전략 연구**를 새로고침한 뒤 **ETF 전략 비교**에서 다시 질문하세요."
    if rows is not None and (warning := research_compare.comparison_warning(rows)):
        return f"{warning}\n\n{_basket_facts(rows)}"
    if not _BUSY.acquire(blocking=False):
        return "분석이 이미 진행 중입니다. 답변이 끝난 뒤 다시 질문하세요."
    try:
        state = accounts.status(provider)
        if state != "connected":
            return _account(provider, state)

        def ask(prompt):
            return accounts.ask(provider, prompt, settings=settings)

        if launch:
            return _postlaunch_reply(provider, launch, ask(_postlaunch_prompt(question, launch)))
        if paper:
            return _paper_reply(provider, paper, ask(_paper_prompt(question, paper)))
        if index:
            return _index_reply(provider, index, ask(_index_prompt(question, index)))
        if issuer:
            return _issuer_reply(provider, issuer, ask(_issuer_prompt(question, issuer)))
        text = ask(_study_prompt(question, study) if study else _prompt(question, rows))
    finally:
        _BUSY.release()
    if study:
        return _study_reply(provider, study, text)
    return _comparison_reply(provider, rows, text)


def make_agent_server(desk, key, port=7799):
    if not _personal_pilot(desk) or not key or len(key) < 32:
        raise ValueError("Public pilot and separate agent key required")

    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def log_message(self, *args):
            pass

        def _send(self, status, data=b"", mime="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _handle(self):
            hosts = ("localhost", "127.0.0.1", "host.docker.internal")
            if self.headers.get("Host") not in {f"{h}:{self.server.server_port}" for h in hosts}:
                return self._send(403)
            if not secrets.compare_digest(self.headers.get("X-API-KEY", "").encode(), key.encode()):
                return self._send(401)
            if self.command == "GET" and self.path == "/agents.json":
                return self._send(200, json.dumps(agents(), ensure_ascii=False).encode())
            if self.command != "POST" or self.path not in _PATHS:
                return self._send(404)
            if self.headers.get_content_type() != "application/json":
                return self._send(415)
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 < length <= 2_000_000 or "Transfer-Encoding" in self.headers:
                    return self._send(413)
                request = load(self.rfile.read(length).decode("utf-8"))
                if not isinstance(request, dict) or not isinstance(request.get("messages"), list):
                    return self._send(400)
            except (ValueError, RecursionError):
                return self._send(400)
            try:
                reply = answer(desk, _PATHS[self.path], request)
            except (ValueError, KeyError, IndexError, TypeError, OSError, RuntimeError):
                reply = "응답을 받지 못했습니다. ‘계정 상태’로 연결을 확인하고 잠시 후 다시 시도하세요."
            data = json.dumps({"delta": reply}, ensure_ascii=False)
            self._send(200, f"event: copilotMessageChunk\ndata: {data}\n\n".encode(), "text/event-stream")

        do_GET = do_POST = _handle

    return _WorkspaceServer(("127.0.0.1", port), Handler)


@contextmanager
def serve(desk, key):
    with make_agent_server(desk, key) as server:
        path = desk.idea_path.parent / "finos-app.id"
        desk.displayed = DisplayedComparison(bookmark=path)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield
        finally:
            desk.displayed = None
            server.shutdown()
            thread.join()
