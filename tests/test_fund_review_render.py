"""Screen regressions for ACE disclosures and the separate simulated review."""

import unittest
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

from test_fund_monitor import _ACTIVE, _PASSIVE, MonitorFixture, _write
from test_rebalance_finos import _identity

from tuna_farm import fund_render, rebalance_render
from tuna_farm.fund_finos import FundConnector
from tuna_farm.rebalance_demo import demo_case
from tuna_farm.rebalance_finos import read_view, with_participation
from tuna_farm.rebalance_store import Registry, register


class FundReviewScreens(MonitorFixture):
    def test_selection_and_discrepancy_are_visible_without_opening_sources(self):
        self.db.execute("UPDATE prices SET close=999 WHERE listing_id=2 AND trade_date='2024-04-03'")
        run = self.build()
        summary = FundConnector(self.home).get("/tuna-farm/funds/summary", {})
        page = fund_render.render("summary", summary, {"fund_id": _ACTIVE})
        first_screen = page.partition("<details")[0]
        self.assertLess(first_screen.index(_ACTIVE), first_screen.index(_PASSIVE))
        self.assertIn("종가 불일치 1건", first_screen)
        self.assertIn("5 / 6", first_screen)
        self.assertNotIn(run["run_id"], first_screen)
        self.assertIn(run["run_id"], page)
        self.assertEqual(summary["funds"][0]["fund_id"], _PASSIVE)
        missing = fund_render.render("summary", summary, {"fund_id": "ABSENT"})
        self.assertIn("선택한 ETF가 없습니다", missing)

    def test_public_basket_is_distinct_from_missing_holdings_and_preserves_every_row(self):
        fund = self.funds[_PASSIVE]
        fund["basket"] = [dict(fund["basket"][0], name=f"예시 {i}", security_id=f"ABC{i}", weight=i / 21)
                          for i in range(1, 7)]
        self.build()
        page = FundConnector(self.home).get("/finos/funds/positions", {})
        first_screen = page.partition("<details")[0]
        self.assertIn("보유 비중 대조 보류", first_screen)
        self.assertIn("ACE 설정 바스켓", first_screen)
        self.assertIn("예시 6", first_screen)
        self.assertNotIn("예시 1", first_screen)
        self.assertIn("예시 1", page)
        self.assertIn("공식 보유 내역과 순자산이 없습니다", page)

    def test_verified_zero_weight_is_not_a_holding(self):
        account = self.save_account(_PASSIVE)
        account["holdings"]["rows"].append(dict(account["holdings"]["rows"][0], security_id="EQ2", market_value=0))
        account["benchmark"]["rows"].append({"security_id": "EQ2", "benchmark_weight": 0})
        _write(self.records / (_PASSIVE + ".json"), account)
        self.build(records=self.records)
        page = FundConnector(self.home).get("/finos/funds/positions", {})
        count = page.split("보유 종목 수", 1)[1].split("</strong>", 1)[0]
        self.assertTrue(count.endswith(">1"))
        self.assertIn("EQ2", page)

    def test_missing_issuer_rate_does_not_look_like_a_reported_percentage(self):
        self.chart(_PASSIVE, points=[0, 2, None])
        self.build()
        page = FundConnector(self.home).get("/finos/funds/nav", {})
        self.assertIn("성과 대조 보류", page)
        self.assertNotIn("—%", page)
        self.assertIn("미확인", page)
        self.assertIn("20%", page)
        self.assertNotIn("종가 불일치 0건", page)


class RebalanceReviewScreens(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        fund = _identity("446770")
        register(root, {fund["fund_id"]: fund}, [demo_case(fund)], local=True)
        self.read = partial(read_view, store=Registry(root, public_only=True))

    def test_partial_fills_and_participation_stay_visible_with_cost_details_closed(self):
        page = self.read("/finos/rebalance/trading", {"stage": "post", "participation": "5"})
        self.assertIn("모의 실습", page)
        self.assertIn("가정 참여율 5.00%", page)
        self.assertIn("일부 체결", page)
        self.assertIn("미체결", page)
        self.assertIn("500주", page)
        self.assertIn("추적 차이", page)
        self.assertIn("가상 종목 D", page)
        self.assertNotIn("Execution incomplete.", page)

    def test_forecast_without_opening_book_uses_escaped_identifiers(self):
        view = self.read("/tuna-farm/rebalance/stage", {"stage": "forecast"})
        del view["result"]["portfolio"]
        view["result"]["index"]["rows"][0]["security_id"] = "<script>ABC</script>"
        page = rebalance_render.render("weights", with_participation(view, "base"), "dark")
        self.assertIn("&lt;script&gt;ABC", page)
        self.assertNotIn("<script>", page)
        self.assertNotIn("기초 액티브 셰어", page)
        self.assertNotIn("체결 수량 기준 비용 분해", page)
