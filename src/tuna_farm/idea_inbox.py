"""Private, offline Notion research intake. Only a separate analyst action links a draft.

ingest(db, {"captured_at": <ISO instant>, "records": [task, theme, ...]})
accepts a partial snapshot. An absent record never means deletion or rejection.
Tasks require 작업유형. A theme requires its parent task in the same snapshot.
Both carry source_id, kind, title, url, edited_at and optional status, date,
summary and next. No Notion token, account or network connection is used.
"""

import json
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, date
from pathlib import Path
from urllib.parse import urlsplit

from .analysis import identity, instant
from .lab_log import digest, encode, now
from .workspace import load

_LIMITS = {"title": 512, "url": 2048, "status": 128, "date": 10, "summary": 8192, "next": 2048}
_FIELDS = {"kind", "source_id", "parent_id", "작업유형", "edited_at", *_LIMITS}
_HOSTS = {"notion.so", "www.notion.so", "notion.com", "app.notion.com", "www.notion.com"}
_MAX_BYTES = 32 * 1024 * 1024
_CURRENT = """
    WITH latest AS (
        SELECT v.* FROM source_versions v
        WHERE v.edited_at=(SELECT max(edited_at) FROM source_versions WHERE source_id=v.source_id)
    )
    SELECT s.* FROM latest s WHERE s.payload IS NOT NULL AND
    (s.kind='task' OR EXISTS (
        SELECT 1 FROM latest p WHERE p.source_id=s.parent_id AND p.kind='task' AND p.payload IS NOT NULL
    ))
"""


def _private_path(path):
    path = Path(path)
    if str(path).startswith(("\\\\", "//")):
        raise ValueError("전용 로컬 파일을 지정하세요.")
    path = path.resolve()
    if any((p / ".git").exists() for p in path.parents):
        raise ValueError("팀 연구 자료는 Git 작업 폴더 밖에 보관하세요.")
    if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError("전용 로컬 파일을 지정하세요.")
    return path


