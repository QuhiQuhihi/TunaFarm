"""ACE comparison rules on synthetic closes. No local market release or provider is required."""

import json
import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from agent_fixture import DASHBOARD, displayed

from tuna_farm import peer_study as peers
from tuna_farm import product_ideas, research_agent, research_desk
from tuna_farm.ace_disclosure import _FUNDS


class TrialTests(unittest.TestCase):
    def test_buy_and_hold_drawdown_uses_the_portfolios_running_peak(self):
        a = [100, 200, 100] + [110] * 18
        b = [400] * 21
        # A quarter in ACE produces 1 -> 1.25 -> 1 -> 1.025 despite unequal starting prices.
        row = peers.trials(a, b, passive=True, budget=2)[0]
        self.assertEqual(row["weight"], 25)
        self.assertAlmostEqual(row["return"], 2.5)
        self.assertAlmostEqual(row["loss"], 20)
        self.assertAlmostEqual(row["relief"], 30)
        self.assertAlmostEqual(row["gain"], -7.5)
        self.assertFalse(row["passed"])

    def test_passive_and_active_budgets_are_inclusive_in_percentage_points(self):
        a = [100, 98] + [102] * 19
        b = [400] * 21
        for passive, expected in ((True, [False, True, True]), (False, [True, True, False])):
            with self.subTest(passive=passive):
                rows = peers.trials(a, b, passive, 1)
                self.assertEqual([r["weight"] for r in rows], [25, 50, 75])
                self.assertEqual([r["passed"] for r in rows], expected)
                self.assertAlmostEqual(rows[1]["gain"], -1 if passive else 1)
                self.assertAlmostEqual(rows[1]["relief"], 1 if passive else -1)
                self.assertFalse(any(r["passed"] for r in peers.trials(a, b, passive, 0)))
                self.assertTrue(all(r["passed"] for r in peers.trials(a, b, passive, 2)))

    def test_primary_metric_must_strictly_improve_even_when_the_other_improves(self):
        flat = [100] * 21
        growth = [100] + [110] * 20
        dip = [100, 90] + [100] * 19
        for peer, passive in ((growth, True), (dip, False)):
            self.assertFalse(any(r["passed"] for r in peers.trials(flat, peer, passive, 2)))
        self.assertTrue(all(r["passed"] for r in peers.trials(dip, flat, True, 0)))
        self.assertTrue(all(r["passed"] for r in peers.trials(growth, flat, False, 0)))

    def test_second_half_restarts_at_the_shared_midpoint_with_original_weights(self):
        # A 50% ACE allocation drifts to 2/3 at the midpoint. The next dip costs
        # 1.2 points over the full path, but only 0.9 after restarting at the midpoint.
        a = [100] * 10 + [200, 196.4] + [204] * 9
        r = peers.trials(a, [400] * 21, passive=False, budget=1)[1]
        self.assertAlmostEqual(r["loss"], 1.2)
        self.assertEqual((r["passed"], r["early"], r["late"]), (False, True, True))
        # The only drawdown is in the first half.
        a = [100, 90] + [100] * 9 + [101] * 10
        r = peers.trials(a, [400] * 21, passive=True, budget=1)[1]
        self.assertEqual((r["passed"], r["early"], r["late"]), (True, True, False))

    def test_missing_or_invalid_prices_never_generate_trials(self):
        valid = [100] * 21
        self.assertEqual(peers.trials(valid[:-1], valid[:-1], True, 1), [])
        self.assertEqual(peers.trials(valid, valid + [100], False, 1), [])
        for bad in (0, -1, math.inf, -math.inf, math.nan):
            with self.subTest(price=bad):
                invalid = valid.copy()
                invalid[10] = bad
                self.assertEqual(peers.trials(invalid, valid, True, 1), [])
                self.assertEqual(peers.trials(valid, invalid, False, 1), [])


