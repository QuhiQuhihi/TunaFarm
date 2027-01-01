"""Local case, resource and decision history. All writes are insert-only."""
import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from .adapters import openbb_note, trading_r1_ref
from .analysis import identity, instant, required


def _connect(path):
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE IF NOT EXISTS records (
        id TEXT PRIMARY KEY, kind TEXT NOT NULL, case_id TEXT, owner TEXT NOT NULL,
        recorded_at TEXT NOT NULL, payload TEXT NOT NULL,
        turn TEXT UNIQUE, response TEXT UNIQUE)""")
    return db


@contextmanager
def transaction(path):
    """Group related run and note inserts atomically, including an outer case import."""
    if isinstance(path, sqlite3.Connection):
        if not path.in_transaction:
            raise ValueError("An existing journal connection requires a transaction")
        yield path
        return
    with closing(_connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        yield db


def _get(db, key, *kinds):
    row = db.execute("SELECT payload FROM records WHERE id=?", (identity(key),)).fetchone()
    if not row or (item := json.loads(row[0]))["kind"] not in kinds:
        raise ValueError(f"missing {kinds} record {key}")
    return item


def _insert(db, record):
    payload = json.dumps(record, sort_keys=True, ensure_ascii=False, allow_nan=False)
    previous = db.execute("SELECT payload FROM records WHERE id=?", (record["id"],)).fetchone()
    if previous:
        if previous[0] == payload:
            return False
        raise ValueError("record ID already in use. Assign a new ID for the revision")
    try:
        db.execute("INSERT INTO records VALUES(?,?,?,?,?,?,?,?)",
                   (record["id"], record["kind"], record.get("case_id"), record["owner"],
                    datetime.now(UTC).isoformat(), payload, record.get("turn_id"),
                    record.get("response_id")))
    except sqlite3.IntegrityError as exc:
        raise ValueError("turn or response is already recorded") from exc
    return True


def source_refs(result):
    ctx = result["context"]
    sources = {ctx["input_ref"]}
    sources.update(item["source_ref"] for item in ctx.get("evidence", []))
    for key in ("portfolio", "etf", "tracking", "attribution"):
        if key in result:
            sources.add(result[key]["source_ref"])
    for item in result.get("index", {}).get("sources", {}).values():
        sources.add(item["ref"])
    for row in result.get("market", {}).get("rows", []):
        sources.update(row[k]["source_ref"] for k in ("baseline", "current") if row[k])
    return sorted(sources)


def register_run(path, result, *, persist=None):
    """Index a report by its run ID. Keep positions, fills and model messages out of the catalog."""
    ctx = result["context"]
    info = {k: ctx[k] for k in ("owner", "reviewer", "fund_id", "benchmark_id", "data_kind",
                               "phase", "strategy", "as_of", "announcement_at", "effective_at", "currency")
            if k in ctx}
    record = {
        "kind": "run", "id": result["run_id"], "case_id": result["case_id"], **info,
        "input_sha256": result["input_sha256"], "version": result["version"],
        "source_refs": source_refs(result), "failed_sections": sorted(result["checks_failed"]),
        "warning_count": len(result["warnings"]),
    }
    with transaction(path) as db:
        prior = db.execute("SELECT payload FROM records WHERE case_id=? AND kind='run' LIMIT 1",
                           (result["case_id"],)).fetchone()
        if prior:
            previous = json.loads(prior[0])
            if any(previous[k] != info[k] for k in ("fund_id", "benchmark_id", "data_kind", "currency")):
                raise ValueError("case identity changed")
            if previous.get("strategy", "passive") != info["strategy"]:
                raise ValueError("case strategy changed")
            if ("effective_at" in previous) != ("effective_at" in info):
                raise ValueError("use a separate case for a dated event")
            if "effective_at" in info and instant(previous["effective_at"]) != instant(info["effective_at"]):
                raise ValueError("case identity changed")
        inserted = _insert(db, record)
        if persist:
            persist()
        return inserted


def _note(db, item):
    run = _get(db, item["run_id"], "run")
    item["case_id"] = run["case_id"]
    required(item, "finding hypothesis counterargument next_check")
    if item["origin"] == "openbb":
        required(item, "model prompt_version turn_id response_id")
    elif item["origin"] == "trading_r1":
        required(item, "r1_session r1_turn")
        if item.get("trading_r1", {}).get("session_id", item["r1_session"]) != item["r1_session"]:
            raise ValueError("Trading-R1 session mismatch")
    elif item["origin"] != "human":
        raise ValueError("expected human, openbb or trading_r1 origin")
    refs = item["source_refs"]
    if not isinstance(refs, list) or not refs or any(ref not in run["source_refs"] for ref in refs):
        raise ValueError("cite sources from this run")
    resources = item.get("resource_ids", [])
    if not isinstance(resources, list) or not all(isinstance(key, str) for key in resources):
        raise ValueError("resource_ids must be a list")
    for key in resources:
        _get(db, key, "resource")
    if "trading_r1" in item:
        ref = item["trading_r1"]
        item["trading_r1"] = trading_r1_ref(ref["session_id"], ref)


def record(path, entry):
    """Record a versioned resource, a draft note or an independent follow-up."""
    item = dict(entry)
    identity(item["id"])
    required(item, "kind owner")
    if "case_id" in item:
        raise ValueError("case_id is derived from the linked run or review target")
    allowed = {"kind", "id", "owner"}
    with transaction(path) as db:
        if item["kind"] == "resource":
            fields = "category title version location_ref scope"
            required(item, fields)
            allowed.update(fields.split())
            if item["category"] not in {"skill", "material", "template", "code"}:
                raise ValueError("unsupported resource category")
        elif item["kind"] == "note":
            allowed.update(("run_id", "case_id", "origin", "finding", "hypothesis", "counterargument",
                            "next_check", "source_refs", "resource_ids", "trading_r1"))
            if item["origin"] == "openbb":
                allowed.update(("model", "prompt_version", "turn_id", "response_id"))
            elif item["origin"] == "trading_r1":
                allowed.update(("r1_session", "r1_turn"))
            _note(db, item)
        elif item["kind"] == "review":
            allowed.update(("target_id", "outcome", "comment"))
            target = _get(db, item["target_id"], "resource", "note", "run")
            if "case_id" in target:
                allowed.add("case_id")
                item["case_id"] = target["case_id"]
            required(item, "comment")
            if item["owner"].strip().casefold() == target["owner"].strip().casefold():
                raise ValueError("choose an independent reviewer")
            if item["outcome"] not in ("checked", "revise", "unresolved", "retired"):
                raise ValueError("unsupported review outcome")
        else:
            raise ValueError("expected a resource, note or review")
        if item.keys() - allowed:
            raise ValueError("unexpected record fields")
        return _insert(db, item)


def record_openbb(path, *, request, response, run_id, note_id, owner, prompt_version,
                  turn_id, resource_ids=(), trading_r1=None):
    """Call once on the final structured response in a trusted OpenBB agent backend."""
    draft = openbb_note(request, response=response, model=response["model"],
                        prompt_version=prompt_version, turn_id=turn_id)
    item = {"kind": "note", "id": note_id, "run_id": run_id, "owner": owner,
            "resource_ids": list(resource_ids), **draft}
    if trading_r1 is not None:
        item["trading_r1"] = trading_r1
    return record(path, item)


def records(path, *, kind=None, case_id=None, owner=None, fund_id=None, data_kind=None):
    filters = {k: v for k, v in (("kind", kind), ("case_id", case_id), ("owner", owner)) if v}
    conditions = [f"{k}=?" for k in filters]
    values = list(filters.values())
    # A case is locked to a single fund and data kind at registration. Joining
    # via the run keeps pre-existing notes and reviews queryable without migration.
    if fund_id is not None or data_kind is not None:
        scope = ["kind='run'"]
        for field, value in (("fund_id", fund_id), ("data_kind", data_kind)):
            if value is not None:
                scope.append(f"json_extract(payload, '$.{field}')=?")
                values.append(value)
        conditions.append("case_id IN (SELECT case_id FROM records WHERE " + " AND ".join(scope) + ")")
    query = "SELECT recorded_at, payload FROM records"
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        return [{"recorded_at": stamp, **json.loads(data)}
                for stamp, data in db.execute(query + " ORDER BY rowid", values)]


def timeline(path, fund_id, data_kind, *, owner=None, run_id=None):
    """Project the selected fund's journal, including runs from prior sessions."""
    rows = records(path, fund_id=fund_id, data_kind=data_kind)
    runs = {r["id"]: r for r in rows if r["kind"] == "run"}
    latest = {r["target_id"]: r for r in rows if r["kind"] == "review"}
    outcomes = {"checked": "확인", "revise": "수정 요청", "unresolved": "미해결", "retired": "사용 종료"}
    origins = {"human": "매니저", "openbb": "OpenBB 에이전트", "trading_r1": "Trading-R1"}
    result = []
    for note in reversed(rows):
        if note["kind"] != "note" or (owner and note["owner"] != owner):
            continue
        if run_id and note["run_id"] != run_id:
            continue
        run = runs[note["run_id"]]
        review = latest.get(note["id"])
        ref = note.get("trading_r1", {})
        trace = [note.get("r1_session", ref.get("session_id")), note.get("r1_turn"), ref.get("id")]
        result.append({
            **{key: note[key] for key in ("id", "case_id", "run_id", "recorded_at", "owner",
                                          "finding", "hypothesis", "counterargument", "next_check")},
            "origin": origins[note["origin"]], "as_of": run["as_of"], "fund_id": run["fund_id"],
            "source_refs": ", ".join(note["source_refs"]), "trading_r1": " / ".join(filter(None, trace)),
            "review": (f"{outcomes[review['outcome']]} · {review['owner']} · {review['comment']}"
                       if review else "검토 대기"),
        })
    return result
