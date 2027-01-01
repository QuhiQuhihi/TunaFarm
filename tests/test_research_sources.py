"""Integrated ACE monitor, replay and journal tests on temporary synthetic cohorts."""

import json
import sqlite3
from contextlib import closing
from copy import deepcopy
from unittest.mock import patch

from test_fund_monitor import _ACTIVE, _PASSIVE, MonitorFixture, _write

from tuna_farm import journal
from tuna_farm.fund_finos import FundConnector
from tuna_farm.fund_monitor import _digest
from tuna_farm.rebalance_demo import demo_case
from tuna_farm.rebalance_store import Registry, register
from tuna_farm.research_sources import ResearchSources


def _events(snapshot):
    result = {}
    for ticker, fund in snapshot["funds"].items():
        item = {k: fund[k] for k in ("fund_id", "isin", "fund_name", "strategy", "currency", "benchmark_id",
                                    "benchmark_name", "hedge_policy", "snapshot_date", "issuer_fund_id")}
        item.update(data_kind="historical", retrospective_only=True, windows=[], run_id=snapshot["run_id"],
                    ace_sha256=snapshot["sha256"], market_audit=fund["market_check"]["audit_id"],
                    ace_as_of=snapshot["as_of"])
        result[ticker] = {**item, "evidence_sha256": _digest(item)}
    return result


def _private_case(event):
    # Use the historical importer on entirely fictional data with a past cutoff.
    case = demo_case(event)
    case["runs"] = case["runs"][:1]
    case = json.loads(json.dumps(case).replace("2026-10-", "2020-10-"))
    case["data_kind"] = case["runs"][0]["context"]["data_kind"] = "historical"
    return case


class ResearchFixture(MonitorFixture):
    def setUp(self):
        super().setUp()
        self.rebalance = self.home.parent / "rebalance"
        self.path = self.home.parent / "research" / "decisions.sqlite"
        self.snapshot = self.build()
        self.public = _events(self.snapshot)
        self.cases = [demo_case(event) for event in self.public.values()]
        register(self.rebalance, self.public, self.cases, local=True)
        self.sources = ResearchSources(self.home, self.rebalance, local=True)

    def private(self, *, proposal=False):
        home = self.home.parent / "account"
        replay = self.home.parent / "historical"
        self.save_account(_ACTIVE)
        with patch.object(self, "home", home):
            self.build(records=self.records)
        case = _private_case(self.public[_ACTIVE])
        if proposal:
            case.pop("note")
            run, = case["runs"]
            run.pop("index")
            run["context"]["phase"] = "monitor"
            for key in ("announcement_at", "effective_at"):
                run["context"].pop(key)
        register(replay, self.public, [case], local=False)
        return home, replay


