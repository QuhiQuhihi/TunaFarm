"""Offline audit of the published team feed. Return only counts, dates and fixed codes."""

import math
import re
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from .analysis import instant
from .idea_inbox import _private_path
from .lab_log import encode
from .workspace import load

MESSAGES = {
    "archive_failed": "수집본과 보관 원장의 버전·무결성·접근 권한을 확인하세요.",
    "invalid_clock": "시간대가 있는 점검 시각과 유효한 갱신 주기를 지정하세요.",
    "release_unavailable": "전용 작업 폴더의 반영 버전과 보관본을 확인하세요.",
    "digest_mismatch": "보관본의 해시가 등록 버전과 다릅니다.",
    "future_release": "자료 생성 시각이 점검 시각보다 늦습니다.",
    "index_invalid": "조회용 DB의 구조, 무결성, 외래 키를 확인하세요.",
    "release_mismatch": "보관본과 조회용 DB의 버전 또는 갱신 기록이 다릅니다.",
    "release_changed": "점검 중 반영본이 바뀌었습니다. 갱신이 끝나면 다시 확인하세요.",
    "stale": "마지막 반영 시각이 허용한 갱신 주기를 넘겼습니다.",
    "source_issues": "확인에 실패했거나 일부만 수집한 원본이 있습니다.",
    "source_time": "갱신 주기를 넘겼거나 점검 시각을 확인할 수 없는 원본이 있습니다.",
    "refresh_unknown": "최근 수집 작업의 기록이나 시각을 확인하세요.",
    "refresh_pending": "최근 수집이 끝나지 않았습니다. 마지막 반영본을 표시합니다.",
    "refresh_failed": "최근 수집본을 반영하지 못했습니다. 마지막 반영본을 표시합니다.",
    "notion_review": "노션 원본을 다시 확인하거나 변경본을 검토하세요.",
    "coverage_gap": "후보 종목의 거래일별 관측이 빠졌거나 관측 기간이 없습니다.",
    "price_gap": "비교 ETF의 종가 또는 국내 기준가가 빠졌습니다.",
    "availability_missing": "최초 공개 시각을 확인할 수 없는 재무 항목은 시점 검증에서 제외하세요.",
    "duplicate_facts": "같은 제출본에 동일 항목이 반복됩니다. 중복 합산하지 마세요.",
    "ambiguous_facts": "같은 날의 복수 제출본에서 같은 항목을 확인했습니다.",
    "conflicting_facts": "같은 기간, 단위와 제출일의 재무 수치가 다릅니다.",
    "disclosure_date": "공시 기준일을 확인할 수 없는 바스켓은 날짜 비교에서 제외하세요.",
}

_ERRORS = (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError, sqlite3.Error)


def _file(root, relative):
    path = _private_path(root / relative)
    if path != root.parent.resolve() / root.name / relative:
        raise ValueError
    return path


def _blocked(code):
    return {"status": "blocked", "version": None, "issues": [code], "summary": {}}


def _counts(values, allowed):
    counts = dict.fromkeys((*allowed, "unknown"), 0)
    for value in values:
        counts[value if value in allowed else "unknown"] += 1
    return counts


def _sources(sources):
    if not isinstance(sources, dict):
        raise TypeError
    return _counts((s["status"] for s in sources.values()), ("ok", "partial", "failed", "withheld"))


def _refresh(root, view, generated, oldest, summary, issues):
    counts = summary["sources"] = _sources(view["sources"])
    if not counts["ok"] or counts["ok"] != sum(counts.values()):
        issues.append("source_issues")
    stale = invalid = 0
    for source in view["sources"].values():
        try:
            checked = instant(source["checked_at"])
            stale += checked < oldest
            invalid += checked > generated
        except (KeyError, ValueError):
            invalid += 1
    summary["source_times"] = {"stale": stale, "invalid": invalid}
    if stale or invalid:
        issues.append("source_time")
    summary["latest_run"] = None
    try:
        run = load(_file(root, "run.json").read_bytes())
        latest = _sources(run["sources"])
        summary["latest_run"] = latest
        if "finished" not in run:
            issues.append("refresh_pending")
        elif run["published"] is False:
            issues.append("refresh_failed")
        elif (run["published"] is not True or run["sources"] != view["sources"]
              or not instant(run["started"]) <= generated <= instant(run["finished"])):
            issues.append("refresh_unknown")
    except _ERRORS:
        issues.append("refresh_unknown")


