"""Recover missing SEC narrative blocks from the dated DartLab panel archive."""

from collections import defaultdict
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import us


def text_rows(folder, raw, accessions):
    import duckdb

    with NamedTemporaryFile(dir=folder, suffix=".parquet", delete_on_close=False) as tmp:
        tmp.write(raw)
        tmp.close()
        config = {"threads":1, "memory_limit":"320MB", "autoinstall_known_extensions":False,
                  "autoload_known_extensions":False}
        with duckdb.connect(":memory:", config=config) as db:
            return db.execute("""
                SELECT rceptNo, corp, chapter, blockOrder, sectionLeaf, contentRaw
                FROM read_parquet(?) WHERE leafType='text' AND rceptNo IN (SELECT unnest(?))
                ORDER BY rceptNo, blockOrder
            """, (tmp.name, list(accessions))).fetchall()


def merge(docs, rows):
    parts = defaultdict(list)
    last = {}
    failed = {}
    for acc, corp, form, order, title, text in rows:
        doc = docs[acc]
        if (corp != doc["symbol"] or form != doc["form"] or not doc.get("source_url")
                or not isinstance(order, int) or order <= last.get(acc,-1)):
            failed[acc] = "identity_or_sequence"
            continue
        last[acc] = order
        if not isinstance(text, str) or not text.strip():
            continue
        label = (title or form).strip() or form
        if not parts[acc] or parts[acc][-1]["title"] != label:
            parts[acc].append({"title":label,"text":text,"blocks":[order]})
        else:
            parts[acc][-1]["text"] += "\n" + text
            parts[acc][-1]["blocks"].append(order)
    for acc in docs:
        if not parts[acc]:
            failed.setdefault(acc,"missing_text")
    return {acc:s for acc,s in parts.items() if acc not in failed},failed


def run(feeds, folder):
    catalog = us.catalog(folder,"panel")
    added,failed = 0,{}
    for symbol, filings in us.targets(feeds).items():
        docs = {}
        for acc, doc in filings.items():
            if doc.get("form") not in ("10-K","10-Q","20-F"):
                continue
            path = folder/(acc+".json")
            if path.exists() and json.loads(path.read_bytes()).get("raw_kind")!="dartlab_panel":
                continue
            docs[acc] = doc
        if not docs:
            continue
        source, raw, link = us.capture(folder,catalog,symbol,"panel")
        sections, failures = merge(docs,text_rows(folder,raw,docs))
        failed.update(failures)
        for acc,items in sections.items():
            us.write_document(folder,docs[acc],source,items,raw_kind="dartlab_panel",
                              mirror_url=link, mirror_license="CC BY 4.0",
                              attribution="DartLab (eddmpython), EDGAR panel text blocks grouped by section. Tables excluded.")
            added += 1
    return {"matched":added,"unavailable":failed}


if __name__ == "__main__":
    home = Path(os.environ["LOCALAPPDATA"])/"Tuna Farm"
    print(run(home/"Research/workspace/feeds",home/"Filings/us"))
