"""Managed ETF views. Only an explicit team save freezes a report draft."""

from pathlib import Path

from . import (
    decisions,
    fund_render,
    issuer_render,
    issuer_research,
    lab_log,
    postlaunch_render,
    rebalance_render,
)
from .analysis import identity
from .display_names import display_name
from .fund_render import _bp, _pct
from .history_finos import _field
from .history_render import _details, _e, _line, _metrics, _n, _page, _section, _table
from .peer_study import WINDOWS


def _selection(desk, params, *extra):
    if (params.keys() - {"fund_id", "theme", *extra}
            or not all(isinstance(v, str) for v in params.values())
            or params.get("theme", "") not in ("", "light", "dark")
            or params.get("study_days", "60") not in {str(n) for n in WINDOWS}
            or len(params.get("issuer", "")) > 96):
        raise ValueError("Check the selected fund and view parameters")
    ticker = params.get("fund_id") or next(iter(desk.catalog), None)
    if ticker is not None and ticker not in desk.catalog:
        raise ValueError("Unknown fund")
    return ticker


def _empty(params):
    return _page('<div class="empty">등록된 출시 상품이 없습니다. 상품과 기준일을 먼저 확인하세요.</div>',
                 params.get("theme"))


def _question(fund):
    if fund["strategy"] == "passive":
        return "유효 지수와 다른 비중 중 표본 추출 근거로 설명되지 않는 부분은 어디인가요?"
    return "비교지수와 다른 비중을 뒷받침하는 가설과 반례는 무엇인가요? 운용역의 목표 비중은 따로 확인하세요."


def _checks(fund):
    issues = fund["review"]["issues"]
    out = fund_render._market_issues(fund["market_check"])
    if issues:
        out += '<div class="notice alert">' + "<br>".join(map(fund_render._issue, issues)) + "</div>"
    if fund["scope"] == "public":
        out += ('<p class="caption">공시 설정 바스켓은 실제 보유 장부와 다를 수 있습니다. '
                '운용 담당자가 기준일의 보유 내역과 현금, 유효 지수 파일을 대조해야 합니다.</p>')
    return out


def brief(desk, params):
    from . import research_render as rr
    from .research_desk import PHASES

    ticker = _selection(desk, params)
    if not ticker:
        return _empty(params)
    data = desk._data("evidence", {"fund_id": ticker, "stage": "monitor"})
    fund, event = data["fund"], data["event"]
    latest = fund["latest"]
    history = desk._data("history", {"fund_id": ticker})["decisions"]
    out = rr._header(data, "변경 브리핑")
    out += _section(_question(fund), _e(fund["benchmark_name"]))
    out += _metrics(
        ("좌당 NAV (원)", _n(latest["nav"]), _e(latest["date"]), "blue"),
        ("종가 괴리율", _bp(latest["premium_bps"]), "종가 ÷ NAV − 1", ""),
        ("독립 검토 대기", f'{sum(not d["reviews"] for d in history)}건', "전체 판단 · 조회 시점", "warn"),
        ("결과 미기록", f'{sum(not d["outcomes"] for d in history)}건', "전체 판단 · 조회 시점", ""))
    out += _checks(fund)
    open_items = []
    for item in reversed(history):
        if not item["reviews"]:
            reason = "독립 검토 대기"
        elif item["reviews"][-1]["verdict"] != "checked":
            reason = rr._VERDICTS[item["reviews"][-1]["verdict"]]
        elif not item["outcomes"]:
            reason = "결과 미기록"
        else:
            continue
        context = item["snapshot"]
        when = f'{rr._kind(context)} · {PHASES[context["stage"]]}<small>{rr._stamp(context["as_of"])}</small>'
        open_items.append((when, _e(item["owner"]), reason,
                           f'{_e(item["next_check"])}<small>{_e(item["id"])}</small>'))
    if open_items:
        out += _section("다시 확인할 판단", "전체 사례 · 최근 기록순")
        out += fund_render._preview(("단계와 분석 기준", "작성자", "상태", "다음 확인 사항"), open_items)
    windows = event["windows"] if event else []
    out += _section("공시 전후에 달라진 항목", "등록한 자료의 사후 비교")
    if windows:
        out += ('<p class="caption">양쪽에서 확인한 설정 바스켓 항목만 대조합니다. '
                '한쪽에 없는 항목은 비중을 0으로 가정하지 않습니다.</p>')
        for window in windows:
            out += rebalance_render._window(window)
    else:
        out += ('<div class="notice">대조할 공시 전후 자료가 없습니다. 변경 여부는 미확인입니다. '
                '사건이 없는 정기 점검은 상품 분석에서 진행하세요.</div>')
    out += _section("검토할 자료", "판단과 보고서에서 같은 단계 선택")
    stages = desk.catalog[ticker]["runs"]
    out += _table(("단계", "자료 구분", "실행 ID"), (
        (PHASES[stage], ("상품 점검" if stage == "monitor" else
                         "모의 사례" if fund["scope"] == "public" else "운용 자료"), _e(rid))
        for stage, rid in stages.items()))
    return _page(out, params.get("theme"))


