"""Private, pinned research inputs. A capture never establishes publication time."""

import hashlib
import re
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from .idea_inbox import _private_path
from .lab_log import encode, now
from .workspace import load

_COLUMNS = {
    "roster": "theme,source_date,source_time,source_revision,source_url,role,symbol,"
              "identifier,listing_id,market,layer,company,issuer_id",
    "fact": "symbol,issuer_id,source,period_start,period_end,period_kind,filed,accepted_at,"
            "available_at,acquired_at,accession,metric,concept,value,unit,source_url,source_version,original_fields",
}
_STORE = "research_inputs/feeds.sqlite"


def _file(workspace, name):
    path = _private_path(Path(workspace) / name)
    if path != Path(workspace).resolve() / name:
        raise ValueError("연구 폴더 안의 원본 파일을 지정하세요.")
    return path


def _check_version(version):
    if not isinstance(version, str) or not re.fullmatch("[a-f0-9]{64}", version):
        raise ValueError("수집본 버전을 확인하세요.")


def _publication(workspace, version):
    if load(_file(workspace, "feeds/published.json").read_bytes()) != {"version": version}:
        raise ValueError("선택한 수집본이 현재 발행본과 다릅니다.")
    data = _file(workspace, f"feeds/views/{version}.json").read_bytes()
    if hashlib.sha256(data).hexdigest() != version:
        raise ValueError("수집본 원문이 발행 버전과 다릅니다.")
    return data


def _fingerprint(db, table, bundle=None):
    # The published view contains only selected observations. Pin the full row sets separately.
    cols = _COLUMNS[table]
    source = f"feed.{table}" if bundle is None else f"main.{table} WHERE bundle=?"
    rows = db.execute(f"SELECT {cols} FROM {source} ORDER BY {cols}", () if bundle is None else (bundle,))
    checksum, count = hashlib.sha256(), 0
    for row in rows:
        checksum.update(encode(tuple(row)).encode())
        count += 1
    return checksum.hexdigest(), count


def _copy(db, table):
    # Reuse unchanged releases without duplicating every financial statement on each refresh.
    cols = _COLUMNS[table]
    bundle, count = _fingerprint(db, table)
    db.execute(f"CREATE TABLE IF NOT EXISTS main.{table} (bundle TEXT NOT NULL,{cols})")
    lookup = "theme,symbol" if table == "roster" else "symbol,issuer_id,accession,metric"
    db.execute(f"CREATE INDEX IF NOT EXISTS main.{table}_lookup ON {table}(bundle,{lookup})")
    if db.execute(f"SELECT 1 FROM main.{table} WHERE bundle=? LIMIT 1", (bundle,)).fetchone():
        if _fingerprint(db, table, bundle) != (bundle, count):
            raise ValueError("보관한 연구 입력의 내용이 변경됐습니다.")
    else:
        db.execute(f"INSERT INTO main.{table} SELECT ?,{cols} FROM feed.{table}", (bundle,))
    return bundle, count


def capture(workspace, version):
    """Freeze a published roster and all fact rows in one transaction. Exact retries are idempotent."""
    _check_version(version)
    view = load(_publication(workspace, version))
    source = _file(workspace, "feeds/current.sqlite")
    before = source.stat()
    target = _file(workspace, _STORE)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(target.as_uri() + "?mode=rwc", uri=True, timeout=10)) as db, db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("ATTACH DATABASE ? AS feed", (source.as_uri() + "?mode=ro",))
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute("""SELECT dashboard_version,market_audit,market_snapshot,market_first_seen,
                             generated_at,refresh_status FROM feed.provenance""").fetchmany(2)
        if (len(rows) != 1 or rows[0][0] != version or rows[0][4] != view["updated_at"]
                or load(rows[0][5]) != view["sources"]):
            raise ValueError("조회용 DB와 수집본 버전이 다릅니다.")
        db.execute("""CREATE TABLE IF NOT EXISTS main.releases (
            version TEXT PRIMARY KEY, provenance TEXT NOT NULL, roster TEXT NOT NULL,
            fact TEXT NOT NULL, captured_at TEXT NOT NULL)""")
        roster, members = _copy(db, "roster")
        fact, facts = _copy(db, "fact")
        old = db.execute("SELECT provenance,roster,fact FROM main.releases WHERE version=?", (version,)).fetchone()
        content = (encode(rows[0]), roster, fact)
        if old is None:
            db.execute("INSERT INTO main.releases VALUES(?,?,?,?,?)", (version, *content, now()))
        elif old != content:
            raise ValueError("같은 수집본 버전에 다른 원본 자료가 있습니다.")
        _publication(workspace, version)
        after = source.stat()
        if (before.st_ino, before.st_mtime_ns, before.st_size) != (after.st_ino, after.st_mtime_ns, after.st_size):
            raise ValueError("조회용 DB가 변경됐습니다. 갱신 완료 후 다시 시도하세요.")
    return {"version": version, "members": members, "facts": facts}


class _Release:
    def __init__(self, db, roster, fact):
        self._db, self._roster, self._fact = db, roster, fact

    def members(self, theme):
        rows = self._db.execute(f"""SELECT {_COLUMNS['roster']} FROM roster
            WHERE bundle=? AND theme=? ORDER BY symbol""", (self._roster, theme))
        return [dict(row) for row in rows]

    def fact(self, symbol, issuer_id, accession, metric, source_version, period_start, period_end, unit):
        rows = self._db.execute(f"""SELECT {_COLUMNS['fact']} FROM fact WHERE bundle=? AND symbol=?
            AND issuer_id=? AND accession=? AND metric=? AND source_version=?
            AND period_start=? AND period_end=? AND unit=? LIMIT 2""",
            (self._fact, symbol, issuer_id, accession, metric, source_version, period_start, period_end, unit)
        ).fetchall()
        if len(rows) != 1:
            raise ValueError("조건에 맞는 공시 수치를 하나로 특정할 수 없습니다.")
        return dict(rows[0])

    def quarters(self, symbol, issuer_id, unit):
        rows = self._db.execute(f"""SELECT {_COLUMNS['fact']} FROM fact WHERE bundle=? AND symbol=?
            AND issuer_id=? AND unit=? AND period_kind='quarter'
            AND metric IN ('revenue','operating_income','net_income')""", (self._fact, symbol, issuer_id, unit))
        return [dict(row) for row in rows]


@contextmanager
def open_release(workspace, version):
    """Read one frozen release independently of later feed refreshes."""
    _check_version(version)
    path = _file(workspace, _STORE)
    if not path.is_file() or not path.stat().st_size:
        raise ValueError("먼저 수집본을 보관하세요.")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=10)) as db, db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        row = db.execute("SELECT roster,fact FROM releases WHERE version=?", (version,)).fetchone()
        if not row or any(_fingerprint(db, table, key)[0] != key for table, key in zip(_COLUMNS, row, strict=True)):
            raise ValueError("보관한 수집본 버전과 원본 자료를 확인하세요.")
        db.row_factory = sqlite3.Row
        yield _Release(db, *row)
