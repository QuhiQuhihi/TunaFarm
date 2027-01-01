"""One isolated review folder per cohort, with append-only revisions and ETF journal entries."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from . import finos_shortcut, journal
from .fund_monitor import DEFAULT_HOME as FUNDS
from .fund_monitor import PILOT_HOME, _digest, read_run
from .history import _run_id
from .rebalance import modeled_weights, replay
from .rebalance_demo import demo_case
from .rebalance_evidence import evidence
from .workspace import load, save

HOME = Path("runs/rebalance")
_DB = "rebalance.sqlite"


def _encode(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _decode(row):
    data = load(row[1])
    if _digest(data) != row[0]:
        raise ValueError("Rebalance record integrity check failed")
    return data


def _latest(db, ticker):
    row = db.execute("SELECT digest,payload FROM replays WHERE ticker=? ORDER BY rowid DESC LIMIT 1",
                     (ticker,)).fetchone()
    return _decode(row) if row else None


def register(home, public, cases, *, local):
    """Commit a whole cohort, preserving existing notes and the exact earlier input prefix."""
    cid = "synthetic" if local else "historical"
    if not cases or len({c["fund_id"] for c in cases}) != len(cases):
        raise ValueError("Supply one case per selected ACE ticker")
    if not local and Path(home).resolve().is_relative_to(HOME.resolve()):
        raise ValueError("Use a separate private review folder outside the public pilot")
    prepared = []
    for case in cases:
        ticker = case["fund_id"]
        base = public[ticker]
        if (case["data_kind"] != cid or ticker != base["fund_id"] or base["data_kind"] != "historical"
                or not base["retrospective_only"]):
            raise ValueError("Unexpected fund or input scope")
        results = replay(case, base)
        note = case.get("note")
        if "note" in case and (not isinstance(note, dict) or note.get("kind") != "note"
                               or note.get("run_id") != results[0]["run_id"]):
            raise ValueError("Attach the opening note only to the first run")
        prepared.append((ticker, {"evidence": base, "case": case, "results": results}))
    path = Path(home) / _DB
    path.parent.mkdir(parents=True, exist_ok=True)
    added = 0
    with journal.transaction(path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS replays (
            id TEXT PRIMARY KEY, ticker TEXT NOT NULL, scope TEXT NOT NULL, digest TEXT NOT NULL, payload TEXT NOT NULL)""")
        if db.execute("SELECT 1 FROM replays WHERE scope!=?", (cid,)).fetchone():
            raise ValueError("Keep public simulations and account runs isolated")
        for ticker, data in prepared:
            old = _latest(db, ticker)
            case = data["case"]
            if old:
                count = len(old["results"])
                prefix = {**case, "runs": case["runs"][:count]}
                if (old["evidence"] != data["evidence"] or old["case"] != prefix
                        or old["results"] != data["results"][:count]):
                    raise ValueError("Frozen case changed. Use a new folder for a different event or revision")
                if len(case["runs"]) == count:
                    continue
            for result in data["results"]:
                journal.register_run(db, result)
            if "note" in case:
                journal.record(db, case["note"])
            db.execute("INSERT INTO replays VALUES(?,?,?,?,?)",
                       (data["results"][-1]["run_id"], ticker, cid, _digest(data), _encode(data)))
            added += 1
    return added


