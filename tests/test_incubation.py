"""P9 → P10 handoff, immutable updates and local-only commercial review."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from agent_fixture import DASHBOARD
from test_launch_research import candidate, history
from test_paper_portfolio import basket, day, stamp

from tuna_farm import (
    incubation,
    incubation_demand,
    incubation_prices,
    incubation_review,
    index_baskets,
    index_prices,
    index_study,
    lab_log,
    research_agent,
    research_desk,
)
from tuna_farm.ace_disclosure import _FUNDS

_VIEW = "/tuna-farm/desk/overview"
_HTML = "/finos/desk/overview"
_ROUTE = "/tuna-farm/desk/paper"
_FIELDS = {"fund_id": "469150", "peer_id": "paper", "index_pick": "default", "index_weight": "default", "index_every": "20"}


def _demand(fund, *, seed, monthly, target, **kwargs):
    return {"date": day(30), "aum": 5*seed, "direction": "확인 보류", "flow": None, "source": "url", "report_url": "url",
                "note": "자료 부족", "seed": seed, "monthly": monthly, "target": target,
                "scenarios": incubation_demand._scenarios(seed, monthly, target)}


class IncubationTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.home / "paper.sqlite"
        self.clock = self.enterContext(patch.object(lab_log, "now", return_value=stamp(31)))
        src = Mock(scope="public", tickers=["469150", "483320"], funds=self.home)
        src.available.return_value = ["monitor"]

        def context(t, stage):
            f = {"fund_id": t, "scope": "public", "isin": _FUNDS[t][1], "strategy": _FUNDS[t][2],
                 "snapshot_date": day(29), "fund_name": "ACE " + t, "sha256": "SECRET", "run_id": "p9",
                 "market_check": {"market_snapshot_id": "snap", "audit_id": "audit"}}
            return {"fund": f, "run": {"run_id": "monitor-" + t}}

        src.context.side_effect = context
        with patch.object(research_desk, "_remember"), patch.object(research_desk, "_summary"):
            self.desk = research_desk.ResearchDesk(src, self.home)
        self.baskets = {day(21): {**basket(21), "url": "confidential", "captured": stamp(21)}}
        self.dates = [day(i) for i in range(1, 44)]
        stocks = {k: {"name": k, "issue": "", "issuer": k, "identifier": "ID-" + k,
                      "prices": dict.fromkeys(self.dates, 100.), "adv": dict.fromkeys(self.dates, 7e10),
                      "amounts": dict.fromkeys(self.dates, 7e10)} for k in "ABCDEFGH"}
        panel = {"dates": self.dates[:29], "ace": dict.fromkeys(self.dates, 100.),
                 "issues": {}, "rows": stocks, "skipped": {}}
        self.inputs = {"panel": {**panel, "dates": self.dates[:30]}, "baskets": self.baskets,
                       "meta": {"available_at": stamp(30), "market": "ledger", "end": day(30), "issues": []}}
        self.enterContext(patch.object(index_baskets, "load", return_value=self.baskets))
        self.enterContext(patch.object(index_prices, "read", return_value=panel))
        self.prices = self.enterContext(patch.object(incubation_prices, "read", return_value=self.inputs))
        self.enterContext(patch.object(incubation_demand, "assess", side_effect=_demand))
        self.ref = self.desk.get(_VIEW, {**_FIELDS, "peer_id": "index"})["ref"]

    def submit(self, ref, op="start", **args):
        return self.desk.submit("analyst", _ROUTE, dict(paper_ref=ref, operation=op, save_record=True, **args))["id"]

    def test_first_observation_is_after_enrollment_and_not_the_replay(self):
        self.assertEqual(self.desk.get(_VIEW, _FIELDS)["ref"], self.ref)
        self.assertFalse(self.path.exists())
        with patch.object(index_study, "validate", side_effect=AssertionError):
            pid = self.submit(self.ref)
            self.submit(self.ref)
        d = self.desk.get(_VIEW, _FIELDS)
        self.assertEqual(d["replay"]["end"], day(30))
        self.assertIsNone(d["perf"])
        self.assertEqual(d["review"]["status"], "hold")
        self.assertEqual(len(lab_log.history(self.path, "live")), 1)
        self.inputs["panel"]["dates"] = self.dates[:38]
        self.inputs["meta"].update(end=day(38), available_at=stamp(38))
        self.clock.return_value = stamp(38)
        self.assertIsNone(self.desk.get(_VIEW, _FIELDS)["perf"])
        with patch.object(self.desk, "index", side_effect=AssertionError):
            self.submit(pid, "update")
            self.submit(pid, "update")
        self.assertEqual(len(lab_log.history(self.path, "live")), 2)
        d = self.desk.get(_VIEW, _FIELDS)
        self.assertEqual((d["perf"]["from"], d["perf"]["intervals"]), (day(32), 6))
        self.assertAlmostEqual(d["perf"]["cost_bp"], 10)
        self.assertIn("누적 수익률", self.desk.get(_HTML, _FIELDS))

    def test_saved_method_survives_new_market_release(self):
        self.desk.submit("analyst", "/tuna-farm/desk/ideas",
                         {"study_ref": self.ref, "title": "SECRET", "investor_value": "private", "save_record": True})
        with patch.object(self.desk, "index", side_effect=AssertionError):
            self.submit(self.ref)
            self.assertEqual(self.desk.get(_VIEW, _FIELDS)["origin"], "저장한 설계")

    def test_invalid_requests_never_register(self):
        for ref in ("", "private input", "P10-469150-private"):
            with self.subTest(ref=ref), self.assertRaisesRegex(ValueError, "P9 ID.*P10 ID") as error:
                self.submit(ref)
            self.assertNotIn("private", str(error.exception))
        for ref in (self.ref + "z", "P9-469150-M4C5-v1-bad", "P10-469150-L6E20"):
            with self.assertRaises(ValueError):
                self.submit(ref)
        with self.assertRaises(ValueError):
            self.submit(self.ref, owner="admin")
        self.assertFalse(self.path.exists())

    def test_blocked_updates_and_demand_revisions_remain_separate(self):
        pid = self.submit(self.ref)
        self.prices.side_effect = ValueError("unavailable")
        self.submit(pid, "update")
        for x in ("NaN", "0.00001", "1e99999", "10001"):
            with self.assertRaises(ValueError):
                self.submit(pid, "scenario", monthly=x, target="230")
        for amt in ("-3.5", "-3.5", "0"):
            self.submit(pid, "scenario", monthly=amt, target="230")
        self.assertEqual(len(lab_log.history(self.path, "live")), 4)
        self.prices.side_effect = None
        self.submit(pid, "update")
        d = self.desk.get(_VIEW, _FIELDS)
        self.assertFalse(d["problems"])
        self.assertEqual(len(d["cases"]), 2)
        self.assertEqual(d["cases"][0]["snapshot"]["demand"]["scenarios"][-1]["base"], 5_800_000_000)
        self.assertEqual(d["demand"]["target"], 23_000_000_000)
        self.assertIn("수요 가정 이력", self.desk.get(_HTML, _FIELDS))

    def test_agent_sends_no_analyst_scenarios_or_results(self):
        self.desk.displayed = research_agent.DisplayedComparison(DASHBOARD)
        answer = json.dumps({"portfolio": "복제 검토", "demand": "대체 수요", "next": "동료 검토"})
        ask = self.enterContext(patch.object(research_agent.accounts, "ask", return_value=answer))
        self.enterContext(patch.object(research_agent.accounts, "status", return_value="connected"))
        for ticker in ("469150", "483320"):
            params = {**_FIELDS, "fund_id": ticker}
            ref = self.desk.get(_VIEW, {**params, "peer_id": "index"})["ref"]
            pid = self.submit(ref)
            self.submit(pid, "scenario", monthly="731", target="987")
            self.assertIn(pid, self.desk.get(_HTML, params))
            raw = self.desk.get(_HTML, {**params, "raw": "true"})
            widget = {"widget_id": "tuna_farm_desk_overview", "uuid": "one", "data": "SECRET",
                      "params": [{"name": k, "current_value": v} for k, v in params.items()]}
            request = {"messages": [{"role": "human", "content": "수요 반론"}], "widgets": {"primary": [widget]},
                       "workspace_state": {"current_dashboard_uuid": DASHBOARD}}
            reply = research_agent.answer(self.desk, "codex", request)
            for token in (pid, "987.00", "731.00", "복제 검토", "출시 시점 보류"):
                self.assertIn(token, reply)
            for forbidden in (pid, "987", "731", "SECRET", "ledger", "confidential", ref):
                self.assertNotIn(forbidden, ask.call_args.args[1] + json.dumps(raw))
            widget["params"].pop()
            ask.reset_mock()
            research_agent.answer(self.desk, "codex", request)
            ask.assert_not_called()

    def test_private_desk_rejects_enrollment(self):
        self.desk.with_study = False
        with self.assertRaises(ValueError):
            self.submit(self.ref)
        with self.assertRaises(ValueError):
            list(incubation.batch(self.desk, enroll=True))

    def test_cohort_matches_only_the_right_version_target_and_cutoff(self):
        inputs = candidate()
        market = inputs["market"]
        proposals = history()
        for peer in proposals:
            peer["currency"] = "KRW"
        pid = "P10-469150-L6E20"
        path = self.home / "launch10" / (pid + ".json")
        path.parent.mkdir()
        package = {"market": market, "idea_id": pid, "currency": "KRW", "history": proposals,
                   "includes_closed": True, "available_at": inputs["as_of"], "history_ref": "fixture"}
        config = {**inputs, "idea_id": pid, "currency": "KRW", "reviewed_limits": False, "last_day": day(21)}
        del config["market"]
        path.write_text(json.dumps(package), encoding="utf-8")
        result, _ = incubation_review._commercial(self.home, config, 100)
        self.assertEqual(result["status"], "hold")
        self.assertEqual(len(result["scenarios"]), 2)
        self.assertEqual(result["validation"]["12"]["closed"], 12)
        self.assertIsNone(result["timing"])
        for change in ({"idea_id": "unrelated"}, {"includes_closed": False}, {"available_at": stamp(22)}):
            path.write_text(json.dumps({**package, **change}), encoding="utf-8")
            result, _ = incubation_review._commercial(self.home, config, 100)
            self.assertFalse(result["scenarios"])
        path.write_text(json.dumps(package), encoding="utf-8")
        self.assertFalse(incubation_review._commercial(self.home, config, 999)[0]["scenarios"])
