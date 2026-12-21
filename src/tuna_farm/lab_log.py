"""Append-only local research events, kept separate from fund run identities."""
import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from .analysis import identity


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=False)


def digest(data):
    return sha256(encode(data).encode()).hexdigest()


def now():
    return datetime.now(UTC).isoformat()


@contextmanager
def _open(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=10)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS lab_events (
            seq INTEGER PRIMARY KEY, data_kind TEXT NOT NULL, experiment_id TEXT NOT NULL,
            event_key TEXT NOT NULL, actor TEXT NOT NULL, recorded_at TEXT NOT NULL,
            event TEXT NOT NULL, body TEXT NOT NULL,
            UNIQUE(data_kind, experiment_id, event_key))""")
        yield db


def history(path, kind, experiment_id=None):
    sql = """SELECT seq, experiment_id, actor, recorded_at, event, body FROM lab_events
             WHERE data_kind=?"""
    args = [kind]
    if experiment_id:
        sql += " AND experiment_id=?"
        args.append(identity(experiment_id))
    with _open(path) as db:
        return [{"seq": seq, "experiment_id": exp, "actor": actor, "recorded_at": stamp,
                 "event": event, **json.loads(body)}
                for seq, exp, actor, stamp, event, body in db.execute(sql + " ORDER BY seq", args)]


def append(path, kind, exp, actor, events, *, expected=None, family_seq=None):
    """Compare and append a batch. Exact retries leave the original UTC clock intact."""
    identity(exp)
    identity(actor)
    if kind not in ("synthetic", "historical", "live"):
        raise ValueError("자료 구분 오류")
    with _open(path) as db, db:
        db.execute("BEGIN IMMEDIATE")
        target = (kind, exp)
        inserts = []
        for key, event, body in events:
            if event == "registered":
                idea = body["idea"]
                conflict = db.execute("""SELECT 1 FROM lab_events WHERE data_kind=? AND event='registered'
                    AND json_extract(body,'$.idea.idea_id')=? AND json_extract(body,'$.idea.family_id')<>?
                    LIMIT 1""", (kind, idea["idea_id"], idea["family_id"])).fetchone()
                if conflict:
                    raise ValueError("동일 아이디어의 비교군을 변경할 수 없습니다.")
            old = db.execute("""SELECT actor,event,body FROM lab_events
                                WHERE data_kind=? AND experiment_id=? AND event_key=?""",
                             (*target, key)).fetchone()
            payload = actor, event, encode(body)
            if old is None:
                inserts.append((*target, key, actor, now(), event, payload[2]))
            elif old != payload:
                raise ValueError("같은 ID에 다른 기록이 있습니다. 새 ID로 등록하세요.")
        if not inserts:
            return False
        if expected is not None:
            last = db.execute("""SELECT max(seq) FROM lab_events
                                 WHERE data_kind=? AND experiment_id=?""", target).fetchone()[0]
            if last != expected:
                raise ValueError("기록이 변경되었습니다. 최신 실험을 확인하세요.")
        if family_seq is not None:
            # Decisions must see every completed or interrupted run that was visible at selection.
            last = db.execute("SELECT max(seq) FROM lab_events WHERE data_kind=?", (kind,)).fetchone()[0]
            if last != family_seq:
                raise ValueError("비교군이 변경되었습니다. 다시 확인하세요.")
        db.executemany("""INSERT INTO lab_events
            (data_kind,experiment_id,event_key,actor,recorded_at,event,body)
            VALUES (?,?,?,?,?,?,?)""", inserts)
        return True
