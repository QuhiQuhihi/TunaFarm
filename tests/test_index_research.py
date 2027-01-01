"""Offline FINOS, hypothesis proposals and explicit validation with isolated journals."""

import json
import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from agent_fixture import DASHBOARD

from tuna_farm import (
    index_baskets,
    index_prices,
    index_study,
    lab_log,
    research_agent,
    research_desk,
)
from tuna_farm.ace_disclosure import _FUNDS

_API = "/tuna-farm/desk/"
_HTML = "/finos/desk/overview"
_PROPOSAL = {"rule": "W6R5", "thesis": "집중 효과", "counter": "하락 위험", "reject": "동일비중보다 부진"}
_FIELDS = {"fund_id": "469150", "peer_id": "index", "index_pick": "default",
           "index_weight": "default", "index_every": "20"}


class IndexResearchTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.home / "index_trials.sqlite"
        dates = [(date(2026, 6, 1) + timedelta(days=i)).isoformat() for i in range(42)]
        basket = [{"security_id": c, "weight": 1/8} for c in "ABCDEFGH"]
        self.baskets = {dates[20]: {"basket": basket, "url": "PRIVATE", "digest": "version", "captured": "stamp"}}
        self.panel = {"dates": dates, "issues": {}, "skipped": {}, "ace": dict.fromkeys(dates, 12345.678),
                      "rows": {k: {"name": k, "issue": "", "issuer": k, "prices": dict.fromkeys(dates, 100.),
                                   "adv": dict.fromkeys(dates, 5e10), "amounts": dict.fromkeys(dates, 5e10)}
                               for k in "ABCDEFGH"}}
        self.panel["rows"]["B"]["prices"][dates[-1]] = 99999.12345
        self.enterContext(patch.object(index_baskets, "load", return_value=self.baskets))
        self.enterContext(patch.object(index_prices, "read", return_value=self.panel))
        self.validate = self.enterContext(patch.object(index_study, "validate", wraps=index_study.validate))
        self.enterContext(patch.object(research_agent.accounts, "status", return_value="connected"))
        self.ask = self.enterContext(patch.object(research_agent.accounts, "ask", return_value=json.dumps(_PROPOSAL)))
        src = Mock(scope="public", tickers=["469150", "483320"])
        src.available.return_value = ["monitor"]
        def context(ticker, stage):
            fund = {"fund_id": ticker, "scope": "public", "isin": _FUNDS[ticker][1], "strategy": _FUNDS[ticker][2],
                    "snapshot_date": dates[-1], "fund_name": "ACE " + ticker, "sha256": "PRIVATE",
                    "market_check": {"market_snapshot_id": "snapshot", "audit_id": "audit"}}
            return {"fund": fund, "run": {"run_id": "monitor-" + ticker}}
        src.context.side_effect = context
        with patch.object(research_desk, "_remember"), patch.object(research_desk, "_summary"):
            self.desk = research_desk.ResearchDesk(src, self.home)
        self.desk.displayed = research_agent.DisplayedComparison(DASHBOARD)
        self.draft = {"title": "신상품", "investor_value": "가설", "save_record": True}

    def view(self, **change):
        return self.desk.get(_API + "overview", {**_FIELDS, **change})

    def submit(self, ref, **changes):
        return self.desk.submit("pilot", _API + "ideas", {**self.draft, "study_ref": ref, **changes})

    def agent(self, **changes):
        widget = {"uuid": "comparison", "widget_id": "tuna_farm_desk_overview", "data": "PRIVATE",
                  "params": [{"name": k, "current_value": v} for k, v in {**_FIELDS, **changes}.items()]}
        req = {"messages": [{"role": "human", "content": "새 가설"}], "widgets": {"primary": [widget]},
               "workspace_state": {"current_dashboard_uuid": DASHBOARD}}
        return research_agent.answer(self.desk, "codex", req)

    def test_tenor_and_fund_are_bound_to_view_not_return_history_or_posted_metrics(self):
        for ticker, default in (("469150", "L6E20"), ("483320", "M6R20")):
            d = self.view(fund_id=ticker)
            self.assertEqual(d["rule"], default)
            self.assertNotIn("99999.12345", json.dumps(d))
            page = self.desk.get(_HTML, {**_FIELDS, "fund_id": ticker})
            self.assertIn(d["ref"], page)
            self.assertIn("<polyline", page)
            raw = self.desk.get(_HTML, {**_FIELDS, "fund_id": ticker, "raw": "true"})
            self.assertEqual(set(raw["results"][0]), {"상품명", "방식", "설계안", "자료"})
            alternate = self.view(fund_id=ticker, index_pick="W6", index_weight="R", index_every="5")
            reply = self.agent(fund_id=ticker)
            self.assertIn(alternate["ref"], reply)
            self.assertIn("변경 제안", reply)
            prompt = self.ask.call_args.args[1]
            for token in ("PRIVATE", "12345.678", "snapshot", "99999.12345", "P9-", "순수익률"):
                self.assertNotIn(token, prompt)
        self.validate.assert_not_called()
        self.assertFalse(self.db.exists())

    def test_invalid_or_unsupported_rules_do_not_get_substitute_results(self):
        self.assertIn("P9-", self.desk.get(_HTML, _FIELDS))
        for text in ("{}", "invalid", json.dumps({**_PROPOSAL, "rule": None}),
                     json.dumps({**_PROPOSAL, "rule": "M8E20"}), json.dumps({**_PROPOSAL, "reject": "<img>"})):
            self.ask.return_value = text
            self.assertNotIn("P9-", self.agent())
            self.ask.assert_called_once()
            self.ask.reset_mock()
        self.agent(index_pick="W9")
        self.agent(index_every="")
        self.ask.assert_not_called()
        self.validate.assert_not_called()

    def test_invalid_form_and_stale_id_do_not_unlock(self):
        ref = self.view()["ref"]
        for changes in ({"save_record": False}, {"title": ""}, {"idea_id": "absent"}, {"unknown": "value"}):
            with self.assertRaises(ValueError):
                self.submit(ref, **changes)
        next(iter(self.baskets.values()))["digest"] = "different"
        with self.assertRaises(ValueError):
            self.submit(ref)
        self.assertFalse(self.db.exists())
        self.validate.assert_not_called()

    def test_failed_rule_retained_without_opening_the_holdout(self):
        failed = self.view(index_pick="M4", index_weight="C")
        self.assertNotIn("return", failed["selected"])
        self.submit(failed["ref"])
        self.validate.assert_not_called()
        self.assertEqual(lab_log.history(self.db, "historical")[0]["event"], "failed")
        self.submit(self.view()["ref"])
        self.assertFalse(lab_log.history(self.db, "historical")[-1]["reused"])

    def test_freeze_precedes_validation_retry_keeps_original_and_reuse_is_visible(self):
        ref = self.view()["ref"]
        self.validate.side_effect = RuntimeError("interruption")
        with self.assertRaises(RuntimeError):
            self.submit(ref)
        saved, = lab_log.history(self.db, "historical")
        self.assertEqual(saved["event"], "frozen")
        self.assertEqual(len(saved["train"]["trials"]), 36)
        self.assertFalse(self.desk.idea_path.exists())
        self.validate.side_effect = None
        first = self.submit(ref)
        self.assertFalse(self.submit(ref)["added"])
        self.assertEqual(self.validate.call_count, 2)
        other = self.view(index_every="5")["ref"]
        self.assertEqual(self.submit(other, idea_id=first["idea_id"])["version"], 2)
        page = self.desk.get("/finos/desk/ideas", {"query": ref})
        for value in (ref, other, "첫 저장", "재사용", "검증 구간"):
            self.assertIn(value, page)
        self.assertEqual(len(lab_log.history(self.db, "historical")), 4)