class Registry:
    def __init__(self, home=HOME, *, public_only=False):
        self.path = Path(home).resolve() / _DB
        self.uri = self.path.as_uri() + "?mode=ro"
        with closing(sqlite3.connect(self.uri, uri=True)) as db:
            rows = db.execute("SELECT DISTINCT ticker,scope FROM replays ORDER BY rowid").fetchall()
        if not rows or len({scope for _, scope in rows}) != 1:
            raise ValueError("Missing or mixed replay scopes")
        self.scope = rows[0][1]
        if public_only and self.scope != "synthetic":
            raise ValueError("Private cases require a separate manager connection")
        self.tickers = [ticker for ticker, _ in rows]

    def _read(self, ticker):
        if ticker not in self.tickers:
            raise ValueError("Select a registered fund")
        with closing(sqlite3.connect(self.uri, uri=True)) as db:
            data = _latest(db, ticker)
        if (not data or data["case"]["data_kind"] != self.scope or data["case"]["fund_id"] != ticker
                or data["evidence"]["fund_id"] != ticker):
            raise ValueError("Rebalance scope changed")
        return data

    def evidence(self, ticker):
        return self._read(ticker)["evidence"]

    def first_stage(self, ticker):
        return self._read(ticker)["results"][0]["context"]["phase"]

    def stage(self, ticker, phase):
        data = self._read(ticker)
        case = data["case"]
        timeline = []
        for result in data["results"]:
            ctx = result["context"]
            timeline.append({"stage": ctx["phase"], "run_id": result["run_id"], "as_of": ctx["as_of"],
                             "index_target": result.get("index", {}).get("target"),
                             "turnover": result.get("index", {}).get("one_way_turnover")})
            if phase == ctx["phase"]:
                break
        else:
            raise ValueError("Stage unavailable")
        # Annotations are a separate retrospective view, never inputs to a frozen calculation.
        ids = {item["run_id"] for item in timeline}
        notes, reviews = [], []
        for item in journal.records(self.path, case_id=case["case_id"]):
            if item["kind"] == "note" and item["run_id"] in ids:
                notes.append(item)
                ids.add(item["id"])
            elif item["kind"] == "review" and item["target_id"] in ids:
                reviews.append(item)
        fields = ("case_id", "fund_id", "strategy", "isin", "benchmark_id", "currency", "data_kind", "question", "horizon")
        return {**{k: case[k] for k in fields}, "fund_name": data["evidence"]["fund_name"], "stage": phase,
                "run_id": result["run_id"], "timeline": timeline, "result": result, "notes": notes, "reviews": reviews,
                "modeled_weights": modeled_weights(result)}


def configure(commands):
    cmd = commands.add_parser("rebalance", help="review retrospective ACE notices and frozen rebalance runs")
    operations = cmd.add_subparsers(dest="operation", required=True)
    pilot = operations.add_parser("prepare", help="register historical disclosures and separate synthetic cases")
    source = pilot.add_mutually_exclusive_group(required=True)
    source.add_argument("--fetch", action="store_true")
    source.add_argument("--source", type=Path)
    pilot.add_argument("--funds", type=Path, default=FUNDS)
    pilot.add_argument("--run-id", help="pinned public ACE report")
    pilot.add_argument("--out", type=Path, default=HOME)
    private = operations.add_parser("import", help="import private historical cases into an isolated journal")
    private.add_argument("files", nargs="+", type=Path)
    private.add_argument("--pilot", type=Path, default=HOME)
    private.add_argument("--out", required=True, type=Path)
    finos_shortcut.configure(operations, PILOT_HOME / "rebalance", "evidence")


def command(args):
    if args.operation == "finos":
        return finos_shortcut.command(args)
    home = args.out.resolve()
    if args.operation == "prepare":
        run = read_run(args.funds, args.run_id)
        source = args.source or home / "captures" / _run_id()
        public = evidence(run, source, fetch=args.fetch)
        cases = [demo_case(f) for f in public.values()]
        added = register(home, public, cases, local=True)
        samples = home / "synthetic"
        samples.mkdir(exist_ok=True)
        for case in cases:
            save(samples / (case["fund_id"] + ".json"), json.dumps(case, indent=2, ensure_ascii=False) + "\n")
        print("ACE public observations only. All stage records use separate simulations.")
        print("Capture folder", source)
    else:
        if home.is_relative_to(args.pilot.resolve()):
            raise ValueError("Use a private output folder separate from the pilot")
        pilot = Registry(args.pilot, public_only=True)
        cases = [load(path.read_text(encoding="utf-8-sig")) for path in args.files]
        public = {case["fund_id"]: pilot.evidence(case["fund_id"]) for case in cases}
        added = register(home, public, cases, local=False)
    for case in cases:
        print(case["case_id"], len(case["runs"]), "stages through", case["runs"][-1]["context"]["phase"])
    print(added, "new case versions. Pending review.", home / _DB)
    return 0