def _mentions(desk, ticker, focus):
    """Text matches in this fund's journal are leads, not assigned issuer identities."""
    from . import research_render as rr

    words = {v.casefold() for v in (focus["name"], focus["code"]) if v and v != "—"}
    rows = []
    for row in desk._data("history", {"fund_id": ticker})["decisions"]:
        texts = [row[k] for k in decisions.REASONING]
        texts.extend(r["comment"] for r in row["reviews"] + row["outcomes"])
        if any(word in text.casefold() for text in texts for word in words):
            rows.append(row)
    out = _section("종목명이나 코드가 들어간 판단", f'선택한 ETF · 전체 단계 · {len(rows)}건')
    out += ('<p class="caption">문구가 일치하는 기록입니다. 종목과 기준일을 대조하세요. '
            '새 판단에는 종목명과 코드, 근거와 반론, 다음 확인 사항을 함께 남기세요.</p>')
    return out + "".join(rr._card(row) for row in reversed(rows))


def _common_baskets(desk, focus, day):
    """Only compare identical disclosed IDs from the same day in the registered public set."""
    rows = []
    unverified = 0
    for ticker in desk.catalog:
        try:
            fund = desk._select(ticker, "monitor")["fund"]
        except (ValueError, OSError):
            unverified += 1
            continue
        if fund["scope"] != "public" or fund["snapshot_date"] != day or fund["stale"]:
            unverified += 1
            continue
        matched = [r for r in fund["basket"] if r["security_id"] == focus["code"]]
        if len(matched) == 1:
            rows.append((fund_render._name(fund), _pct(matched[0]["weight"]), _e(fund["snapshot_date"])))
    return (_section("같은 종목이 공시된 상품", f"동일 기준일 · 설정 바스켓 · 자료 대조 보류 {unverified}건")
            + _table(("ETF", "공시 비중", "기준일"), rows)
            + '<p class="caption">표에 없는 ETF의 보유 여부는 알 수 없습니다.</p>')


def _issuer_list(fund, query):
    """Retain verified positions or disclosures if public issuer analytics are unavailable."""
    public = fund["scope"] == "public"
    items = fund["basket"] if public else fund["review"]["holdings"]
    title = "공시 설정 바스켓" if public else "보유 장부"
    rows = [{"name": display_name(r.get("name"), r["security_id"]), "code": r["security_id"],
             "identifier": None, "weight": r["weight" if public else "fund_weight"], "rank": None} for r in items]
    out = ('<div class="notice alert">이익 전망과 위험 기여도 산출 보류 · 기업별 추정치와 같은 기준일의 '
           '검증 시세를 확인하세요.</div>')
    if not rows:
        return out + '<div class="empty">종목을 확인할 보유 내역이 없습니다.</div>', None
    focus = issuer_research._match(rows, query)
    if focus:
        out += _section(_e(focus["name"]) + " · " + _e(focus["code"]), title + " " + _pct(focus["weight"]))
    else:
        out += '<div class="notice alert">종목을 하나로 특정할 수 없습니다. 이름이나 코드를 다시 확인하세요.</div>'
    out += _details(title, _table(("종목", "코드", "비중"), (
        (_e(r["name"]), _e(r["code"]), _pct(r["weight"])) for r in rows)), expanded=not focus)
    return out, focus


