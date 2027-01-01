"""Read retrospective evidence independently of the current market store. No HTTP on page load."""

from datetime import datetime, timedelta
from pathlib import Path

from .history_render import _details, _e, _section, _table
from .theme_feed_view import _link
from .theme_recovery import load_checked
from .theme_universe import read


def _list(case, initial):
    members = [m for m in case["roster"] if m["initial"] is initial]
    rows = []
    for m in members:
        p = m["filing"]
        link = (
            _link(p["url"], p["filed"]) + "<br><small>" + _e(p["form"]) + "</small>"
            if p
            else "확인 보류"
        )
        px = (
            f"{m['close']:,} {_e(m['currency'])}"
            if m["close"] is not None
            else _e(m["quote_note"])
        )
        rows.append(
            (
                f"{_e(m['name'])} <small>{_e(m['symbol'])}</small>",
                _e(m["stage"]),
                px,
                link,
                _e(m["evidence"]),
            )
        )
    label = "초기 후보로 확인" if initial else "신규 추가·초기 여부 미상·추가 검토"
    return _details(
        label + f" · {len(members)}개",
        "<p>시세는 발굴일 현지 종가입니다. 공시일을 누르면 발굴일 전까지 제출한 분기 실적 근거를 볼 수 있습니다.</p>"
        + _table(["기업", "단계", "현지 종가", "실적 공시", "기록 근거"], rows),
    )


def _content(item, doc):
    cohort = [m for m in item["roster"] if m["initial"]]
    count = sum(m["close"] is not None for m in cohort)
    verified = sum(bool(m["filing"]) for m in cohort)
    out = (
        f"<p><b>{_e(item['headline'])}</b>　·　최종 후보 {item['final_count']}개</p>"
        + f"<p>{_e(item['discovery'])} 발굴 · {_e(item['map_date'])} 기록　|　초기 명단 중 종가 {count}개 · 직전 공시 {verified}개 확인</p>"
        + '<p class="notice">'
        + _e(item["notes"][0])
        + " "
        + _e(item["notes"][1])
        + "</p>"
        + '<p class="caption">'
        + _e(item.get("next_check", ""))
        + "</p>"
    )
    out += _list(item, True) + _list(item, False)
    by_peer = []
    for peer in item["peers"]:
        date = peer["date"]
        if peer["basis"] == "requested":
            date += " · 요청일"
        by_peer.append(
            (
                _link(peer["url"], peer["name"])
                + " <small>"
                + _e(peer["code"])
                + "</small>",
                _e(date),
                _e(peer["filed"]) if peer["kind"] == "holdings" else "설정 바스켓",
                peer["count"],
                _e(peer["note"]),
            )
        )
    out += _details(
        "타사 공시로 대조한 시점 · " + str(len(by_peer)) + "건",
        "<p>미국은 발굴일 전 제출분만 포함하며 정정본을 분리합니다. 국내 설정 바스켓은 사후 대조용입니다. "
        "비교 상품의 편입 내역으로 팀 명단을 채우지 않았습니다.</p>"
        + _table(
            ["비교 상품", "보유 기준일·조회일", "제출일·자료", "주식 행", "확인 범위"],
            by_peer,
        ),
    )
    other = [
        (_e(p["date"]), _e(p["title"]), _e(" · ".join(p["names"])), _e(p["source"]))
        for p in item["related"]
    ]
    out += _details(
        "별도 연구와 확인 경로",
        _table(["기록일", "관련 자료", "언급 기업", "출처"], other)
        + "".join("<p>" + _e(line) + "</p>" for line in item["notes"][2:])
        + "<p>"
        + "　".join(_link(r["url"], r["title"]) for r in item["references"])
        + "</p>"
        + "<ol>"
        + "".join("<li>" + _e(s) + "</li>" for s in doc["steps"])
        + "</ol>",
    )
    return out


def render(desk, batch, case=None):
    if (
        getattr(desk, "personal", True)
        or not getattr(desk, "team_home", None)
        or (case and case["code"] not in ("T01", "T02"))
    ):
        return ""
    root = Path(desk.team_home).resolve() / "feeds" / "reconstruction"
    try:
        if not (root / "published.json").exists():
            return ""
        doc = load_checked(root, batch["id"])
        state = (
            read(root / "investigation.json")
            if (root / "investigation.json").exists()
            else {}
        )
        stamp = datetime.fromisoformat(doc["generated_at"])
        result = _section(
            "과거 종목군 복원",
            _e(stamp.strftime("%Y-%m-%d %H:%M KST")) + " · 사후 대조",
        )
        if state.get("state") == "failed" or datetime.now(
            stamp.tzinfo
        ) - stamp > timedelta(hours=36):
            result += '<p class="notice alert">새 자료 확인이 지연돼 마지막 조사 결과를 표시합니다.</p>'
        if doc["new_files"]:
            result += '<p class="notice alert">새 원본 후보를 발견했습니다. 발굴일과 버전을 대조하기 전까지 원안을 유지합니다.</p>'
        if case:
            return result + _content(doc["cases"][case["code"]], doc)
        return result + "".join(
            f"<p><b>{_e(key)}　{_e(item['title'])}</b>　{_e(item['headline'])}</p>"
            for key, item in doc["cases"].items()
        )
    except (ValueError, KeyError, TypeError, IndexError, OSError):
        return '<p class="notice alert">원안과 복원 기록이 일치하는지 확인할 수 없어 표시를 보류합니다.</p>'
