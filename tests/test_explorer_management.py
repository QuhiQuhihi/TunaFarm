"""Selection, provenance and outstanding decisions on synthetic local Explorer data."""

import json

from test_fund_monitor import _ACTIVE, _DATES, _PASSIVE
from test_research_desk import _DECISION
from test_research_sources import ResearchFixture, _events

from tuna_farm import journal
from tuna_farm.explorer_management import project
from tuna_farm.rebalance_store import register
from tuna_farm.research_sources import ResearchSources
from tuna_farm.workflow_workspace import WorkflowDesk


class ExplorerManagementTests(ResearchFixture):
    def setUp(self):
        super().setUp()
        self.desk = WorkflowDesk(self.sources, self.path.parent, self.home.parent / "team", history=self.history)

    def submit(self, stage, action, owner, **fields):
        run_id = self.desk.catalog[_PASSIVE]["runs"][stage]
        return self.desk.submit(owner, f"/tuna-farm/desk/{_PASSIVE}/{stage}/{action}",
                                {**fields, "run_id": run_id, "save_record": True})["id"]

    def test_registered_products_derive_all_metrics_from_one_snapshot(self):
        before = journal.records(self.desk.path)
        selected = {"fund_id": _PASSIVE}
        brief = project(self.desk, "brief", selected)
        self.assertEqual([r["id"] for r in brief["team"]], [_PASSIVE, _ACTIVE])
        self.assertEqual(brief["fund"]["run_id"], self.desk.catalog[_PASSIVE]["runs"]["monitor"])
        self.assertEqual(brief["fund"]["disclosure_id"], self.snapshot["run_id"])
        self.assertEqual(brief["latest"], brief["nav"][-1])
        self.assertAlmostEqual(brief["latest"]["premium_bps"], 10000 * (121 / 120 - 1))
        self.assertEqual((brief["component_kind"], brief["components"][0]["weight"]), ("basket", 1))
        self.assertEqual(brief["counts"]["total"], 0)
        self.assertEqual(brief["team"][0]["pending"], 0)
        for slug in ("funds", "issuer", "postlaunch"):
            data = project(self.desk, slug, selected)
            for key in ("fund", "nav", "latest", "components", "checks"):
                self.assertEqual(data[key], brief[key])
        self.assertEqual(project(self.desk, "security", selected), {})
        self.assertEqual(project(self.desk, "brief", {"fund_id": "missing"}), {})
        self.assertEqual(journal.records(self.desk.path), before)
        json.dumps(brief, allow_nan=False)

    def test_alternate_disclosure_does_not_inherit_the_pinned_review_or_fill_price_gaps(self):
        self.db.execute("UPDATE prices SET flags=64 WHERE listing_id=1 AND trade_date=?", (_DATES[0],))
        update = self.build()
        new = project(self.desk, "funds", {"fund_id": _PASSIVE, "run_id": update["run_id"],
                                           "view": "nav", "window": "20", "page": "1"})
        self.assertEqual(new["fund"]["disclosure_id"], update["run_id"])
        self.assertIsNone(new["fund"]["run_id"])
        self.assertIsNone(new["nav"][0]["close"])
        self.assertIsNone(new["nav"][0]["premium_bps"])
        original = project(self.desk, "brief", {"fund_id": _PASSIVE})
        self.assertEqual(original["fund"]["disclosure_id"], self.snapshot["run_id"])
        self.assertTrue(original["fund"]["pinned"])
        self.assertEqual(original["nav"][1]["nav"], 110)
        with self.assertRaises(ValueError):
            project(self.desk, "funds", {"fund_id": _PASSIVE, "view": "nav", "window": "invalid"})

    def test_missing_nav_dates_are_explicit_gaps(self):
        self.funds[_PASSIVE]["nav"].pop(1)
        self.home = self.home.parent / "incomplete"
        replay = self.home.parent / "incomplete-replay"
        register(replay, _events(self.build()), self.cases, local=True)
        desk = WorkflowDesk(ResearchSources(self.home, replay, local=True), self.path.parent,
                            self.home.parent / "other-team", history=self.history)
        data = project(desk, "brief", {"fund_id": _PASSIVE})
        self.assertEqual(data["missing_nav"], [_DATES[1]])
        self.assertEqual(data["nav"][1], {"date": _DATES[1], "nav": None, "close": None, "premium_bps": None})

    def test_review_and_outcome_counts_remain_separate_and_stage_bound(self):
        selected = {"fund_id": _PASSIVE}
        original = self.submit("forecast", "decision", "manager", **_DECISION)
        monitor = self.submit("monitor", "decision", "manager", **_DECISION)
        self.submit("announcement", "review", "reviewer", target_id=original, verdict="revise", comment="근거 보완")
        self.submit("announcement", "outcome", "manager", target_id=original, comment="자료 확인")
        brief = project(self.desk, "brief", selected)
        self.assertEqual(brief["counts"], {"total": 2, "pending": 1, "missing": 1, "revisit": 1, "reported": 1})
        self.assertEqual([r["id"] for r in brief["open"]], [monitor, original])
        self.assertEqual(brief["team"][0]["pending"], 1)
        self.assertEqual(brief["team"][1]["total"], 0)
        self.assertEqual(brief["open"][1]["status"], "수정 요청")
        self.assertEqual(brief["open"][1]["data_kind"], "synthetic")
        for slug in ("evidence", "decision", "followup", "report"):
            prior = project(self.desk, slug, {**selected, "stage": "forecast"})
            self.assertEqual([r["id"] for r in prior["decisions"]], [original])
            self.assertEqual(prior["open"][0]["status"], "독립 검토 대기")
            self.assertEqual(prior["counts"]["reported"], 0)
            self.assertEqual(prior["fund"]["run_id"], self.desk.catalog[_PASSIVE]["runs"]["forecast"])
            self.assertNotIn("nav", prior["summary"])
        self.submit("post", "review", "reviewer", target_id=original, verdict="checked", comment="보완 확인")
        latest = project(self.desk, "brief", selected)
        self.assertEqual([r["id"] for r in latest["open"]], [monitor])
        filtered = project(self.desk, "history", {**selected, "status": "reported"})
        self.assertEqual([r["id"] for r in filtered["decisions"]], [original])
        self.assertEqual(filtered["open"], [])

    def test_private_holdings_and_manager_proposal_stay_separate(self):
        sources = ResearchSources(*self.private(proposal=True), local=False)
        desk = WorkflowDesk(sources, self.path.parent, self.home.parent / "private-team", history=self.history)
        selected = {"fund_id": _ACTIVE}
        product = project(desk, "brief", selected)
        self.assertEqual(product["component_kind"], "holdings")
        self.assertEqual([r["id"] for r in product["components"]], ["EQ"])
        self.assertEqual(product["components"][0]["weight"], .9)
        case = project(desk, "report", {**selected, "stage": "proposal"})
        self.assertEqual(case["fund"]["stage"], "proposal")
        self.assertEqual(case["fund"]["run_id"], desk.catalog[_ACTIVE]["runs"]["proposal"])
        self.assertNotEqual(case["fund"]["run_id"], product["fund"]["run_id"])
        self.assertNotIn("components", case)
        with self.assertRaises(ValueError):
            project(desk, "funds", {**selected, "run_id": self.snapshot["run_id"]})
