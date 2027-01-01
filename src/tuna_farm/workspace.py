"""Persist case reports and select runs for the desk connector."""
import json

from .analysis import analyze
from .journal import register_run, source_refs
from .report import render


def _unique(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("duplicate JSON field or security identifier")
    return result


def load(text):
    return json.loads(text, object_pairs_hook=_unique)


def save(path, text):
    if path.exists():
        if path.read_text(encoding="utf-8") != text:
            raise ValueError("output differs. Use a new ID or filename to preserve the prior report")
        return
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def calculate(data, out, db=None):
    result = analyze(data)
    folder = out / result["run_id"]
    note = render(result)

    def persist():
        folder.mkdir(parents=True, exist_ok=True)
        save(folder / "result.json", json.dumps(result, indent=2, allow_nan=False, ensure_ascii=False) + "\n")
        save(folder / "review.md", note)

    if db:
        out.mkdir(parents=True, exist_ok=True)
        register_run(db, result, persist=persist)
    else:
        persist()
    return result


class Desk:
    """Keep selected runs in memory. The journal supplies notes and reviews on demand."""

    def __init__(self, out, db):
        self.out = out
        self.db = db
        self.items = {}

    def add(self, data):
        result = calculate(data, self.out, self.db)
        item = {"result": result, "refs": source_refs(result)}
        self.items[result["run_id"]] = item
        return item
