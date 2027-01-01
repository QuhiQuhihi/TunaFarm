"""Decision-critical information stays visible in the condensed FINOS strategy views."""

import unittest

from test_postlaunch import _peers, _performance

from tuna_farm import (
    incubation_render,
    index_render,
    paper_portfolio,
    postlaunch_render,
)


class StrategyViews(unittest.TestCase):
    def test_failed_rule_has_no_chart_or_validation_and_keeps_a_selectable_ref(self):
        failed = {"status": "failed", "reason": "비중 합계 80%"}
        data = {
            "manifest": {"name": "가상 ETF", "ticker": "123456", "style": "패시브", "sources": {}, "skipped": {},
                         "market": "test", "version": "v1"},
            "selected": failed, "trials": {"L4C20": failed}, "failed": 1,
            "stats": {"trials": {}, "n_trials": 0, "pbo": None, "reason": "자료 부족"},
            "rule": "L4C20", "ref": "P9-example", "dates": ["2026-01-05", "2026-01-06"],
            "end": "2026-01-07", "reserved": 1,
        }
        html = index_render.render(data, "light")
        summary = html.split("<details", 1)[0]
        self.assertIn("비중 합계 80%", summary)
        self.assertIn("검증 구간은 열지 않습니다", summary)
        self.assertIn('<code class="ref-id">P9-example</code>', summary)
        self.assertNotIn("<polyline", html)
        self.assertNotIn("PSR", summary)
        self.assertIn("PSR 보류", html)

    def test_only_entry_cost_is_available_at_the_first_close(self):
        entry = {"gross": 0., "net": -.001, "turnover": 1., "cost_bps": 10., "stress_days": .3}
        rows = [{"day": "2026-01-05", "selected": entry, "simple": entry, "ace": 0.}]
        first = incubation_render._performance({"perf": paper_portfolio.performance(rows)})
        self.assertIn("10.00bp", first)
        self.assertIn("100.0%", first)
        self.assertNotIn("-0.10%", first)
        self.assertNotIn("누적 수익률", first)

        move = {"gross": .1, "net": .1, "turnover": 0., "cost_bps": 0., "stress_days": 0.}
        rows.append({"day": "2026-01-06", "selected": move, "simple": move, "ace": .04})
        observations = [{**r["selected"], "day": r["day"], "ace": r["ace"], "cost_bp": r["selected"]["cost_bps"]}
                        for r in rows]
        html = incubation_render._performance({"perf": paper_portfolio.performance(rows), "observations": observations})
        self.assertIn("누적 수익률", html)
        self.assertIn("+9.89%", html)
        self.assertIn("+4.00%", html)
        self.assertIn("편입 비용만 반영", html)

    def test_shared_view_keeps_missing_forecast_visible_and_local_instructions_out(self):
        row = {"months": 3, "return": 17.26, "aum": None, "date": None, "note": "자료 확인 필요"}
        data = {"archive": {"status": "shared", "reason": "개인 자료 미사용"},
                "demand": {"rows": [row]}, "performance": _performance()}
        html = postlaunch_render._forecast(data)
        summary = html.split("<details", 1)[0]
        self.assertIn("예측 오차 보류", summary)
        self.assertIn("개인 자료 미사용", summary)
        self.assertNotIn("+17.26%", summary)
        self.assertIn("+17.26%", html)
        self.assertNotIn("launch11/forecasts", html)

    def test_currency_and_sign_of_retrospective_comparison(self):
        peers = _peers(None, None, 60, None)
        interval = {"start": "2026-01-05", "end": "2026-01-06", "ace": 1., "peer": 3.,
                    "gap": -2., "ace_loss": 0., "peer_loss": 0.}
        peers.update(issue="", early=interval, late=interval, full=interval)
        peers["foreign"].update(issue="", start=interval["start"], end=interval["end"], loss=0.)
        peers["foreign"]["return"] = 8.5
        html = postlaunch_render._peers(peers)
        domestic, foreign = html.split("달러 기준")
        self.assertIn("원화 수정종가", domestic)
        self.assertIn("-2.00%p", domestic.split("<details", 1)[0])
        self.assertNotIn("8.50%", domestic)
        self.assertIn("+8.50%", foreign)
