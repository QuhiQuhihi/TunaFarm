"""Compare the unified desk with each read-only connector on temporary, synthetic sources."""

from unittest.mock import patch

from history_fixture import END, create_snapshot
from test_fund_monitor import _ACTIVE, _DATES, _PASSIVE
from test_rebalance_evidence import _basket
from test_research_sources import ResearchFixture

from tuna_farm import history, rebalance_evidence, rebalance_store
from tuna_farm.fund_finos import FundConnector
from tuna_farm.fund_monitor import read_run
from tuna_farm.history_finos import HistoryConnector
from tuna_farm.rebalance_finos import RebalanceConnector
from tuna_farm.research_desk import ResearchDesk
from tuna_farm.research_sources import ResearchSources

_STAGES = ["forecast", "announcement", "implementation", "post"]


def _options(field):
    return [option["value"] for option in field.get("options", [])]


class ResearchParityTests(ResearchFixture):
    def setUp(self):
        super().setUp()
        # A different release from the fixture's pinned fund audit exercises explicit audit selection.
        self.reports = self.home.parent / "reports"
        snapshot = self.home.parent / "market.sqlite"
        create_snapshot(snapshot)
        self.audit = history.register(snapshot, self.reports)["audit_id"]
        self.desk = ResearchDesk(self.sources, self.path.parent, history=self.reports)
        self.readers = {
            "funds": FundConnector(self.home, public_only=True),
            "rebalance": RebalanceConnector(self.rebalance, public_only=True),
            "history": HistoryConnector(self.reports),
        }
        self.routes = {path: reader for reader in self.readers.values() for path in reader.read_routes
                       if path.startswith(("/tuna-farm/", "/finos/"))}

    def compare(self, path, **params):
        expected = self.routes[path].get(path, params)
        self.assertEqual(self.desk.get(path, params), expected, (path, params))
        return expected

    def test_public_desk_preserves_default_requests_without_duplicate_widgets_or_writes(self):
        defaults = {
            "funds/summary": {"run_id": self.snapshot["run_id"]},
            "funds/nav": {"fund_id": _PASSIVE},
            "funds/positions": {"fund_id": _PASSIVE},
            "rebalance/evidence": {"fund_id": _PASSIVE},
            "rebalance/stage": {"fund_id": _PASSIVE, "stage": "forecast"},
            "history/quality": {"issue": "gap"},
            "history/market": {"market": "KR", "filter": "attention", "lookback": 20},
            "history/security": {"listing": "3011"},
        }
        self.assertEqual({path for path in self.routes if path.startswith("/tuna-farm/")},
                         {"/tuna-farm/" + suffix for suffix in defaults})
        self.assertEqual(sum(path.startswith("/finos/") for path in self.routes), 9)
        self.assertTrue(self.routes.keys() <= self.desk.read_routes)
        self.assertTrue(self.routes.keys().isdisjoint(self.desk.write_routes))
        for path in self.routes:
            with self.subTest(path=path):
                data = self.compare(path)
                if path.startswith("/tuna-farm/"):
                    for key, value in defaults[path.removeprefix("/tuna-farm/")].items():
                        self.assertEqual(data[key], value)
                else:
                    self.assertNotIn("조회 보류", data)
        for widget in self.desk.get("/widgets.json", {}).values():
            self.assertNotIn("/" + widget["endpoint"], self.routes)

    def test_private_desk_exposes_none_of_the_standalone_routes(self):
        funds, replay = self.private(proposal=True)
        desk = ResearchDesk(ResearchSources(funds, replay, local=False), self.home.parent / "private-desk",
                            history=self.reports)
        self.assertTrue(self.routes.keys().isdisjoint(desk.read_routes))
        self.assertTrue(self.routes.keys().isdisjoint(desk.write_routes))
        for path in self.routes:
            with self.subTest(path=path), self.assertRaises(LookupError):
                desk.get(path, {})

    def test_standalone_requests_keep_their_own_parameter_limits(self):
        for suffix, params in (
            ("funds/summary", {"fund_id": _ACTIVE}), ("funds/nav", {"window": "20"}),
            ("funds/positions", {"run_id": "../outside"}), ("rebalance/evidence", {"stage": "post"}),
            ("rebalance/stage", {"participation": "10"}), ("rebalance/stage", {"stage": "monitor"}),
            ("history/quality", {"page": "0"}), ("history/market", {"market": "XX"}),
            ("history/security", {"fund_id": _ACTIVE}), ("history/security", {"raw": "true"}),
        ):
            path = "/tuna-farm/" + suffix
            for reader in (self.routes[path], self.desk):
                with self.subTest(path=path, params=params, reader=type(reader).__name__), self.assertRaises(ValueError):
                    reader.get(path, params)

    def test_only_public_snapshots_are_available_even_by_exact_run_id(self):
        self.save_account(_ACTIVE)
        private = self.build(records=self.records)["run_id"]
        for slug in ("summary", "nav", "positions"):
            path = "/tuna-farm/funds/" + slug
            for params in ({}, {"run_id": private}):
                with self.subTest(path=path, params=params), self.assertRaises(ValueError):
                    self.desk.get(path, params)

    def test_fund_aliases_follow_latest_while_the_research_view_stays_pinned(self):
        pinned = self.snapshot["run_id"]
        latest = self.build()["run_id"]
        self.assertNotEqual(pinned, latest)
        for slug in ("summary", "positions", "nav"):
            with self.subTest(view=slug):
                path = "/tuna-farm/funds/" + slug
                params = {} if slug == "summary" else {"fund_id": _ACTIVE}
                self.assertEqual(self.compare(path, **params)["run_id"], latest)
                original = self.compare(path, **params, run_id=pinned)
                self.assertEqual(self.desk.get("/tuna-farm/desk/funds", {**params, "view": slug}), original)
                if slug == "nav":
                    params.update(window="all", page="1")
                page = self.compare("/finos/funds/" + slug, **params, run_id=pinned, theme="light")
                self.assertIn(pinned, page)
                self.assertEqual(self.desk.get("/finos/desk/funds", {**params, "view": slug, "theme": "light"}), page)

    def test_market_filters_dates_listing_ids_and_symbols_survive_the_move(self):
        for slug, options in (
            ("quality", {"issue": "adjustment", "page": "1"}),
            ("market", {"market": "US", "filter": "all", "search": "TEST", "date": END, "page": "1"}),
            ("market", {"market": "KR", "filter": "high", "date": END}),
            ("security", {"listing": "1", "date": END}),
            ("security", {"listing": "TEST.ARCX"}),
        ):
            with self.subTest(view=slug, options=options):
                params = {**options, "audit_id": self.audit, "theme": "light"}
                data = self.compare("/tuna-farm/history/" + slug, **params)
                self.assertEqual(self.desk.get("/tuna-farm/desk/" + slug, params), data)
                page = self.compare("/finos/history/" + slug, **params)
                self.assertIn(self.audit, page)
                self.assertEqual(self.desk.get("/finos/desk/" + slug, params), page)

    def test_disclosure_comparison_with_and_without_a_notice(self):
        notice = ("예시", _DATES[0], _DATES[1], "공시일", "https://example.invalid/notice")
        with (patch.object(rebalance_evidence, "NOTICES", {_ACTIVE: (notice,), _PASSIVE: ()}),
              patch.object(rebalance_evidence, "_fetch_ace", side_effect=[_basket(_DATES[0]), _basket(_DATES[2])])):
            events = rebalance_evidence.evidence(read_run(self.home), self.home.parent / "notices", fetch=True)
        replay = self.home.parent / "with-notice"
        rebalance_store.register(replay, events, self.cases, local=True)
        reader = RebalanceConnector(replay, public_only=True)
        desk = ResearchDesk(ResearchSources(self.home, replay, local=True), self.home.parent / "comparison",
                            history=self.reports)
        path = "/tuna-farm/rebalance/evidence"
        for ticker, expected in ((_ACTIVE, "공통 항목의 비중 변화"), (_PASSIVE, "비교를 보류합니다")):
            params = {"fund_id": ticker}
            event = reader.get(path, params)
            self.assertEqual(desk.get(path, params), event)
            self.assertEqual(desk.get("/tuna-farm/desk/evidence", params)["event"], event)
            page = desk.get("/finos/desk/evidence", params)
            self.assertIn(expected, page)
            self.assertIn(event["evidence_sha256"], page)

    def test_review_combines_weights_trade_scenarios_and_outcomes_at_the_right_stage(self):
        for ticker, mandate in ((_PASSIVE, "표본 추출 근거"), (_ACTIVE, "운용역의 목표")):
            for stage in _STAGES:
                with self.subTest(ticker=ticker, stage=stage):
                    params = {"fund_id": ticker, "stage": stage}
                    expected = self.compare("/tuna-farm/rebalance/stage", **params)
                    self.compare("/finos/rebalance/weights", **params)
                    self.compare("/finos/rebalance/trading", **params, participation="5")
                    params["participation"] = "5"
                    view = self.desk.get("/tuna-farm/desk/evidence", params)["view"]
                    scenario = view.pop("scenario", None)
                    self.assertEqual(view, expected)
                    page = self.desk.get("/finos/desk/evidence", params)
                    for text in (mandate, "지수 비중 변화", "운용 메모", expected["run_id"]):
                        self.assertIn(text, page)
                    trading = stage in ("implementation", "post")
                    if trading:
                        self.assertEqual(scenario["rate"], 0.05)
                        self.assertIn("가정 참여율 5.00%", page)
                    for text in ("거래 소요일 추정", "거래대금 절반", "두 시점의 호가와 거래대금", "전체 거래 예상 비용"):
                        self.assertEqual(text in page, trading, text)
                    for text in ("체결 수량 기준 비용 분해", "NAV와 지수 성과"):
                        self.assertEqual(text in page, stage == "post", text)

    def test_all_standalone_controls_remain_reachable_in_the_dashboard_layout(self):
        widgets = self.desk.get("/widgets.json", {})
        visible = {item["i"] for app in self.desk.get("/apps.json", {}) for tab in app["tabs"].values()
                   for item in tab["layout"]}
        for family, reader in self.readers.items():
            for old in reader.get("/widgets.json", {}).values():
                slug = old["endpoint"].split("/")[-1]
                target = {"funds": "funds", "rebalance": "evidence", "history": slug}[family]
                key = "tuna_farm_desk_" + target
                with self.subTest(widget=old["endpoint"]):
                    self.assertIn(key, visible)
                    self.assertTrue(widgets[key]["disableRetrievalForCopilot"])
                    fields = {p["paramName"]: p for p in widgets[key]["params"]}
                    if family == "funds":
                        self.assertIn(slug, _options(fields["view"]))
                    for before in old["params"]:
                        name = before["paramName"]
                        after = fields[name]
                        self.assertEqual(before["type"], after["type"])
                        prefix = ["monitor"] if name == "stage" else []
                        self.assertEqual(_options(after), prefix + _options(before))
