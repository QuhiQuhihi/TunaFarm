"""Append-only portfolio decisions on the workspace's registered journal runs."""
import json
from hashlib import sha256

from . import journal
from .analysis import identity, instant

REASONING = {
    "choice": "운용 판단 또는 보류 사유",
    "finding": "확인한 사실",
    "hypothesis": "판단 근거와 가설",
    "counterargument": "반대 근거",
    "next_check": "재검토 조건과 다음 확인 사항",
}
COMMENTS = {"review": "검토 근거", "outcome": "결과와 다음 검토에 반영할 점"}
_FIELDS = {
    "decision": {*REASONING, "source_refs", "resource_ids"},
    "review": {"target_id", "verdict", "comment"},
    "outcome": {"target_id", "comment", "source_refs"},
}
_FORM = {"fund_id", "run_id", "save_record", "action"}.union(*_FIELDS.values())
_KINDS = {"decision": "decision", "review": "decision_review", "outcome": "decision_outcome"}
_RUN_FIELDS = ("fund_id", "as_of", "phase", "strategy", "data_kind", "benchmark_id", "input_sha256", "version")


def _text(value, label="내용"):
    if not isinstance(value, str) or not value.strip() or len(value) > 4096 or "\0" in value:
        raise ValueError(f"‘{label}’ 항목에 1~4,096자로 입력하세요.")
    value.encode("utf-8")
    return value.strip()


def _refs(value):
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list) or len(value) > 128:
        raise ValueError("근거와 자료는 각각 128개까지 지정할 수 있습니다.")
    return sorted({_text(key) for key in value})


def _form(data, fund_id, run_id):
    if not isinstance(data, dict) or data.keys() - _FORM or data.get("save_record", True) is not True:
        raise ValueError("지원하지 않는 입력 항목입니다.")
    if data.get("fund_id", fund_id) != fund_id or data.get("run_id") != run_id:
        raise ValueError("선택한 ETF와 실행 ID를 확인하세요.")
    action = _text(data.get("action"))
    if action not in _FIELDS:
        raise ValueError("운용 판단, 독립 검토 또는 사후 결과를 선택하세요.")
    values = {k: v for k, v in data.items() if k not in ("action", "fund_id", "run_id", "save_record")
              and v is not None and v != [] and not (isinstance(v, str) and not v.strip())}
    if values.keys() - _FIELDS[action]:
        raise ValueError("선택한 기록 유형에 해당하는 항목만 작성하세요.")
    return action, values


def _reference(db, key, kind, message):
    try:
        return journal._get(db, key, kind)
    except json.JSONDecodeError:
        raise
    except ValueError:
        raise ValueError(message) from None


def _link(db, item, run, values):
    key = _text(values.get("target_id"), "원래 판단 ID")
    target = _reference(db, key, "decision", "판단 기록에서 d-로 시작하는 판단 ID를 복사해 입력하세요.")
    if target["case_id"] != run["case_id"]:
        raise ValueError("같은 사례의 운용 판단을 선택하세요.")
    earlier = journal._get(db, target["run_id"], "run")
    if earlier["fund_id"] != run["fund_id"] or instant(earlier["as_of"]) > instant(run["as_of"]):
        raise ValueError("선택한 시점 이후의 판단은 인용할 수 없습니다.")
    label = COMMENTS["review" if item["kind"] == "decision_review" else "outcome"]
    item.update(target_id=key, comment=_text(values.get("comment"), label))
    if item["kind"] == "decision_review":
        if item["owner"].casefold() == target["owner"].casefold():
            raise ValueError("판단을 기록한 운용역과 다른 담당자가 검토해야 합니다.")
        if values.get("verdict") not in ("checked", "revise", "unresolved"):
            raise ValueError("검토 결과를 선택하세요.")
        item["verdict"] = values["verdict"]


def submit(path, owner, data, *, fund_id, run_id):
    """Authenticate outside the form. Resolve every reference before the atomic insert."""
    identity(owner)
    identity(fund_id)
    identity(run_id)
    action, values = _form(data, fund_id, run_id)
    with journal.transaction(path) as db:
        run = journal._get(db, run_id, "run")
        if run["fund_id"] != fund_id or run["failed_sections"]:
            raise ValueError("선택한 ETF의 검증을 통과한 실행만 인용할 수 있습니다.")
        instant(run["as_of"])
        item = {"kind": _KINDS[action], "owner": owner, "case_id": run["case_id"], "run_id": run_id}
        if action != "review":
            refs = _refs(values.get("source_refs", []))
            if not refs or not set(refs).issubset(run["source_refs"]):
                raise ValueError("선택한 실행에 등록된 근거를 지정하세요.")
            item["source_refs"] = refs
        if action == "decision":
            item.update({field: _text(values.get(field), label) for field, label in REASONING.items()})
            # Pin the cited version, keeping private paths and other catalog fields out of the response.
            item["resources"] = []
            for key in _refs(values.get("resource_ids", [])):
                resource = _reference(db, key, "resource", "등록된 자료 ID를 입력하세요. 여러 개는 쉼표로 구분하세요.")
                item["resources"].append({k: resource[k] for k in ("id", "category", "title", "version")})
        else:
            _link(db, item, run, values)
        payload = json.dumps(item, sort_keys=True, ensure_ascii=False).encode()
        item["id"] = action[0] + "-" + sha256(payload).hexdigest()[:20]
        added = journal._insert(db, item)
    return {"id": item["id"], "added": added, "fund_id": fund_id, "run_id": run_id,
            "message": "새 기록을 저장했습니다." if added else "이미 저장된 기록입니다."}


def _matches(item, needle):
    if isinstance(item, dict):
        return any(_matches(v, needle) for v in item.values())
    if isinstance(item, list):
        return any(_matches(v, needle) for v in item)
    return isinstance(item, str) and needle in item.casefold()


def history(path, fund_id, *, run_id=None, owner=None, query=None, recorded_before=None):
    """Return decisions in insertion order. Run time and actual entry time are independent cutoffs."""
    rows = journal.records(path, fund_id=identity(fund_id))
    runs = {r["id"]: r for r in rows if r["kind"] == "run" and r["fund_id"] == fund_id}
    if run_id and identity(run_id) not in runs:
        raise ValueError("선택한 ETF에 등록된 실행 ID를 확인하세요.")
    selected = runs.get(run_id)
    cutoff = instant(selected["as_of"]) if selected else None
    recorded = instant(recorded_before) if recorded_before else None
    author = identity(owner).casefold() if owner else None
    needle = _text(query).casefold() if query else None

    decisions = {}
    for row in rows:
        if row["kind"] not in _KINDS.values():
            continue
        run = runs[row["run_id"]]
        if selected and (run["case_id"] != selected["case_id"] or instant(run["as_of"]) > cutoff):
            continue
        if recorded and instant(row["recorded_at"]) > recorded:
            continue
        entry = {**row, **{k: run[k] for k in _RUN_FIELDS if k in run}}
        if row["kind"] == "decision":
            if not author or author == row["owner"].casefold():
                decisions[row["id"]] = {**entry, "reviews": [], "outcomes": []}
        elif row["target_id"] in decisions:
            key = "reviews" if row["kind"] == "decision_review" else "outcomes"
            decisions[row["target_id"]][key].append(entry)
    # Search only visible records, so later comments cannot affect an earlier query.
    return [r for r in decisions.values() if not needle or _matches(r, needle)]