class StudyTests(unittest.TestCase):
    def setUp(self):
        self.read = self.enterContext(patch.object(peers.peer_prices, "read"))
        self.prepare("469150")

    def prepare(self, ticker, window=20):
        _, isin, strategy, _, benchmark = _FUNDS[ticker]
        dates = [f"2026-12-{i:02d}" for i in range(23 - window, 24)]
        self.fund = {
            "fund_id": ticker, "isin": isin, "strategy": strategy, "scope": "public",
            "fund_name": "ACE " + ticker, "benchmark_name": benchmark, "snapshot_date": dates[-1],
            "basket": [], "basket_weight_total": 0, "sources": [], "history_stale": False, "stale": False,
            "market_check": {"listing_id": 1, "market_snapshot_id": "snapshot-id", "audit_id": "audit-id"},
        }
        series = ([100, 98] + [102] * (window - 1), [400] * len(dates), [70] * len(dates))
        self.quotes = {key: {"listing_id": i, "dates": dates.copy(), "prices": prices,
                            "issue": "", "count": len(dates)}
                       for i, (key, prices) in enumerate(zip(peers.identifiers(ticker), series, strict=True), 1)}
        self.read.return_value = self.quotes

    def study(self, window=20, budget=1):
        return peers.study(None, self.fund, window, budget)

    def desk(self):
        src = Mock(scope="public", tickers=[self.fund["fund_id"]])
        src.available.return_value = ["monitor"]
        src.context.return_value = {"fund": self.fund, "run": {"run_id": "monitor-run"}}
        path = Path(self.enterContext(TemporaryDirectory()))
        with patch.object(research_desk, "_remember"), patch.object(research_desk, "_summary"):
            return research_desk.ResearchDesk(src, path)

    def test_ideas_verify_and_freeze_evidence_only_on_request(self):
        desk = self.desk()
        route = "/tuna-farm/desk/ideas"
        data = self.study()
        ref = data["ref"]
        fields = {"title": "가설", "investor_value": "분산", "save_record": True}
        for ref_id in ("P8-469150-20-private-xyz", "P7-469150-private-1-xyz", "P11-469150-private-v1-xyz",
                       "P9-469150-private-v1-xyz"):
            with self.subTest(ref_id=ref_id), self.assertRaisesRegex(ValueError, "분석 근거 ID") as error:
                desk.submit("author", route, {**fields, "study_ref": ref_id})
            self.assertNotIn("private", str(error.exception))
        for extra in ({"study_ref": ref + "a"}, {"study_ref": ref.replace("-1-", "-2-")}, {"study": "invalid"}):
            with self.assertRaises(ValueError):
                desk.submit("author", route, {**fields, **extra})
        self.assertFalse(desk.idea_path.exists())
        first = desk.submit("author", route, {**fields, "study_ref": ref})
        fields["idea_id"] = first["idea_id"]
        self.assertEqual(desk.submit("author", route, {**fields, "study_ref": ""})["version"], 2)
        self.assertFalse(desk.submit("author", route, {**fields, "study_ref": ref})["added"])
        self.fund["stale"] = True
        with self.assertRaises(ValueError):
            desk.submit("author", route, {**fields, "study_ref": ref})
        original, revision = product_ideas.read(desk.idea_path, {"query": ref})["ideas"][0]["versions"]
        self.assertEqual(original["study"], peers.evidence(data))
        self.assertIsNone(revision["study"])
        self.assertIn(ref, desk.get("/finos/desk/ideas", {"query": ref}))

    def test_widgets_share_only_the_example_selection_and_keep_market_series_local(self):
        for key in peers.IDEAS:
            self.prepare(key)
            desk = self.desk()
            params = {"fund_id": key, "peer_id": "market", "study_days": "20", "budget": "1"}
            page = desk.get("/finos/desk/overview", params)
            self.assertIn(self.study()["ref"], page)
            self.assertIn("<polyline", page)
            self.assertIn(peers.proposal(key, self.fund["fund_name"])["title"],
                          desk.get("/finos/desk/ideas", {"fund_id": key}))
            raw = desk.get("/finos/desk/overview", {**params, "raw": "true"})
            self.assertEqual(raw["results"], peers.public_rows(self.study()))
            self.assertNotIn("prices", json.dumps(desk.get("/tuna-farm/desk/overview", params)))
            self.assertFalse(desk.idea_path.exists())
            specs = desk.get("/widgets.json", {})
            self.assertTrue(specs["tuna_farm_desk_ideas"]["disableRetrievalForCopilot"])
            self.assertIn("tuna_farm_desk_ideas", desk.get("/apps.json", {})[0]["groups"][0]["widgetIds"])

    def test_agent_recomputes_both_mandates_and_adds_numeric_results_after_the_model(self):
        ask = self.enterContext(patch.object(research_agent.accounts, "ask", return_value="제안"))
        self.enterContext(patch.object(research_agent.accounts, "status", return_value="connected"))
        for key in ("469150", "494330", "0279G0"):
            self.prepare(key)
            if key == "0279G0":
                next(iter(self.quotes.values())).update(issue="insufficient", count=17, prices=[], dates=[])
            study = self.study()
            study["basket"]["manager"] = "SECRET"
            study["products"][0]["prices"] = [12345.678]
            desk = SimpleNamespace(sources=SimpleNamespace(scope="public"), study=Mock(return_value=study))
            params = {"fund_id": key, "peer_id": "market", "study_days": "20", "budget": "1"}
            desk.displayed = displayed(params)
            widget = {"uuid": "compare", "widget_id": "tuna_farm_desk_overview", "data": "SECRET",
                      "params": [{"name": k, "current_value": v} for k, v in params.items()]}
            req = {"messages": [{"role": "human", "content": "신상품 제안"}], "widgets": {"primary": [widget]},
                   "workspace_state": {"current_dashboard_uuid": DASHBOARD}}
            result = research_agent.answer(desk, "codex", req)
            desk.study.assert_called_once_with(params)
            prompt = ask.call_args.args[1]
            for field in ("SECRET", "12345.678", study["ref"], "https://", "snapshot-id"):
                self.assertNotIn(field, prompt)
            self.assertIn(peers.summary(study), prompt)
            self.assertIn(study["ref"], result)
            for line in peers.result_lines(study):
                self.assertIn(line, result)
            ask.reset_mock()
            widget["params"][-1]["executed_value"] = "2"
            research_agent.answer(desk, "codex", req)
            widget["params"].pop()
            research_agent.answer(desk, "codex", req)
            ask.assert_not_called()

    def test_all_pilot_mappings_and_mandates(self):
        expected = {
            "469150": ("091160", "DRAM.BATS"), "446770": ("390390", "SMH.XNAS"),
            "0279G0": ("490090", "MAGS.BATS"), "0252V0": ("0224D0", "SOXX.XNAS"),
            "483340": ("485690", "SKYY.XNAS"), "483320": ("479620", "SEMI.ARCX"),
            "483330": ("0041D0", "CHAT.ARCX"), "0127P0": ("494410", "CGGR.ARCX"),
            "494330": ("472720", "SYLD.BATS"), "0221Z0": ("463050", "XBI.ARCX"),
        }
        self.assertEqual(set(peers.catalog()), set(expected))
        for ticker, (kr, us) in expected.items():
            with self.subTest(ticker=ticker):
                self.prepare(ticker)
                result = self.study()
                self.assertFalse(result["issue"])
                products = result["products"]
                self.assertEqual([p["id"] for p in products], [ticker + ".XKRX", kr + ".XKRX", us])
                self.assertEqual([p["currency"] for p in products], ["KRW", "KRW", "USD"])
                self.assertTrue(all(p["url"].startswith("https://") for p in products))
                passive = self.fund["strategy"] == "passive"
                self.assertAlmostEqual(result["trials"][1]["gain"], -1 if passive else 1)

    def test_invalid_requests_do_not_access_prices(self):
        for key, value in (("fund_id", "0155M0"), ("scope", "private"), ("isin", "wrong"), ("strategy", "active")):
            with self.subTest(field=key), patch.dict(self.fund, {key: value}), self.assertRaises(ValueError):
                self.study()
        for window, budget in ((15, 1), (20, -1), (20, 3)):
            with self.assertRaises(ValueError):
                self.study(window, budget)
        self.read.assert_not_called()

    def test_short_history_shows_prices_without_a_verdict(self):
        self.prepare("0279G0", window=10)
        result = self.study(window=10)
        self.assertTrue(result["issue"])
        self.assertEqual(result["trials"], [])
        self.assertAlmostEqual(result["products"][0]["return"], 2)

    def test_foreign_coverage_is_optional_but_domestic_dates_and_identity_must_match(self):
        a, b, c = self.quotes.values()
        initial = self.study()
        missing = {"prices": [], "dates": [], "count": 0, "issue": "no coverage"}
        with patch.dict(c, missing):
            result = self.study()
            self.assertEqual(result["trials"], initial["trials"])
            self.assertNotIn("return", result["products"][2])
        for target, changes in ((b, missing), (b, {"dates": ["2026-12-02"] + b["dates"][1:]}),
                                (a, {"listing_id": 2}), (self.fund, {"stale": True}),
                                (self.fund, {"history_stale": True})):
            with self.subTest(changes=changes), patch.dict(target, changes):
                result = self.study()
                self.assertTrue(result["issue"])
                self.assertEqual(result["trials"], [])

    def test_evidence_preserves_the_exact_study_and_all_attempts(self):
        result = self.study()
        saved = peers.evidence(result)
        self.assertEqual(saved, peers.evidence(self.study()))
        for field in ("ref", "version", "start", "day", "rule", "audit", "snapshot"):
            self.assertIn(result[field], saved)
        for product in result["products"]:
            for field in ("id", "name", "url", "terms"):
                self.assertIn(product[field], saved)
        for trial in result["trials"]:
            self.assertIn(f'{trial["weight"]}%', saved)
            self.assertIn(f'{trial["return"]:+.2f}%', saved)
            self.assertIn(f'{trial["loss"]:.2f}%', saved)
        self.assertNotEqual(result["ref"], self.study(budget=2)["ref"])
        self.fund["market_check"]["audit_id"] = "other-audit"
        self.assertNotEqual(result["ref"], self.study()["ref"])

    def test_failed_release_exposes_neither_local_path_nor_performance(self):
        self.read.side_effect = OSError("PRIVATE/location.sqlite")
        result = self.study()
        self.assertTrue(result["issue"])
        self.assertEqual(result["trials"], [])
        for product in result["products"]:
            self.assertNotIn("return", product)
            self.assertNotIn("loss", product)
        self.assertNotIn("PRIVATE", peers.evidence(result) + json.dumps(peers.public_rows(result)))

    def test_public_projection_excludes_local_metadata_and_price_series(self):
        for quote in self.quotes.values():
            quote.update(fee_pct=7.6543, fee_as_of="2026-11-02")
        result = self.study()
        result["basket"]["notes"] = "PRIVATE"
        result["journal"] = "PRIVATE"
        for product in result["products"]:
            product.update(notes="PRIVATE", prices=[12345.678], dates=["2026-11-01"])
        rows = peers.public_rows(result)
        self.assertEqual(len(rows), 3)
        for row, product in zip(rows, result["products"], strict=True):
            for field in ("name", "code", "url", "method"):
                self.assertIn(product[field], row.values())
            self.assertIn(peers.summary(result), row.values())
        serialized = json.dumps(rows, ensure_ascii=False)
        for token in ("PRIVATE", "12345.678", "2026-11-01", "7.6543", "2026-11-02",
                      result["snapshot"], result["audit"], result["ref"]):
            self.assertNotIn(token, serialized)