def issuer(desk, params):
    from . import research_render as rr

    ticker = _selection(desk, params, "study_days", "issuer")
    if not ticker:
        return _empty(params)
    fund = desk._select(ticker, "monitor")["fund"]
    out = fund_render._head(fund, _e(fund["fund_name"]),
                            f'종목 이슈 · {_e(ticker)} · {_e(fund["snapshot_date"])} · {fund_render._strategy(fund)}')
    out += _section(_question(fund))
    study = None
    if desk.with_study and fund["scope"] == "public":
        try:
            study = desk.issuers({**params, "fund_id": ticker})
        except (OSError, ValueError):
            # A missing price release must not hide the original basket.
            pass
    if study is None:
        body, focus = _issuer_list(fund, params.get("issuer", ""))
        out += body
    else:
        if (study["ticker"] != ticker or study["day"] != fund["snapshot_date"]
                or study["window"] != int(params.get("study_days", "60"))
                or study["focus"] != issuer_research._match(study["rows"], params.get("issuer", ""))):
            raise ValueError("Issuer study differs from the displayed selection")
        focus = study["focus"]
        out += issuer_render._STYLE + '<div class="issuers">' + issuer_render._focus(study)
        if study["warnings"]:
            out += '<div class="notice alert">' + "<br>".join(map(_e, study["warnings"])) + "</div>"
        out += _section(f'공시 비중 기준 · {study["window"]}거래일', _e(issuer_research.scope(study)))
        if focus:
            out += issuer_render._focus_details(focus)
            out += _line("분석 근거 ID", _e(study["ref"]))
        out += _details("분석 범위와 제외 비중", issuer_render._coverage(study))
        out += _details("전체 공시 항목", issuer_render._universe(study), expanded=not focus)
        out += _details("자료 출처와 계산 방법", issuer_render._method(study)) + "</div>"
    if fund["scope"] == "public":
        out += '<p class="caption">설정 바스켓 기준입니다. 실제 보유 내역과 다를 수 있습니다.</p>'
        if focus and focus.get("asset_type") in ("Stock", "DR", "Preferred"):
            out += _common_baskets(desk, focus, fund["snapshot_date"])
    if focus:
        out += _mentions(desk, ticker, focus)
    return _page(rr._CSS + out, params.get("theme"))


def postlaunch(desk, params):
    ticker = _selection(desk, params, "study_days")
    if not ticker:
        return _empty(params)
    fund = desk._select(ticker, "monitor")["fund"]
    if desk.with_study and fund["scope"] == "public":
        try:
            study = desk.postlaunch({**params, "fund_id": ticker})
        except (OSError, ValueError):
            study = None
        if study is not None:
            if (study["ticker"] != ticker or study["day"] != fund["snapshot_date"]
                    or study["window"] != int(params.get("study_days", "60"))):
                raise ValueError("Launch study differs from the displayed selection")
            return postlaunch_render.render(study, params.get("theme"), agent=False)
    out = fund_render._head(fund, _e(fund["fund_name"]),
                            f'출시 후 점검 · {_e(ticker)} · {_e(fund["snapshot_date"])}')
    out += _section("출시 가설과 실적 대조 보류", "검토 대기")
    out += ('<p>선택한 상품의 출시 전 자료와 관측값을 같은 기준으로 확인할 수 없습니다. '
            '상품 담당자가 상장 전 제안 원문과 최초 입수 시각, 지수 버전과 평가 기간을 확인해야 합니다.</p>'
            '<p>최초 설정액과 조건부 순자산 시나리오로 당시 수요 전망을 대신하지 않습니다.</p>')
    return _page(out, params.get("theme"))


def report_form():
    return {"paramName": "report_form", "type": "form", "label": "보고서 초안 저장",
            "description": "표시된 실행 ID를 복사하세요. 같은 내용은 이전 버전을 유지합니다.",
            "endpoint": "tuna-farm/desk/{fund_id}/{stage}/report",
            "inputParams": [_field("run_id", "실행 ID · 필수"),
                            {"paramName": "save_record", "type": "button", "value": True, "label": "초안 저장",
                             "description": "현재 근거와 검토 기록을 팀 보고서에 보존합니다."}]}


