"""Read team evidence by candidate or by the exact citation of a proposal revision."""

import re
import sqlite3
from contextlib import closing
from pathlib import Path

from . import development_workspace as development
from . import (
    idea_inbox,
    issuer_watch_view,
    lab_log,
    product_ideas,
    theme_batch,
    theme_cases,
    theme_lab,
    theme_lab_view,
    theme_recovery_view,
)
from .history_render import _details, _e, _line, _page, _section, _table
from .workspace import load

_ERRORS = (ValueError, TypeError, KeyError, IndexError, AttributeError, OSError, sqlite3.Error, ArithmeticError)
_CANDIDATE = re.compile(r"T[0-9]{2}|N[0-9A-F]{10}")


def _hold(reason):
    return f'<p class="notice alert" role="alert">조회 보류 · {reason}</p>'


def _source(source):
    if not source["source_id"] or not re.fullmatch("[0-9a-f]{64}", source["version"]):
        raise ValueError
    out = development._citation(source)
    out += _line("원문 수집 시각", _e(source["captured_at"]))
    if source.get("date"):
        out += _line("자료 기준일", _e(source["date"]))
    if source.get("summary"):
        out += _details("저장된 조사 내용", '<p style="white-space:pre-line">' + _e(source["summary"]) + "</p>"
                        + '<p class="caption">노션 링크를 열면 이후 수정본이 표시될 수 있습니다.</p>')
    if source.get("next"):
        out += _line("원문 재검토 조건", _e(source["next"]))
    return out


def _observations(batch, case):
    out = _section("사후 관찰", f'{_e(batch["start"])} ~ {_e(batch["as_of"])}')
    groups = {"owns": "편입 후보", "excluded": "제외 비교군", "us": "미국 참고 상품",
              "kr": "국내 비교 상품", "parent": "모지수 비교 상품"}
    by_currency = {"KRW": [], "USD": []}
    for key, obs in case["observations"].items():
        label = groups.get(key, _e(key))
        if obs["status"] != "ok":
            out += _line(label + " · 계산 보류", _e(" · ".join(obs["diagnostics"])))
            continue
        if key in ("owns", "excluded"):
            label += f' {len(obs["members"])}개'
        else:
            label = theme_cases._name(batch, case, obs["members"][0]["symbol"])
        by_currency[obs["currency"]].append((
            label, _e(obs["start"]) + " ~ " + _e(obs["end"]), f'{obs["return_pct"]:+.2f}%',
            f'{obs["max_drawdown_pct"]:.2f}%',
        ))
    for currency, rows in by_currency.items():
        if rows:
            out += _table([f"관찰 대상 · {currency}", "현지 거래일", "수정종가 변화", "최대 낙폭"], rows)
    if not any(by_currency.values()):
        return out + '<p class="caption">확인한 가격 관찰이 없습니다.</p>'
    market = batch["market"]
    out += ('<p class="caption">여러 종목은 첫날 같은 비중으로 두고 조정 없이 관찰했습니다. '
            '환율과 매매비용은 반영하지 않았습니다. 등록 이후 모의 성과와 구분하세요.</p>')
    return out + _details("시세 출처와 검증 시점",
                          _line("시세 버전", _e(market["snapshot_id"]))
                          + _line("검증 ID", _e(market["audit_id"]) + " · " + _e(market["audit_status"]))
                          + _line("로컬 최초 확인", _e(market["first_seen_at"])))


def _case(batch, case):
    if case["source_version"] != case["source"]["version"] or case["source_id"] != case["source"]["source_id"]:
        raise ValueError
    out = _section("추가로 확인할 자료") + _line("미확인", _e(case["shortfall"]))
    out += _line("다음 확인", _e(case["next"]))
    if case["references"]:
        out += _details("참고 원문과 수정 시각", _table(["자료", "원본 수정", "출처"],
                        ((_e(r["title"]), _e(r["edited_at"]), _e(r["url"])) for r in case["references"])))
    return out + _line("검토본 버전", _e(batch["id"])) + _observations(batch, case)


def _proposal(desk, key, version):
    # Read the original event without creating a journal or resolving a mutable Notion pointer.
    home = Path(desk.team_home).resolve()
    path = idea_inbox._private_path(desk.idea_path)
    if path != home / "ideas.sqlite" or not path.is_file():
        raise ValueError
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        row = db.execute("""SELECT event_key, actor, recorded_at, body, revision FROM (
            SELECT event_key, actor, recorded_at, body, row_number() OVER (ORDER BY seq) AS revision
            FROM lab_events WHERE data_kind=? AND experiment_id=? AND event='draft')
            WHERE ?3 IS NULL OR revision=?3 ORDER BY revision DESC LIMIT 1""",
            (product_ideas._KIND, key, int(version) if version else None)).fetchone()
    if not row:
        raise ValueError
    event, actor, stamp, body, index = row
    draft = load(body)
    if event != lab_log.digest([actor, draft]) or draft.get("study"):
        raise ValueError
    out = _section(_e(draft["title"]), f'{_e(key)} · {index}차') + _line("제안 저장 시각", _e(stamp))
    source = draft.get("source")
    if not source:
        return out + _hold("이 제안 버전에 인용한 테마 원문이 없습니다.")
    out += _section("제안에 인용한 원문") + _source(source)
    if not source.get("preview_ref") and not source.get("preview_version"):
        return out + '<p class="caption">이 제안에는 별도 검토본이나 사후 관찰을 첨부하지 않았습니다.</p>'
    try:
        pinned = source["preview_version"]
        if not re.fullmatch("[a-f0-9]{64}", pinned):
            raise ValueError
        file = home / "theme-review" / (pinned + ".json")
        if idea_inbox._private_path(file) != file:
            raise ValueError
        batch = theme_batch.verify(load(file.read_bytes()))
        case, = (c for c in batch["cases"] if theme_cases._token(batch, c) == source["preview_ref"])
        if batch["id"] != pinned or any(case["source"][k] != source[k] for k in ("source_id", "version")):
            raise ValueError
        return out + _case(batch, case)
    except _ERRORS:
        return out + _hold("제안에 연결된 검토본을 확인할 수 없습니다. 자료 담당자가 원본 버전을 대조하세요.")


