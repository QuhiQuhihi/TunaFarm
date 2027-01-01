"""End-to-end timing selection with temporary research records and a synthetic US panel."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tuna_farm import development_workspace, product_ideas, timing_data, timing_view

try:
    import numpy as np
except ImportError:
    np = None


@unittest.skipIf(np is None, "NumPy is required for market timing")
class TimingIntegrationTest(unittest.TestCase):
    def test_launch_headline_and_shared_sector_selector_in_finos(self):
        from tuna_farm.workflow_workspace import WorkflowDesk

        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        desk = WorkflowDesk(None, home / "pilot", home / "team")
        widget = desk.discovery["/widgets.json"]["tuna_farm_desk_timing"]
        route = "/" + widget["endpoint"]
        days = np.busday_offset("2020-01-02", np.arange(1190)).astype(str).tolist()
        prices = {s: [100.] * len(days) for s in timing_data._SYMBOLS}
        panel = dict(dates=days, prices=prices, source="synthetic", snapshot="offline", issues=[],
                     coverage=dict(sessions=len(days), basic=len(days), strict=len(days), returns=len(days)-1))
        with patch.object(timing_data, "load_panel", return_value=panel):
            params = dict(timing_symbol="XLF", timing_date=days[-20])
            html = desk.get(route, params)
            self.assertLess(html.index("출시 판단 · 시장 기준"), html.index("종합 전망"))
            self.assertIn("금융 (XLF)", html)
            self.assertIn("동률", html)
            self.assertIn(days[-20], html)
            # A requested but unresolved basket must never inherit the market ranking.
            wrong = timing_view.view(desk, dict(idea_id="unknown", timing_symbol="XLK"))
            self.assertIn("정보기술 (XLK)", wrong["html"])
            self.assertNotIn("금융 (XLF)", wrong["html"])
            self.assertIn("출시 판단 · 보류", wrong["html"])
            launch = wrong["overview"]["timing"]["launch"]
            self.assertEqual(launch["focus"], "combined")
            self.assertEqual(launch["levels"]["combined"]["rows"], [])
            self.assertEqual(len(launch["levels"]["market"]["rows"]), 5)
            self.assertEqual(len(launch["levels"]["sector"]["rows"]), 5)
        self.assertFalse(desk.idea_path.exists())

    def test_select_revised_basket_and_preserve_the_last_eligible_close(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        desk = SimpleNamespace(team_home=home, idea_path=home / "ideas.sqlite", personal=False)
        proposal = dict(title="선택한 바스켓", investor_value="비공개 가설", rule="비공개 규칙", reference="외부 지수",
                        counterargument="반례", next_check="확인 사항", save_record=True)
        key = product_ideas.submit(desk.idea_path, "writer", proposal)["idea_id"]
        product_ideas.submit(desk.idea_path, "writer", {**proposal, "idea_id": key, "title": "미선택 수정본"})
        product_ideas.submit(desk.idea_path, "writer", {**proposal, "title": "별도 비공개 제안"})

        days = np.busday_offset("2021-01-04", np.arange(701)).astype(str).tolist()
        stamps = [d + "T16:00:00-05:00" for d in days]
        rng = np.random.default_rng(43)
        risk = np.resize(np.repeat([.002, .008, .02], [90, 60, 70]), len(days))
        prices = {s: (100 * np.exp(rng.normal(0, risk).cumsum())).tolist() for s in timing_data._SYMBOLS}
        panel = dict(dates=days, prices=prices, source="synthetic", snapshot="offline", issues=[],
                     coverage=dict(sessions=len(days), basic=len(days), strict=len(days), returns=len(days)-1))
        periods = []
        for i, ret in enumerate(rng.normal(0, risk[1:])):
            stock = dict(security_id="PRIVATE_STOCK", issuer_id="ISSUER", sector="산업재", adv=1e9,
                         available_at=stamps[i], quality=.5, momentum=.2, value=.9, **{"return": float(ret)})
            periods.append(dict(start_at=stamps[i], at=stamps[i+1], available_at=stamps[i+1],
                                source_ref="PRIVATE_SOURCE", benchmark=.0001, peer=.0002, rf=0, stocks=[stock]))
        # The last price was disclosed after that close. The study cutoff is even later.
        periods[-1]["available_at"] = days[-1] + "T17:00:00-05:00"
        idea = dict(signal="quality", currency="USD", hedge_policy="환노출", basis="total_return",
                    input_ref="training", peer_id="other", benchmark_id="parent", periods_per_year=252,
                    aum=1e6, as_of=days[-1] + "T18:00:00-05:00", data_kind="synthetic")
        origin = dict(peer_issuer="타사", benchmark_provider="지수사", universe_provider="거래소",
                      universe_kind="equity", universe_id="sample")
        method = dict(method_id="one", signal="quality", count=1, weighting="equal", cap=1,
                      buffer=0, rebalance=1, min_adv=0)
        request = dict(action="study", idea=idea, identity=origin, methods=[method], periods=periods)
        (home / "study_inputs").mkdir()
        (home / "study_inputs/train.json").write_text(json.dumps(request), encoding="utf-8")
        selection = dict(idea_id=key, version="1", experiment_id="selected")
        saved = development_workspace.submit_study(desk, "writer", {**selection, "source": "train", "save_record": True})
        self.assertEqual(saved["scored"], 1)
        with patch.object(timing_data, "load_panel", return_value=panel):
            params = {**selection, "timing_method": "one", "timing_date": days[-2]}
            result = timing_view.view(desk, params)
            latest = timing_view.view(desk, {**params, "timing_date": days[-1]})["overview"]["timing"]

        data = result["overview"]["timing"]
        self.assertEqual(data["basket"]["name"], proposal["title"])
        self.assertEqual(data["basket"]["method_id"], "one")
        self.assertEqual(data["basket"]["as_of"], idea["as_of"])
        self.assertEqual(data["as_of"], days[-2])
        launch = data["launch"]
        self.assertEqual(launch["focus"], "combined")
        self.assertEqual(launch["dates"][0]["start"], days[-2])
        self.assertEqual([d["delay"] for d in launch["dates"]], [0, 1, 3, 6, 12])
        self.assertLess(result["html"].index("출시 판단"), result["html"].index("종합 전망"))
        self.assertIn(launch["dates"][-1]["end"], result["html"])
        combined = launch["levels"]["combined"]
        self.assertEqual(set(combined["context"]), {"market", "sector", "basket"})
        self.assertEqual(len(combined["rows"]), 5)
        self.assertTrue(all(r["excess"] is None for r in combined["rows"]))
        self.assertEqual(latest["launch"]["focus"], "combined")
        self.assertFalse(latest["launch"]["levels"]["combined"]["rows"])
        self.assertIsNone(latest["launch"]["levels"]["basket"]["best"])
        self.assertNotIn("svd", data)
        self.assertNotIn("시장 주도 요인", result["html"])
        self.assertIn("타이밍 분석", result["html"])
        self.assertEqual(data["states"], ("상승", "횡보", "하락"))
        custom = data["reports"][2][1]
        self.assertEqual(custom["as_of"], days[-2])
        self.assertEqual([q["month"] for q in custom["points"]], [-3, -1, 0, 1, 3, 6, 12])
        self.assertTrue(all(q["probs"] for q in custom["points"]))
        self.assertIsNone(latest["reports"][2][1])
        self.assertNotIn("levels", data["basket"])
        self.assertNotIn("feasibility_history", data["basket"])
        serialized = json.dumps(result, ensure_ascii=False, allow_nan=False)
        for secret in ("미선택 수정본", "별도 비공개 제안", "비공개 가설", "비공개 규칙", "PRIVATE_STOCK", "PRIVATE_SOURCE"):
            self.assertNotIn(secret, serialized)