@contextmanager
def _open(path, *, write=False):
    path = _private_path(path)
    if not write and not path.exists():
        yield None
        return
    if write:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = path.as_uri() + ("?mode=rwc" if write else "?mode=ro")
    with closing(sqlite3.connect(target, uri=True, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        if write:
            db.execute("BEGIN IMMEDIATE")
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not tables and write:
            db.execute("""CREATE TABLE source_versions (
                source_id TEXT NOT NULL, edited_at TEXT NOT NULL, captured_at TEXT NOT NULL,
                kind TEXT NOT NULL, parent_id TEXT NOT NULL, version TEXT NOT NULL, payload TEXT,
                PRIMARY KEY(source_id, edited_at), UNIQUE(source_id, version))""")
            db.execute("""CREATE TABLE source_links (
                idea_id TEXT NOT NULL, revision INTEGER NOT NULL, source_id TEXT NOT NULL,
                version TEXT NOT NULL, linked_at TEXT NOT NULL,
                PRIMARY KEY(idea_id, revision, source_id, version),
                FOREIGN KEY(source_id, version) REFERENCES source_versions(source_id, version))""")
        elif tables != {"source_versions", "source_links"}:
            raise ValueError("아이디어 원본 전용 저장소를 지정하세요.")
        yield db


def _stamp(value):
    try:
        if not isinstance(value, str) or value.endswith("-00:00"):
            raise ValueError
        return instant(value).astimezone(UTC).isoformat(timespec="microseconds")
    except (ValueError, OverflowError):
        raise ValueError("시간대를 포함한 원본 수정 시각과 확인 시각이 필요합니다.") from None


def _metadata(row):
    if row.keys() - _FIELDS:
        raise ValueError("허용된 노션 연구 항목만 가져오세요.")
    data = {}
    for name, limit in _LIMITS.items():
        value = row.get(name)
        if value is None:
            value = ""
        if not isinstance(value, str) or len(value) > limit or "\x00" in value:
            raise ValueError(f"노션 원본의 {name} 형식과 길이를 확인하세요.")
        value.encode("utf-8")
        data[name] = value
    if not data["title"].strip():
        raise ValueError("원본 제목이 비어 있습니다.")
    if data["date"]:
        try:
            if date.fromisoformat(data["date"]).isoformat() != data["date"]:
                raise ValueError
        except ValueError:
            raise ValueError("기준일은 YYYY-MM-DD 형식으로 입력하세요.") from None
    url = data["url"]
    parts = urlsplit(url)
    if (parts.scheme != "https" or parts.netloc.lower() not in _HOSTS or not parts.path.strip("/")
            or "\\" in url or any(c.isspace() or not c.isprintable() for c in url)):
        raise ValueError("노션 원본의 HTTPS 주소를 확인하세요.")
    return data


def _records(snapshot):
    if (not isinstance(snapshot, dict) or snapshot.keys() != {"captured_at", "records"}
            or not isinstance(snapshot["records"], list) or len(snapshot["records"]) > 10_000):
        raise ValueError("노션 연구 목록 형식을 확인하세요. 한 번에 10,000건까지 가져올 수 있습니다.")
    captured = _stamp(snapshot["captured_at"])
    tasks = {}
    for row in snapshot["records"]:
        if not isinstance(row, dict) or row.get("kind") not in ("task", "theme"):
            raise ValueError("원본 구분을 확인하세요.")
        key = identity(row.get("source_id"))
        if row["kind"] == "task":
            category = row.get("작업유형")
            if not isinstance(category, str) or not category.strip() or row.get("parent_id"):
                raise ValueError("노션 작업유형과 상위 작업을 확인하세요.")
            if key in tasks and tasks[key] != category:
                raise ValueError("작업유형이 서로 다릅니다.")
            tasks[key] = category
    for row in snapshot["records"]:
        key, kind = row["source_id"], row["kind"]
        parent = identity(row.get("parent_id")) if kind == "theme" else ""
        if parent and (key in tasks or parent not in tasks):
            raise ValueError("테마와 상위 작업을 같은 목록에서 확인하세요.")
        if tasks[parent or key] != "리서치" or row.get("작업유형", "리서치") != "리서치":
            # A parent that leaves the queue hides its children through the current-view join.
            excluded_parent = parent if parent and tasks[parent] != "리서치" else ""
            yield key, kind, excluded_parent, row.get("edited_at"), captured, None
            continue
        yield key, kind, parent, row.get("edited_at"), captured, _metadata(row)


def ingest(path, snapshot):
    """Atomically add immutable versions. Retries retain the first capture time."""
    stats = {"added": 0, "unchanged": 0, "skipped": 0}
    with _open(path, write=True) as db:
        for key, kind, parent, modified, captured, data in _records(snapshot):
            prior = db.execute("""SELECT kind, parent_id FROM source_versions WHERE source_id=?
                                  ORDER BY edited_at DESC LIMIT 1""", (key,)).fetchone()
            if prior and prior["kind"] != kind:
                raise ValueError("원본의 작업과 테마 구분이 변경됐습니다.")
            if data is None:
                stats["skipped"] += 1
                if not prior or (parent and prior["parent_id"] == parent):
                    continue
                # Don't keep the identifier of an unrelated parent outside the research subset.
                parent = ""
            edited = _stamp(modified)
            if edited > captured:
                raise ValueError("원본 수정 시각이 자료 확인 시각보다 늦습니다.")
            version = digest([key, kind, parent, edited, data])
            old = db.execute("SELECT version FROM source_versions WHERE source_id=? AND edited_at=?",
                             (key, edited)).fetchone()
            if old:
                if old["version"] != version:
                    raise ValueError("같은 원본과 수정 시각에 서로 다른 내용이 있습니다.")
                stats["unchanged"] += int(data is not None)
                continue
            db.execute("INSERT INTO source_versions VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (key, edited, captured, kind, parent, version, encode(data) if data else None))
            stats["added"] += int(data is not None)
    return stats


def load_snapshot(path, json_path):
    """Read UTF-8 JSON without modifying the source file."""
    source = _private_path(json_path)
    with source.open("rb") as stream:
        raw = stream.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES:
        raise ValueError("노션 연구 목록은 32 MiB 이하여야 합니다.")
    return ingest(path, load(raw.decode("utf-8-sig")))


def _decode(row):
    result = dict(row)
    data = json.loads(result.pop("payload"))
    if result["version"] != digest([result[k] for k in ("source_id", "kind", "parent_id", "edited_at")] + [data]):
        raise ValueError("원본 버전을 확인할 수 없습니다.")
    return {**result, **data}


def read(path, query=""):
    """Latest research tasks and their themes, including completed tasks."""
    if not isinstance(query, str) or len(query) > 256:
        raise ValueError("검색어는 256자까지 입력하세요.")
    needle = query.strip().casefold()
    with _open(path) as db:
        if db is None:
            return []
        rows = (_decode(row) for row in db.execute(_CURRENT + " ORDER BY s.edited_at DESC, s.source_id"))
        return [row for row in rows if not needle or any(needle in row[k].casefold()
                for k in ("source_id", "parent_id", "title", "status", "summary", "next"))]


def _select(db, key, version):
    row = db.execute(_CURRENT + " AND s.source_id=?", (identity(key),)).fetchone() if db else None
    if row is None or (version is not None and version != row["version"]):
        raise ValueError("현재 리서치 목록에서 원본과 버전을 다시 선택하세요.")
    return _decode(row)


def select(path, source_id, version=None):
    with _open(path) as db:
        return _select(db, source_id, version)


def _revision(value):
    if type(value) is not int or not 1 <= value <= 2**63 - 1:
        raise ValueError("아이디어 버전을 확인하세요.")
    return value


def link(path, source_id, version, idea_id, revision):
    """Link the verified draft revision returned by the caller, never a mutable latest pointer."""
    if not isinstance(version, str) or not re.fullmatch("[0-9a-f]{64}", version):
        raise ValueError("인용할 원본 버전을 확인하세요.")
    values = identity(idea_id), _revision(revision), identity(source_id), version
    with _open(path, write=True) as db:
        if db.execute("""SELECT 1 FROM source_links
                         WHERE idea_id=? AND revision=? AND source_id=? AND version=?""", values).fetchone():
            return False
        _select(db, source_id, version)
        db.execute("INSERT INTO source_links VALUES (?, ?, ?, ?, ?)", (*values, now()))
    return True


def links(path, idea_id, revision=None):
    """Read the exact versions cited when the analyst linked each draft."""
    args = [identity(idea_id)]
    sql = """SELECT s.*, l.idea_id, l.revision, l.linked_at FROM source_links l
             JOIN source_versions s USING(source_id, version) WHERE l.idea_id=?"""
    if revision is not None:
        sql += " AND l.revision=?"
        args.append(_revision(revision))
    with _open(path) as db:
        return [] if db is None else [_decode(row) for row in db.execute(sql + " ORDER BY l.rowid", args)]
