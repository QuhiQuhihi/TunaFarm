"""Public FINOS workflow with isolated personal archives and frozen revisions."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from agent_fixture import DASHBOARD

from tuna_farm import postlaunch as launch
from tuna_farm import product_ideas, research_agent, research_desk
from tuna_farm.ace_disclosure import _FUNDS

_HTML = "/finos/desk/overview"
_JSON = "/tuna-farm/desk/overview"
_IDEAS = "/tuna-farm/desk/ideas"


def _performance(*args, **kwargs):
    metric = {"status": "ok", "end": "2026-12-23", "reason": "", "return": 17.26, "volatility": 7.0, "loss": 8.1}
    return {"issuer": {"nav": 21.34, "benchmark": 22, "difference": -.66, "reason": ""},
            "latest": metric, "horizons": {k: metric for k in ("3", "6", "12")}, "note": "공시", "source": "ace"}


def _peers(history, fund, window, methods):
    profile = {"name": "다른 상품", "method": "방법", "as_of": "2026-12-24", "fit": "조건", "url": "p"}
    return {"domestic": dict(profile, entry="진입", listing_date="2025-01-01"),
            "foreign": dict(profile, issue="미확인"), "note": "한계", "issue": "자료 부족",
            "early": None, "late": None, "full": None, "events": [], "window": window}


class LaunchTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        src = Mock(scope="public", tickers=["469150", "483320", "0127P0"], funds=self.home)
        src.available.return_value = ["monitor"]

        def context(t, stage):
            keys = ("issuer_fund_id", "isin", "strategy", "benchmark_id", "benchmark_name")
            f = dict(zip(keys, _FUNDS[t], strict=True))
            f.update(scope="public", fund_id=t, snapshot_date="2026-12-23", currency="KRW",
                     listing_date=launch.postlaunch_demand._SEEDS[t][0], fund_name="ACE " + t, sha256="restricted",
                     as_of="2026-12-26T09:00:00+09:00", sources=[{"role": "local-only"}])
            return {"fund": f, "run": {"run_id": "monitor-" + t}}

        src.context.side_effect = context
        with patch.object(research_desk, "_remember"), patch.object(research_desk, "_summary"):
            self.desk = research_desk.ResearchDesk(src, self.home)
        self.enterContext(patch.object(launch.postlaunch_performance, "assess", side_effect=_performance))
        self.enterContext(patch.object(launch.postlaunch_peers, "review", side_effect=_peers))
        self.enterContext(patch.object(launch.postlaunch_demand, "assess", side_effect=self.demand))
        self.folder = self.home / "launch11" / "forecasts"
        self.folder.mkdir(parents=True)

    def demand(self, history, home, captures, fund, performance, archive):
        rows = [{"months": 3, "aum": 5_000_000_000, "return": 17.26, "date": "2024-01-31", "note": "공시",
                 "expected_aum": archive["horizons"].get("3", {}).get("aum"), "expected_return": None,
                 "aum_gap": -887_654_321 if archive["status"] == "valid" else None, "return_gap": None}]
        return {"seed": launch.postlaunch_demand.seed(fund), "note": "좌수 추정", "shares": None,
                "unit_change": None, "unit_pct": None, "aum": 9_000_000_000, "reports": "issuer", "rows": rows}

    def archive(self, t, source="private-source"):
        fund = self.desk.sources.context(t, "monitor")["fund"]
        doc = {k: fund[k] for k in ("fund_id", "isin", "strategy", "listing_date", "currency")}
        doc.update(source_ref=source, thesis="<script>private-thesis</script>", reject="private-rejection",
                   decided_at="2023-10-11T01:00:00Z", available_at="2023-10-12T01:00:00Z",
                   aum_basis="listing_month_plus_n_month_end_krw", return_basis="first_krw_adjusted_close_to_anniversary_pct",
                   horizons={"3": {"aum": 5_887_654_321}})
        (self.folder / f"{t}.json").write_text(json.dumps(doc), encoding="utf8")

    def params(self, t):
        return {"fund_id": t, "peer_id": "postlaunch", "study_days": "60"}

    def test_public_widget_and_model_never_receive_personal_forecasts(self):
        self.desk.displayed = research_agent.DisplayedComparison(DASHBOARD)
        draft = json.dumps({"improve": "대안 규칙", "demand": "설정 확인", "test": "기각 조건", "challenge": "반론"})
        ask = self.enterContext(patch.object(research_agent.accounts, "ask", return_value=draft))
        self.enterContext(patch.object(research_agent.accounts, "status", return_value="connected"))
        for ticker, mandate in (("469150", "패시브"), ("483320", "액티브")):
            self.archive(ticker)
            params = self.params(ticker)
            raw = self.desk.get(_HTML, {**params, "raw": "true"})
            html = self.desk.get(_HTML, params)
            self.assertIn("&lt;script&gt;private-thesis", html)
            self.assertNotIn("<script>", html)
            self.assertIn("±0.5억", html)
            widget = {"widget_id": "tuna_farm_desk_overview", "uuid": "current", "data": "previous payload",
                      "params": [{"name": k, "current_value": v} for k, v in params.items()]}
            request = {"messages": [{"role": "human", "content": "개선안"}], "widgets": {"primary": [widget]},
                       "workspace_state": {"current_dashboard_uuid": DASHBOARD}}
            reply = research_agent.answer(self.desk, "codex", request)
            for key in ("P11-" + ticker, "대안 규칙", mandate, "21.34%", "-8.88억"):
                self.assertIn(key, reply)
            for value in ("P11-", "private-", "restricted", "previous payload", "local-only",
                          "5887654321", "887654321", "21.34", "17.26"):
                self.assertNotIn(value, ask.call_args.args[1] + str(raw))
            widget["params"].pop()
            ask.reset_mock()
            research_agent.answer(self.desk, "codex", request)
            ask.assert_not_called()

    def test_changed_source_rejects_stale_id_and_preserves_public_revisions(self):
        params = self.params("469150")
        initial = self.desk.get(_JSON, params)
        form = {"save_record": True, "title": "대안", "investor_value": "비용", "study_ref": initial["ref"]}
        key = self.desk.submit("research", _IDEAS, form)["idea_id"]
        self.archive("469150")
        with self.assertRaises(ValueError):
            self.desk.submit("research", _IDEAS, form)
        study = self.desk.get(_JSON, params)
        form.update(idea_id=key, study_ref=study["ref"])
        self.assertEqual(self.desk.submit("research", _IDEAS, form)["version"], 2)
        self.assertFalse(self.desk.submit("research", _IDEAS, form)["added"])
        self.archive("469150", "updated")
        with self.assertRaises(ValueError):
            self.desk.submit("research", _IDEAS, form)
        versions = product_ideas.read(self.desk.idea_path, {"query": key})["ideas"][0]["versions"]
        self.assertEqual(len(versions), 2)
        self.assertIn(initial["ref"], versions[0]["study"])
        self.assertIn(study["archive"]["digest"], versions[1]["study"])
        for value in ("private-", "5887654321", "887654321"):
            self.assertNotIn(value, str(versions))

    def test_conflicting_benchmark_and_malformed_model_output(self):
        data = self.desk.get(_JSON, self.params("0127P0"))
        self.assertIsNone(data["performance"]["issuer"]["difference"])
        self.assertIn("성장주", launch.summary(data)[0])
        reply = research_agent._postlaunch_reply("codex", data, '{"improve":"false claim"}')
        self.assertNotIn("false claim", reply)
        self.assertIn(data["ref"], reply)
        self.assertEqual(launch.aum_gap(-50_000_000), "반올림 범위 내")

    def test_shared_desk_never_opens_personal_records(self):
        self.desk.personal = False
        with patch.object(launch.postlaunch_archive, "read") as reader:
            self.assertEqual(self.desk.get(_JSON, self.params("469150"))["archive"]["status"], "shared")
            reader.assert_not_called()
        self.desk.with_study = False
        with self.assertRaises(ValueError):
            self.desk.get(_JSON, self.params("469150"))