class ResearchSourceTests(ResearchFixture):
    def test_phase_and_monitor_views_match_sources_without_mixing_evidence(self):
        self.assertEqual(self.sources.scope, "public")
        self.assertEqual(self.sources.tickers, [_PASSIVE, _ACTIVE])
        monitor = FundConnector(self.home, public_only=True)
        registry = Registry(self.rebalance)
        for ticker in self.sources.tickers:
            self.assertEqual(self.sources.available(ticker),
                             ["monitor", "forecast", "announcement", "implementation", "post"])
            data = self.sources.context(ticker, "monitor")
            self.assertEqual(data["fund"], monitor.get("/tuna-farm/funds/positions", {"fund_id": ticker}))
            self.assertEqual(data["nav"], monitor.get("/tuna-farm/funds/nav", {"fund_id": ticker}))
            self.assertEqual(data["event"], self.public[ticker])
            self.assertIsNone(data["view"])
            self.assertEqual(data["run"]["context"]["phase"], "monitor")
            self.assertEqual(data["run"]["context"]["data_kind"], "historical")
            self.assertFalse(data["run"]["checks_failed"])
            self.assertTrue(data["run"]["warnings"])
            self.assertIsNone(data["fund"]["review"]["cash"])
            forecast = self.sources.context(ticker, "forecast")
            self.assertEqual(forecast["view"], registry.stage(ticker, "forecast"))
            self.assertEqual(forecast["refs"], journal.source_refs(forecast["run"]))
            self.assertNotEqual(forecast["run"]["case_id"], data["run"]["case_id"])
            self.assertTrue(set(forecast["refs"]).isdisjoint(data["refs"]))
            self.assertFalse({"tracking", "execution", "market"} & forecast["run"].keys())
            self.assertTrue(all("effective" not in ref for ref in forecast["refs"]))

    def test_read_only_source_and_exact_timestamps_on_idempotent_import(self):
        source = Registry(self.rebalance).path
        case = self.cases[0]
        resource = {"id": "brief-v2", "owner": "pm", "kind": "resource", "version": "v2", "scope": "pilot",
                    "category": "template", "title": "Rebalance checklist", "location_ref": "review-template"}
        journal.record(source, resource)
        journal.record(source, {**resource, "id": "unrelated-resource"})
        journal.record(source, {**case["note"], "id": "memo", "resource_ids": ["brief-v2"]})
        journal.record(source, {"id": "checked", "owner": "second", "kind": "review", "target_id": "memo",
                                "comment": "Review remains open", "outcome": "unresolved"})
        original = source.read_bytes()
        self.sources.register(self.path)
        before = journal.records(self.path)
        self.sources.register(self.path)
        self.assertEqual(journal.records(self.path), before)
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(len(journal.records(self.path, kind="run")), 10)
        imported = {r["id"]: r for r in before}
        self.assertNotIn("unrelated-resource", imported)
        for item in journal.records(source):
            if item["kind"] != "run" and item["id"] != "unrelated-resource":
                self.assertEqual(imported[item["id"]], item)
        for target in (source, self.home / "source.sqlite"):
            with self.assertRaises(ValueError):
                self.sources.register(target)

    def test_pinning_handles_failed_refresh_and_keeps_distinct_monitor_runs(self):
        first = self.sources.context(_ACTIVE, "monitor")
        self.sources.register(self.path)
        _write(self.home / "state.json", {"current": self.snapshot["run_id"], "last_attempt": "failed"})
        self.assertTrue(self.sources.context(_ACTIVE, "monitor")["fund"]["stale"])
        self.sources.register(self.path)
        latest = self.build()
        pinned = ResearchSources(self.home, self.rebalance, local=True).context(_ACTIVE, "monitor")
        self.assertTrue(pinned["fund"]["pinned"])
        self.assertEqual(pinned["run"], first["run"])
        second = self.home.parent / "next-replay"
        register(second, _events(latest), self.cases, local=True)
        refreshed = ResearchSources(self.home, second, local=True)
        refreshed.register(self.path)
        current = refreshed.context(_ACTIVE, "monitor")
        self.assertNotEqual(current["run"]["run_id"], first["run"]["run_id"])
        self.assertEqual(current["run"]["case_id"], first["run"]["case_id"])
        self.assertEqual(len(journal.records(self.path, case_id=first["run"]["case_id"])), 2)

    def test_private_monitor_and_partial_historical_replay_cannot_enter_public_journal(self):
        funds, rebalance = self.private()
        private = ResearchSources(funds, rebalance, local=False)
        self.assertEqual(private.scope, "private")
        self.assertEqual(private.tickers, [_ACTIVE])
        self.assertEqual(private.available(_ACTIVE), ["monitor", "forecast"])
        data = private.context(_ACTIVE, "monitor")
        self.assertEqual(data["fund"]["scope"], "accounts")
        self.assertEqual(data["fund"]["review"]["cash"], 1200)
        self.assertTrue({"book", "cash", "index"}.issubset(data["refs"]))
        self.assertNotIn("book", private.context(_ACTIVE, "forecast")["refs"])
        self.sources.register(self.path)
        before = journal.records(self.path)
        with self.assertRaises(ValueError):
            private.register(self.path)
        self.assertEqual(before, journal.records(self.path))
        for sources in ((funds, self.rebalance, True), (self.home, rebalance, True), (self.home, rebalance, False),
                        (funds, self.rebalance, False)):
            with self.assertRaises(ValueError):
                ResearchSources(*sources[:2], local=sources[2])
        for ticker, phase in ((_PASSIVE, "monitor"), (_ACTIVE, "post"), (_ACTIVE, "unknown")):
            with self.assertRaises(ValueError):
                private.context(ticker, phase)

    def test_private_manager_proposal_distinct_from_daily_monitor(self):
        private = ResearchSources(*self.private(proposal=True), local=False)
        private.register(self.path)
        self.assertEqual(private.available(_ACTIVE), ["monitor", "proposal"])
        proposal = private.context(_ACTIVE, "proposal")
        self.assertEqual(proposal["view"]["stage"], "monitor")
        self.assertNotIn("effective_at", proposal["run"]["context"])
        self.assertNotEqual(proposal["run"]["case_id"], private.context(_ACTIVE, "monitor")["run"]["case_id"])

    def test_reject_wrong_benchmark_and_replaced_snapshot(self):
        changed = deepcopy(self.public)
        event = changed[_PASSIVE]
        event["benchmark_id"] = "wrong-variant"
        event["evidence_sha256"] = _digest({k: v for k, v in event.items() if k != "evidence_sha256"})
        mismatch = self.home.parent / "wrong"
        register(mismatch, changed, [demo_case(event)], local=True)
        with self.assertRaises(ValueError):
            ResearchSources(self.home, mismatch, local=True)
        altered = deepcopy(self.snapshot)
        altered["funds"][_ACTIVE]["nav"][0]["nav"] = 900
        tag = self.snapshot["run_id"]
        path = self.home / "runs" / (tag + ".json")
        _write(path, altered)
        with self.assertRaises(ValueError):
            self.sources.context(_ACTIVE, "monitor")
        altered.pop("sha256")
        _write(path, {**altered, "sha256": _digest(altered)})
        with self.assertRaises(ValueError):
            self.sources.context(_ACTIVE, "monitor")

    def test_source_change_aborts_whole_registration(self):
        source = Registry(self.rebalance)
        with closing(sqlite3.connect(source.path)) as db, db:
            item = source._read(_ACTIVE)
            item["results"][0]["context"]["as_of"] = "2020-01-01T10:00:00Z"
            db.execute("UPDATE replays SET digest=?,payload=? WHERE ticker=?",
                       (_digest(item), json.dumps(item), _ACTIVE))
        with self.assertRaises(ValueError):
            self.sources.register(self.path)
        self.assertEqual(journal.records(self.path), [])

    def test_existing_unrelated_database_keeps_its_original_schema(self):
        source = self.home.parent / "other.sqlite"
        with closing(sqlite3.connect(source)) as db, db:
            db.execute("CREATE TABLE unrelated (id TEXT)")
        original = source.read_bytes()
        with self.assertRaisesRegex(ValueError, "dedicated"):
            self.sources.register(source)
        self.assertEqual(original, source.read_bytes())

    def test_selected_private_fund_must_have_its_own_account_evidence(self):
        funds, replay = self.private()
        case = _private_case(self.public[_PASSIVE])
        register(replay, self.public, [case], local=False)
        with self.assertRaisesRegex(ValueError, "account records"):
            ResearchSources(funds, replay, local=False)