def _ranges(db, sql, issues, issue):
    """Summarize observed rows only. Never infer a trading calendar or a missing zero."""
    result = {}
    for market, start, end, rows, missing, absent in db.execute(sql):
        if market not in ("KR", "US"):
            raise ValueError
        result[market] = {
            "first": date.fromisoformat(start).isoformat() if start is not None else None,
            "last": date.fromisoformat(end).isoformat() if end is not None else None,
            "rows": rows, "missing": missing, "without_rows": absent,
        }
    if not result or any(r["missing"] or r["without_rows"] for r in result.values()):
        issues.append(issue)
    return result


def _facts(db, generated, issues):
    # An acceptance time or a filing date cannot stand in for a public release time.
    total = missing = invalid = 0
    for stamp, count in db.execute("SELECT available_at, count(*) FROM fact GROUP BY available_at"):
        total += count
        if stamp is None or stamp == "":
            missing += count
        else:
            try:
                if instant(stamp) > generated or stamp.endswith("-00:00"):
                    invalid += count
            except (ValueError, OverflowError):
                invalid += count
    # Compare mapped metrics even when the original accounting concepts differ.
    # These groups can overlap and require review, not automatic deduplication.
    duplicates, ambiguous, conflicts = db.execute("""
        SELECT count(*) FILTER (WHERE n > filings), count(*) FILTER (WHERE filings > 1),
               count(*) FILTER (WHERE amounts > 1)
        FROM (
            SELECT count(*) n, count(DISTINCT accession) filings, count(DISTINCT value) amounts
            FROM fact
            GROUP BY symbol, issuer_id, period_kind, period_start, period_end, filed, metric, unit
            HAVING count(*) > 1
        )""").fetchone()
    if not total or missing or invalid:
        issues.append("availability_missing")
    if duplicates:
        issues.append("duplicate_facts")
    if ambiguous:
        issues.append("ambiguous_facts")
    if conflicts:
        issues.append("conflicting_facts")
    return {"rows": total, "with_available_at": total - missing - invalid,
            "missing_available_at": missing, "invalid_available_at": invalid,
            "duplicate_groups": duplicates, "ambiguous_groups": ambiguous, "conflicting_groups": conflicts}


def _index(db, version, view, generated, summary, issues):
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    if (db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
            or db.execute("PRAGMA foreign_key_check").fetchone()):
        raise ValueError
    rows = db.execute("SELECT dashboard_version, generated_at, refresh_status FROM provenance").fetchmany(2)
    if (len(rows) != 1 or rows[0][:2] != (version, view["updated_at"])
            or load(rows[0][2]) != view["sources"]):
        return False
    summary["markets"] = _ranges(db, """
        SELECT market, min(trade_date), max(trade_date), count(trade_date),
               sum(trade_date IS NOT NULL AND observed IS NOT 1), sum(trade_date IS NULL)
        FROM roster LEFT JOIN coverage USING(theme, symbol)
        WHERE role='candidate' GROUP BY market""", issues, "coverage_gap")
    summary["peers"] = _ranges(db, """
        SELECT market, min(trade_date), max(trade_date), count(trade_date),
               sum(trade_date IS NOT NULL AND (close IS NULL OR (market='KR' AND nav IS NULL))),
               sum(trade_date IS NULL)
        FROM peer LEFT JOIN price USING(symbol) GROUP BY market""", issues, "price_gap")
    summary["facts"] = _facts(db, generated, issues)
    dates = {"pcf": [], "holdings": []}
    for kind, basis, day in db.execute("SELECT kind, date_basis, as_of FROM disclosure"):
        try:
            date.fromisoformat(day)
        except (TypeError, ValueError):
            basis = "unknown"
        dates[kind].append(basis)
    counts = {kind: _counts(values, ("requested", "reported")) for kind, values in dates.items()}
    summary["disclosures"] = counts
    if any(not r["reported"] or r["requested"] or r["unknown"] for r in counts.values()):
        issues.append("disclosure_date")
    return True