def _investigation(root, selected, key, source=None):
    try:
        job, = selected
        if (not re.fullmatch("[a-f0-9]{24}", job["ticket"]) or not re.fullmatch("[a-f0-9]{64}", job["version"])
                or bool(job["original"]) != bool(source)
                or source and any(job[k] != source[k] for k in ("source_id", "version"))):
            raise ValueError
        panel = theme_lab_view._panel(root, [job], key)
        if source:
            return _details("같은 원문에 대한 후속 조사", panel)
        return _line("원문 버전", _e(job["version"])) + panel
    except _ERRORS:
        return _hold("조사 후보 번호와 원문 버전, 조사 기록을 대조하세요.")


def _candidates(desk, key):
    batch = theme_cases._batch(desk)
    cases = batch["cases"] if batch else []
    root = theme_lab.home(desk.team_home)
    notice = ""
    try:
        plan = theme_lab.tasks(root)
        if plan["jobs"] and plan["batch"] != (batch["id"] if batch else ""):
            raise ValueError
        jobs = plan["jobs"]
    except _ERRORS:
        jobs = []
        notice = _hold("조사 목록과 검토본의 버전을 대조하세요.")
    if not key:
        out = ('<p>테마 번호나 조사 후보 번호를 선택하면 원문과 미확인 자료를 볼 수 있습니다. '
               '저장한 제안은 아이디어 ID와 버전으로 조회하세요. 버전을 비우면 최신 제안이 열립니다.</p>')
        rows = [(_e(c["code"]), _e(c["title"]), _e(c["source"]["edited_at"]), _e(c["shortfall"])) for c in cases]
        rows += [(_e(j["code"]), _e(j["title"]), _e(j["as_of"]), _e(j["issue"])) for j in jobs if not j["original"]]
        return out + notice + (_table(["번호", "테마", "원본 수정 또는 기준일", "확인할 자료와 질문"], rows, prose=(1, 3))
                               if rows else '<p class="empty">등록된 테마와 조사 후보가 없습니다.</p>')
    selected = [j for j in jobs if j["code"] == key]
    if key.startswith("N"):
        return notice or _investigation(root, selected, key)
    case, = (c for c in cases if c["code"] == key)
    source = case["source"]
    out = _section(_e(case["title"]), key) + _source(source) + _case(batch, case)
    if selected:
        out += _investigation(root, selected, key, source)
    # Later evidence belongs to the current candidate only. Never attach it to
    # a saved proposal that cites an earlier state of the research.
    for label, render_section in (("기업별 사업 지표와 근거", issuer_watch_view.render),
                                  ("과거 종목군과 누락 자료 재조사", theme_recovery_view.render)):
        try:
            section = render_section(desk, batch, case)
        except _ERRORS:
            section = _hold("자료 담당자가 후속 조사본과 원문 버전을 확인하세요.")
        if section:
            out += _details("후속 조사 · " + label, section)
    return out + notice


def render(desk, params):
    """Only the team workspace can read evidence. Never change a research record."""
    title = '<h1>테마 조사 근거</h1>'
    theme = params.get("theme", "") if isinstance(params, dict) else ""
    if not development._team(desk) or not desk.team_home:
        return _page(title + _hold("비공개 팀 연구 환경에서만 확인할 수 있습니다."), theme)
    try:
        if (not isinstance(params, dict) or params.keys() - {"idea_id", "version", "theme"}
                or theme not in ("", "light", "dark")):
            raise ValueError
        key = product_ideas._text(params.get("idea_id", ""), 96, optional=True)
        version = str(params.get("version", ""))
        if not key or _CANDIDATE.fullmatch(key.upper()):
            if version:
                return _page(title + _hold("제안 버전을 비우거나 저장한 아이디어 ID를 선택하세요."), theme)
            body = _candidates(desk, key.upper())
        else:
            if version and not re.fullmatch("[1-9][0-9]{0,8}", version):
                raise ValueError
            body = _proposal(desk, key, version)
    except _ERRORS:
        body = _hold("테마 번호, 조사 후보 번호 또는 아이디어 ID와 제안 버전을 확인하세요.")
    return _page(title + body, theme)
