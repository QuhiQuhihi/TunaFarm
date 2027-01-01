"""Join an ACE snapshot and dated replays without writing back to either source."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from . import journal
from .analysis import identity
from .fund_finos import _project
from .fund_monitor import _digest, read_run
from .rebalance import PHASES
from .rebalance_store import Registry

_IDENTITY = ("fund_id", "isin", "strategy", "benchmark_id", "currency")


def _monitor(snapshot, fund):
    """Journal the review and its references. Never put balances or fills in the catalog."""
    ticker = fund["fund_id"]
    case_id = identity(f"ACE-{ticker}")
    run_id = identity(f'{case_id}-{snapshot["run_id"]}')
    context = {key: fund[key] for key in (*_IDENTITY, "fund_name", "hedge_policy")}
    audit = fund["market_check"]["audit_id"]
    evidence = [{"role": "market", "source_ref": audit}, *fund["review"]["sources"]]
    for source in fund["sources"]:
        ref = f'{case_id}-{source["role"]}-{source["sha256"][:12]}'
        evidence.append({**source, "source_ref": identity(ref)})
    context.update(phase="monitor", data_kind="historical", as_of=snapshot["as_of"], input_ref=run_id,
                   owner="ace-monitor", reviewer="pending", mandate=fund.get("mandate"), evidence=evidence)
    warnings = list(fund["review"]["issues"])
    for key in ("missing_nav", "off_calendar", "mismatches", "unconfirmed_closes"):
        if fund["market_check"][key]:
            warnings.append(f'{key}: {len(fund["market_check"][key])}')
    return {"case_id": case_id, "run_id": run_id, "input_sha256": snapshot["sha256"],
            "version": snapshot["version"], "context": context, "review_status": "pending",
            "checks_failed": {}, "warnings": warnings}


def _bind(db, scope):
    """Keep public rehearsal and approved account journals permanently separate."""
    db.execute("CREATE TABLE IF NOT EXISTS research_scope (id INTEGER PRIMARY KEY CHECK(id=1), scope TEXT NOT NULL)")
    bound = db.execute("SELECT scope FROM research_scope").fetchone()
    if not bound:
        if db.execute("SELECT 1 FROM records LIMIT 1").fetchone():
            raise ValueError("Choose a dedicated decision journal")
        db.execute("INSERT INTO research_scope VALUES (1,?)", (scope,))
    elif bound != (scope,):
        raise ValueError("Use separate public and private decision journals")


def _copy_annotation(db, entry):
    """Preserve the original recording time even on first import and after restart."""
    item = dict(entry)
    stamp = item.pop("recorded_at")
    key = identity(item["id"])
    prior = db.execute("SELECT payload FROM records WHERE id=?", (key,)).fetchone()
    if prior:
        # Re-registering the same pilot in a new folder gives it a later ingest
        # timestamp. Keep the first record intact, including its original time.
        if json.loads(prior[0]) != item:
            raise ValueError("Conflicting source annotation")
        return
    db.execute("""INSERT INTO records(id,kind,case_id,owner,recorded_at,payload,turn,response)
                  VALUES (?,?,?,?,?,?,?,?)""",
               (key, item["kind"], item.get("case_id"), item["owner"], stamp,
                json.dumps(item, ensure_ascii=False, sort_keys=True, allow_nan=False),
                item.get("turn_id"), item.get("response_id")))


class ResearchSources:
    """Pin monitor and stage IDs for one connector lifetime. Read new annotations separately."""

    def __init__(self, funds, rebalance, *, local):
        self.funds = Path(funds).resolve()
        self.registry = Registry(rebalance, public_only=local)
        self.scope = "public" if local else "private"
        self.tickers = self.registry.tickers
        current = read_run(self.funds)
        self.default_fund = next(iter(current["funds"]))
        self._fund_scope = "public" if local else "accounts"
        if (current["scope"] != self._fund_scope
                or self.registry.scope != ("synthetic" if local else "historical")):
            raise ValueError("Use matching public simulations or a separate private review")
        # Private replays also cite the historical public event. Their actual monitor
        # comes from the approved account snapshot, never the public creation file.
        run_id = self.registry.evidence(self.tickers[0])["run_id"] if local else current["run_id"]
        snapshot = current if run_id == current["run_id"] else read_run(self.funds, run_id)
        self.snapshot_id = snapshot["run_id"]
        self._digest = snapshot["sha256"]
        self._events = {}
        self._stages = {}
        for ticker in self.tickers:
            data = self.registry._read(ticker)
            event, results = data["evidence"], data["results"]
            self._events[ticker] = event["evidence_sha256"]
            self._validate(ticker, snapshot, event)
            if data["case"]["case_id"] == "ACE-" + ticker:
                raise ValueError("Use separate case IDs for the ACE monitor and replay")
            phases = tuple(r["context"]["phase"] for r in results)
            if not phases or phases not in (("monitor",), PHASES[:len(phases)]):
                raise ValueError("Invalid stage sequence")
            self._stages[ticker] = {("proposal" if phase == "monitor" else phase): _digest(r)
                                    for phase, r in zip(phases, results, strict=True)}

    def _validate(self, ticker, snapshot, event):
        if (snapshot["scope"] != self._fund_scope or snapshot["sha256"] != self._digest
                or ticker not in snapshot["funds"] or snapshot["data_kind"] != "historical"):
            raise ValueError("Missing or changed ACE monitor")
        fund = snapshot["funds"][ticker]
        if (any(event[k] != fund[k] for k in _IDENTITY) or fund["fund_id"] != ticker
                or event["data_kind"] != "historical" or not event["retrospective_only"]
                or event["evidence_sha256"] != self._events[ticker]
                or event["evidence_sha256"] != _digest({k: v for k, v in event.items() if k != "evidence_sha256"})):
            raise ValueError("ACE and replay evidence differ")
        if self.scope == "public":
            if ("records_sha256" in fund or event["ace_sha256"] != snapshot["sha256"]
                    or event["run_id"] != snapshot["run_id"] or event["ace_as_of"] != snapshot["as_of"]
                    or event["market_audit"] != fund["market_check"]["audit_id"]
                    or event["snapshot_date"] != fund["snapshot_date"]):
                raise ValueError("Replay requires its original public snapshot")
        elif not fund.get("records_sha256"):
            raise ValueError("Selected private fund requires account records")

    def available(self, ticker):
        if ticker not in self._stages:
            raise ValueError("Select a registered fund")
        return ["monitor", *self._stages[ticker]]

    def fund_view(self, ticker, view, run_id=None):
        """Restrict even aggregate reads to mandates registered with this desk."""
        if ticker not in self._events or view not in ("summary", "positions", "nav"):
            raise ValueError("Select a registered fund and monitor view")
        if run_id and self.scope != "public":
            raise ValueError("Private reviews must use the registered snapshot")
        snapshot = read_run(self.funds, run_id or self.snapshot_id)
        if snapshot["scope"] != self._fund_scope or snapshot["data_kind"] != "historical":
            raise ValueError("Invalid monitor scope")
        selected = {}
        for key in self.tickers if view == "summary" else [ticker]:
            fund = snapshot["funds"].get(key)
            if not fund:
                if run_id and view == "summary":
                    continue
                raise ValueError("Fund missing from monitor")
            event = self.registry.evidence(key)
            if snapshot["run_id"] == self.snapshot_id:
                self._validate(key, snapshot, event)
            elif ("records_sha256" in fund or fund["fund_id"] != key
                  or any(fund[k] != event[k] for k in _IDENTITY)):
                raise ValueError("Different fund in comparison snapshot")
            selected[key] = fund
        if not selected:
            raise ValueError("No registered funds in this run")
        return _project({**snapshot, "funds": selected}, view, ticker)

    def context(self, ticker, stage):
        if stage not in self.available(ticker):
            raise ValueError("Stage unavailable for this fund")
        event = self.registry.evidence(ticker)
        snapshot = read_run(self.funds, self.snapshot_id)
        self._validate(ticker, snapshot, event)
        view = None
        if stage == "monitor":
            run = _monitor(snapshot, snapshot["funds"][ticker])
        else:
            view = self.registry.stage(ticker, "monitor" if stage == "proposal" else stage)
            run = view["result"]
            if (_digest(run) != self._stages[ticker][stage] or any(view[k] != event[k] for k in _IDENTITY)
                    or any(run["context"][k] != event[k] for k in _IDENTITY if k != "isin")
                    or run["context"]["data_kind"] != self.registry.scope):
                raise ValueError("Replay stage changed")
        return {"fund": _project(snapshot, "positions", ticker), "nav": _project(snapshot, "nav", ticker),
                "event": event, "view": view, "run": run, "refs": journal.source_refs(run)}

    def register(self, path):
        """Atomically append only this cohort's runs, annotations and cited resources."""
        path = Path(path).resolve()
        if path.is_relative_to(self.funds) or path.is_relative_to(self.registry.path.parent):
            raise ValueError("Keep the decision journal outside the source folders")
        # journal.transaction creates its table when opening a new file. Before
        # that step, rule out a different SQLite database, including hard links.
        if path.exists():
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as existing:
                tables = {r[0] for r in existing.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if "research_scope" not in tables and tables - {"records"}:
                    raise ValueError("Choose a dedicated decision journal")
        path.parent.mkdir(parents=True, exist_ok=True)
        with journal.transaction(path) as db:
            _bind(db, self.scope)
            for ticker in self.tickers:
                for stage in self.available(ticker):
                    context = self.context(ticker, stage)
                    journal.register_run(db, context["run"])
                last = context["view"]
                resources = {key for note in last["notes"] for key in note.get("resource_ids", [])}
                if resources:
                    for row in journal.records(self.registry.path, kind="resource"):
                        if row["id"] in resources:
                            _copy_annotation(db, row)
                            resources.remove(row["id"])
                    if resources:
                        raise ValueError("Missing cited resource")
                for entry in (*last["notes"], *last["reviews"]):
                    _copy_annotation(db, entry)