def audit(workspace, *, now=None, max_age_hours=36):
    """Check the last published snapshot. Review flags apply only to the affected evidence."""
    try:
        if now is None:
            now = datetime.now(UTC)
        elif isinstance(now, str):
            now = instant(now)
        if (not isinstance(now, datetime) or now.utcoffset() is None
                or type(max_age_hours) not in (int, float) or not math.isfinite(max_age_hours)
                or max_age_hours < 0):
            return _blocked("invalid_clock")
        limit = timedelta(hours=max_age_hours)
    except _ERRORS:
        return _blocked("invalid_clock")

    error = "release_unavailable"
    try:
        root = Path(workspace) / "feeds"
        pointer = _file(root, "published.json")
        publication = load(pointer.read_bytes())
        version = publication["version"]
        if (publication != {"version": version} or not isinstance(version, str)
                or not re.fullmatch("[a-f0-9]{64}", version)):
            return _blocked(error)
        payload = _file(root, f"views/{version}.json").read_bytes()
        if sha256(payload).hexdigest() != version:
            return _blocked("digest_mismatch")
        view = load(payload)
        generated = instant(view["updated_at"]).astimezone(UTC)
        age = now - generated
        if age < timedelta():
            return _blocked("future_release")
        issues = ["stale"] if age > limit else []
        summary = {"generated_at": generated.isoformat(), "age_hours": age.total_seconds() / 3600,
                   "stale": age > limit}
        _refresh(root, view, generated, now - limit, summary, issues)
        cases = view["cases"]
        if not isinstance(cases, dict) or not cases:
            return _blocked(error)
        notion = _counts((case["notion"] for case in cases.values()),
                         ("unchanged", "local", "pending", "unverified"))
        summary["notion"] = notion
        if notion["unchanged"] != len(cases):
            issues.append("notion_review")

        error = "index_invalid"
        path = _file(root, "current.sqlite")
        # The collector publishes a closed SQLite file by replacement, never by in-place update.
        if any(path.with_name(path.name + suffix).exists() for suffix in ("-journal", "-wal")):
            return _blocked(error)
        before = path.stat()
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            if not _index(db, version, view, generated, summary, issues):
                return _blocked("release_mismatch")
        error = "release_changed"
        after = path.stat()
        if (before.st_ino != after.st_ino or before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns
                or load(pointer.read_bytes()) != publication):
            return _blocked(error)
        return {"status": "review" if issues else "ok", "version": version,
                "issues": issues, "summary": summary}
    except _ERRORS:
        return _blocked(error)


def _report(workspace, report):
    status = _file(Path(workspace) / "research_inputs", "quality.json")
    status.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = status.with_suffix("." + uuid4().hex + ".tmp")
    try:
        with tmp.open("x", encoding="utf-8") as stream:
            stream.write(encode(dict(report, checked_at=datetime.now(UTC).isoformat())))
        tmp.replace(status)
    finally:
        tmp.unlink(missing_ok=True)
    return report


def record_failure(workspace):
    """Record a failed refresh without replacing its last good release or masking the original error."""
    try:
        _report(workspace, _blocked("refresh_failed"))
    except _ERRORS:
        # run.json and the original exception are authoritative if even status storage fails.
        return False
    return True


def sync(workspace):
    """Archive a coherent release, including its unknowns. Never promote observations to signals."""
    from .feed_archive import capture

    report = audit(workspace)
    if report["version"]:
        try:
            report["archive"] = capture(workspace, report["version"])
        except _ERRORS:
            report = _blocked("archive_failed")
    return _report(workspace, report)