def _report_body(desk, ticker, stage):
    from . import research_render as rr

    selection = {"fund_id": ticker, "stage": stage}
    data = desk._data("followup", selection)
    evidence = desk._data("evidence", selection)
    if (data["summary"] != evidence["summary"] or data["summary"]["fund_id"] != ticker
            or data["summary"]["stage"] != stage):
        raise ValueError("Report evidence changed during review")
    summary, rows = data["summary"], data["decisions"]
    out = rr._header(data, "운용 검토 보고서 · 초안 · 검토 대기")
    out += _section(_e(data["question"] or _question(summary)))
    out += rr._figures(summary)
    if data["stage"] == "monitor":
        out += _checks(evidence["fund"])
        out += _details("보유 내역과 지수 대조", fund_render._positions(evidence["fund"], header=False))
        out += _details("NAV와 성과 대조", fund_render._nav(evidence["nav"], {"window": "60"}, header=False))
    else:
        checks = evidence["view"]["result"]["pending_checks"]
        if checks:
            out += '<div class="notice alert">추가 확인　' + " · ".join(map(_e, checks)) + "</div>"
        out += _details("단계별 계산과 원본 메모", rr._evidence(evidence))
    out += _details("선택한 사례와 실행 근거", rr._trace(summary, data["refs"]), expanded=True)
    out += _section("운용 판단과 후속 기록",
                    f'판단 {len(rows)}건 · 독립 검토 {sum(len(d["reviews"]) for d in rows)}건 · '
                    f'결과 {sum(len(d["outcomes"]) for d in rows)}건')
    if not rows:
        out += '<p class="empty">이 사례에서 해당 단계까지 기록한 판단이 없습니다.</p>'
    else:
        out += ('<p class="caption">해당 단계까지의 실행에 연결된 기록입니다. '
                '분석 기준 시각이 지난 뒤 작성한 의견은 각 기록 시각을 확인하세요.</p>')
        out += "".join(rr._card(row, expanded=True) for row in reversed(rows))
    return summary, out


def _report_path(desk):
    home = getattr(desk, "team_home", None)
    return Path(home) / "reports.sqlite" if home and desk.personal is False else None


def _versions(path, summary):
    if not path.is_file():
        return []
    rows = lab_log.history(path, summary["data_kind"], summary["run_id"])
    for row in rows:
        if (row["event"] != "report" or row["summary"] != summary
                or row["id"] != "report-" + lab_log.digest([summary, row["html"]])[:24]):
            raise ValueError("저장한 보고서와 등록 근거가 일치하지 않습니다.")
    return rows


def save_report(desk, owner, ticker, stage, data):
    """Freeze server-rendered evidence only. Never accept HTML or identities from a form."""
    path = _report_path(desk)
    if not path:
        raise ValueError("팀 작업공간에서만 보고서를 저장할 수 있습니다.")
    identity(owner)
    if (not isinstance(data, dict) or data.keys() != {"run_id", "save_record"} or data["save_record"] is not True
            or not data["run_id"] or data["run_id"] != desk.catalog.get(ticker, {}).get("runs", {}).get(stage)):
        raise ValueError("현재 ETF와 검토 단계의 실행 ID를 확인하세요.")
    summary, html = _report_body(desk, ticker, stage)
    if data["run_id"] != summary["run_id"]:
        raise ValueError("보고서 실행이 바뀌었습니다. 화면을 다시 확인하세요.")
    ref = "report-" + lab_log.digest([summary, html])[:24]
    prior = _versions(path, summary)
    added = False
    if not any(r["id"] == ref for r in prior):
        body = {"summary": summary, "id": ref, "html": html}
        added = lab_log.append(path, summary["data_kind"], summary["run_id"], owner, [(ref, "report", body)],
                               expected=prior[-1]["seq"] if prior else None)
    version = next(i for i, r in enumerate(_versions(path, summary), 1) if r["id"] == ref)
    action = "초안을 저장했습니다." if added else "같은 내용의 초안이 있습니다."
    return {"id": ref, "run_id": summary["run_id"], "version": version, "added": added,
            "message": f"{action}　{version}차 · {ref}"}


def report(desk, params):
    from . import research_render as rr

    ticker = _selection(desk, params, "stage")
    if not ticker:
        return _empty(params)
    summary, out = _report_body(desk, ticker, params.get("stage") or "monitor")
    path = _report_path(desk)
    if path:
        versions = _versions(path, summary)
        out += _section("저장한 보고서 초안", f"선택한 실행 · {len(versions)}건")
        out += (f'<p>실행 ID　<code class="ref-id">{_e(summary["run_id"])}</code></p>'
                '<p class="caption">실행 ID를 확인한 뒤 보고서 초안을 저장하세요. 저장 시점의 근거와 검토 상태가 남습니다.</p>')
        for number, row in reversed(list(enumerate(versions, 1))):
            out += _line(f'{number}차 보고서 ID', f'<code class="ref-id">{_e(row["id"])}</code>')
            out += _details(f'{number}차 초안 · {_e(row["actor"])} · {rr._stamp(row["recorded_at"])}', row["html"])
    return _page(rr._CSS + out, params.get("theme"))
