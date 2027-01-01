"""Read-only FINOS health view for the private research feeds and frozen inputs."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from . import feed_archive, feed_quality
from .analysis import instant
from .history_render import _details, _line, _page, _section, _table, _tag
from .workspace import load

_KST = timezone(timedelta(hours=9))
_ERRORS = (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError, RuntimeError, sqlite3.Error)
_STATUS = {"ok": "ok", "review": "review", "blocked": "unresolved"}
_TITLE = "<h1>수집·보관 현황</h1>"


def _stamp(value):
    stamp = instant(value)
    if value.endswith("-00:00") or stamp > datetime.now(UTC):
        raise ValueError
    return stamp.astimezone(_KST).strftime("%Y-%m-%d %H:%M:%S KST")


def _version(value):
    feed_archive._check_version(value)
    return f"<code>{value[:12]}</code>"


def _notice(message):
    return f'<p class="notice alert" role="alert">{message}</p>'


def _last_check(home):
    """A status file records a past check. It cannot establish that a release still exists."""
    try:
        path = feed_quality._file(home / "research_inputs", "quality.json")
        if not path.exists():
            return _line("마지막 보관 점검", "기록 없음")
        if path.stat().st_size > 65536:
            raise ValueError
        record = load(path.read_bytes())
        status, codes, version = record["status"], record["issues"], record["version"]
        if (not isinstance(codes, list) or any(code not in feed_quality.MESSAGES for code in codes)
                or (status == "ok") != (not codes)):
            raise ValueError
        label = _tag(_STATUS[status])
        if status == "blocked":
            if version is not None:
                raise ValueError
            label += " · " + ("수집 실패" if "refresh_failed" in codes else "보관 보류")
        else:
            if record["archive"]["version"] != version:
                raise ValueError
            label += " · " + _version(version)
        text = _line("마지막 보관 점검", f'{label} · {_stamp(record["checked_at"])}')
        if status == "blocked":
            text += _notice("자료 담당자가 최근 수집 작업과 직전 반영본을 확인하세요."
                            if "refresh_failed" in codes else feed_quality.MESSAGES[codes[0]])
        return text
    except _ERRORS:
        return _notice("마지막 보관 점검 기록을 확인할 수 없습니다. 자료 담당자가 점검 이력을 확인하세요.")


def _last_capture(home):
    """A failed refresh replaces the quality report but leaves the previous release intact."""
    path = feed_archive._file(home, feed_archive._STORE)
    if not path.exists():
        return None

    def fingerprint():
        if any(path.with_name(path.name + suffix).exists() for suffix in ("-wal", "-journal")):
            raise ValueError
        info = path.stat()
        return info.st_ino, info.st_size, info.st_mtime_ns

    before = fingerprint()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA query_only=ON")
        rows = db.execute("""SELECT version, captured_at, roster, fact, provenance FROM releases
                             ORDER BY captured_at DESC LIMIT 2""").fetchall()
        if not rows:
            return None
        version, captured, roster, facts, provenance = rows[0]
        feed_archive._check_version(version)
        origin = load(provenance)
        if (not isinstance(origin, list) or len(origin) != 6 or origin[0] != version
                or instant(origin[4]) > instant(captured) or (len(rows) > 1 and rows[1][1] == captured)):
            raise ValueError
        counts = []
        for table, key in (("roster", roster), ("fact", facts)):
            digest, count = feed_archive._fingerprint(db, table, key)
            if digest != key:
                raise ValueError
            counts.append(count)
    if before != fingerprint():
        raise ValueError
    return version, _stamp(captured), counts


def _storage(home, current):
    text = _section("연구 입력 보관", "버전은 앞 12자리로 표시")
    text += _last_check(home)
    try:
        saved = _last_capture(home)
        if saved is None:
            return text + _notice("보관본이 없습니다. 자료 담당자가 수집본을 점검한 뒤 보관하세요.")
        version, captured, (members, facts) = saved
        text += _line("마지막 보관본", f"{_version(version)} · {captured}")
        text += _line("보관한 자료", f"종목 목록 {members:,}행 · 재무 항목 {facts:,}행")
        if not current:
            text += _notice("현재 수집본과 대조할 수 없습니다. 이전 보관본의 기준일을 확인하세요.")
        elif version != current:
            text += _notice("현재 반영본과 마지막 보관본의 버전이 다릅니다. 실험 전에 자료 담당자가 버전을 대조하세요.")
        else:
            text += '<p class="caption">현재 반영본과 마지막 보관본의 버전이 일치합니다.</p>'
        return text + _details("보관 버전 전체 보기", f'<code style="overflow-wrap:anywhere">{version}</code>')
    except _ERRORS:
        return text + _notice("보관본 확인 보류 · 자료 담당자가 보관 작업의 종료 여부와 원장 무결성을 확인하세요.")


def _observations(summary):
    rows = []
    for key, label in (("markets", "후보 종목"), ("peers", "비교 ETF")):
        for market, name in (("KR", "한국"), ("US", "미국")):
            r = summary[key].get(market)
            if r:
                rows.append([f"{name} {label}", r["first"] or "—", r["last"] or "—",
                             f'{r["rows"]:,}', f'{r["missing"]:,}', f'{r["without_rows"]:,}'])
    out = _section("거래일별 관측", "현지 거래일")
    out += _table(["대상", "시작일", "마지막 날", "전체 행", "누락 행", "기록 없는 종목"], rows)
    out += ('<p class="caption">후보 종목은 거래일별 관측 여부를 확인합니다. 비교 ETF는 종가와 국내 기준가의 '
            '누락을 셉니다. 기록 없는 종목은 전체 행에서 제외합니다.</p>')
    facts = summary["facts"]
    out += _section("공시 시점과 수치 대조")
    out += _line("재무 항목의 최초 공개 시각",
                 f'전체 {facts["rows"]:,}행 · 누락 {facts["missing_available_at"]:,}행 · '
                 f'시각 오류 {facts["invalid_available_at"]:,}행')
    out += _line("같은 기간·단위·제출일의 항목",
                 f'반복 {facts["duplicate_groups"]:,}묶음 · 복수 제출 {facts["ambiguous_groups"]:,}묶음 · '
                 f'수치 차이 {facts["conflicting_groups"]:,}묶음')
    out += '<p class="caption">항목별 집계는 겹칠 수 있습니다. 수치가 다르면 원문의 계정과 기간을 대조하세요.</p>'
    for key, label in (("pcf", "국내 설정 바스켓"), ("holdings", "해외 보유 공시")):
        r = summary["disclosures"][key]
        out += _line(label, f'보고일 {r["reported"]:,}건 · 요청일만 확인 {r["requested"]:,}건 · 미확인 {r["unknown"]:,}건')
    return out


def _current(report):
    status, issues, summary = report["status"], report["issues"], report["summary"]
    out = _section("현재 수집본 점검", _tag(_STATUS[status]))
    if status == "blocked":
        return out + _notice(feed_quality.MESSAGES[issues[0]] + " 자료 담당자가 확인할 때까지 조회를 보류합니다.")
    out += _line("마지막 반영", f'{_version(report["version"])} · {_stamp(summary["generated_at"])}')
    if "refresh_failed" in issues:
        out += _notice("최근 수집 실패 · 아래 집계는 직전 반영본 기준입니다.")
    if "stale" in issues:
        out += _notice("마지막 반영 후 36시간이 지났습니다. 자료 담당자가 다음 수집 일정을 확인하세요.")
    for key, label in (("latest_run", "최근 수집 작업"), ("sources", "반영본의 수집처")):
        counts = summary[key]
        if counts is not None:
            out += _line(label, f'정상 {counts["ok"]} · 일부 {counts["partial"]} · 실패 {counts["failed"]} · '
                         f'보류 {counts["withheld"]} · 미확인 {counts["unknown"]}')
    n = summary["notion"]
    out += _line("노션 시장 지도", f'변경 없음 {n["unchanged"]} · 보관본 사용 {n["local"]} · '
                 f'변경 검토 {n["pending"]} · 미확인 {n["unverified"] + n["unknown"]}')
    reasons = [feed_quality.MESSAGES[k] for k in issues if k not in ("refresh_failed", "stale")]
    if reasons:
        out += _details("자료 담당자가 확인할 항목", "<ul>" + "".join(f"<li>{s}</li>" for s in reasons) + "</ul>",
                        expanded=True)
    return out


def render(desk, params):
    if (not isinstance(params, dict) or params.keys() - {"theme"} or params.get("theme", "") not in ("", "dark", "light")
            or getattr(desk, "personal", False) or not getattr(desk, "team_home", None)):
        raise ValueError("팀 연구 연결과 화면 설정을 확인하세요.")
    theme = params.get("theme")
    try:
        home = Path(desk.team_home)
        if not home.is_absolute() or str(home).startswith(("\\\\", "//")) or home.resolve() != home:
            raise ValueError
        report = feed_quality.audit(home)
        out = _TITLE + _current(report) + _storage(home, report["version"])
        if report["version"]:
            out += _observations(report["summary"])
    except _ERRORS:
        out = _TITLE + _notice("조회 보류 · 자료 담당자가 팀 연구 폴더와 수집 기록을 확인하세요.")
    return _page(out + '<p class="caption">이 화면은 자료를 조회합니다. 수집과 보관은 별도로 실행됩니다.</p>', theme)
