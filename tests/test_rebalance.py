import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from tuna_farm.__main__ import main
from tuna_farm.analysis import analyze
from tuna_farm.journal import record, record_openbb, records, register_run
from tuna_farm.rebalance import replay
from tuna_farm.rebalance_demo import demo_case
from tuna_farm.report import render


def example(name):
    path = Path(__file__).resolve().parents[1] / "examples" / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


class RebalanceTests(unittest.TestCase):
    def setUp(self):
        self.data = example("rebalance")

    def test_demo_reconciles(self):
        result = analyze(self.data)
        self.assertFalse(result["warnings"] or result["checks_failed"])
        self.assertAlmostEqual(result["index"]["one_way_turnover"], 0.45)
        self.assertEqual([r["action"] for r in result["index"]["rows"]],
                         ["reweight", "deletion", "addition"])
        market = result["market"]
        self.assertEqual(market["summary"]["covered_weight"], 1)
        self.assertAlmostEqual(market["rows"][2]["days_to_trade_change"], 1)
        self.assertAlmostEqual(market["summary"]["stress_max_days_to_trade"], 3)
        costs = result["execution"]["totals"]
        self.assertEqual(costs["estimated_cost"], 90_000)
        self.assertEqual(costs["realized_cost"], 48_000)
        self.assertEqual(costs["cost_variance_nav_bps"], -4.2)
        self.assertEqual(costs["reconciliation_residual"], 0)
        self.assertAlmostEqual(result["tracking"]["difference_bps"], -5.0116)
        self.assertAlmostEqual(result["tracking"]["annual_error_bps"], 126 ** 0.5)
        self.assertIn("합성 예시", render(result))

    def test_no_backdating(self):
        self.data["context"]["phase"] = "forecast"
        with self.assertRaises(ValueError):
            analyze(self.data)
        self.data["context"]["as_of"] = "2026-12-03T16:00:00+09:00"
        with self.assertRaises(ValueError):
            analyze(self.data)
        self.data["context"].update(phase="announcement", as_of="2026-12-04T16:00:00+09:00")
        index = self.data["index"]
        index["prior_drifted"]["available_at"] = index["forecast"]["available_at"]
        index["effective"]["available_at"] = index["announced"]["available_at"]
        result = analyze(self.data)
        self.assertEqual(result["index"]["target"], "announced")
        self.assertNotIn("corrected", result["index"]["sources"])
        self.assertNotIn("effective", result["index"]["sources"])
        self.assertEqual(set(result["checks_failed"]), {"execution", "market", "tracking"})

    def test_bad_index_preserves_independent_sections(self):
        index = self.data["index"]
        del index["effective"]["weights"]["BBB"]  # even though remaining weights sum to 1
        result = analyze(self.data)
        self.assertEqual(set(result["checks_failed"]), {"index"})
        self.assertIn("판단 보류", render(result))
        self.assertIn("execution", result)
        self.assertNotIn("index", result)

    def test_evidence_allows_only_dated_references(self):
        ctx = self.data["context"]
        source = {"source_ref": "notice", "observed_at": ctx["effective_at"],
                  "available_at": ctx["as_of"]}
        ctx["evidence"] = [source]
        self.assertFalse(analyze(self.data)["checks_failed"])
        source["payload"] = "do not write raw material to the result"
        with self.assertRaises(ValueError):
            analyze(self.data)
        del source["payload"]
        source["available_at"] = "2026-12-16T00:00:00Z"
        with self.assertRaises(ValueError):
            analyze(self.data)

    def test_contradictory_sources(self):
        self.data["index"]["corrected"]["available_at"] = "2026-12-01T10:00:00Z"
        self.data["execution"]["estimate_frozen_at"] = "2026-12-11T15:00:00+09:00"
        self.data["tracking"]["benchmark_id"] = "wrong-variant"
        result = analyze(self.data)
        self.assertEqual(set(result["checks_failed"]), {"index", "tracking", "execution"})
        self.assertIn("market", result)

    def test_tracking_alignment_and_single_observation(self):
        tracking = self.data["tracking"]
        tracking["index_returns"][1]["start_at"] = "2026-12-11T15:31:00+09:00"
        self.assertIn("tracking", analyze(self.data)["checks_failed"])
        tracking["nav_returns"].pop()
        tracking["index_returns"].pop()
        result = analyze(self.data)
        self.assertAlmostEqual(result["tracking"]["difference_bps"], -2)
        self.assertIsNone(result["tracking"]["annual_error_bps"])
        self.assertTrue(result["warnings"])

    def test_cli_immutable_runs_and_failures(self):
        with TemporaryDirectory() as folder, redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            workspace = Path(folder)
            source = workspace / "event.json"
            args = ["analyze", str(source), "--out", folder, "--db", str(workspace / "test.db")]
            source.write_text(json.dumps(self.data))
            self.assertEqual(main(args), 0)
            self.assertEqual(main(args), 0)
            self.data["market"]["basket"][0]["weight"] = 0.9
            source.write_text(json.dumps(self.data))
            self.assertEqual(main(args), 1)
            self.data["run_id"] = "revision"
            source.write_text(json.dumps(self.data))
            self.assertEqual(main(args), 2)
            output = (workspace / "revision" / "review.md").read_text(encoding="utf-8")
            self.assertIn("검증 실패", output)
            self.assertIn("체결 비용 평가", output)
            source.write_text('{"run_id":1,"run_id":2}')
            self.assertEqual(main(args), 1)


class JournalTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "log.sqlite"
        self.result = analyze(example("rebalance"))
        register_run(self.db, self.result)
        record(self.db, example("resource"))

    def test_catalog_note_and_independent_review(self):
        self.assertTrue(record(self.db, example("note")))
        self.assertFalse(record(self.db, example("note")))
        self.assertTrue(record(self.db, example("review")))
        case = records(self.db, case_id="DEMO-202612")
        self.assertEqual([r["kind"] for r in case], ["run", "note", "review"])
        resources = records(self.db, owner="demo-pm", kind="resource")
        self.assertEqual(case[1]["resource_ids"], [resources[0]["id"]])
        with self.assertRaises(ValueError):
            record(self.db, example("note") | {"finding": "overwrite"})
        for owner in ("demo-pm", "demo-pm ", " DEMO-PM"):
            with self.subTest(owner=owner), self.assertRaisesRegex(ValueError, "independent reviewer"):
                record(self.db, example("review") | {"id": "other", "owner": owner})
        self.assertEqual(len(records(self.db, kind="review")), 1)

    def test_case_export_checks_run_identity_and_retains_history(self):
        record(self.db, example("note"))
        record(self.db, example("review"))
        base = self.db.parent
        folder = base / self.result["run_id"]
        folder.mkdir()
        report = folder / "result.json"
        report.write_text(json.dumps(self.result))
        target = base / "summary.md"
        args = ["case", self.result["case_id"], "--db", str(self.db),
                "--reports", str(base), "--out", str(target)]
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(main(args), 0)
            content = target.read_text(encoding="utf-8")
            for expected in ("-4.20 bp", "demo-liquidity-v1", "다른 설명", "판단 보류"):
                self.assertIn(expected, content)
            report.write_text(json.dumps(self.result | {"case_id": "other-case"}))
            self.assertEqual(main(args), 1)
            self.assertEqual(content, target.read_text(encoding="utf-8"))

    def test_missing_refs_wrong_case_and_unknown_fields(self):
        for extra in ({"source_refs": ["unseen"]}, {"resource_ids": ["missing"]},
                      {"messages": []}, {"run_id": "wrong"}, {"case_id": "foreign"}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                record(self.db, example("note") | extra)
        self.result["run_id"] = "different-event"
        self.result["context"]["effective_at"] = "2026-12-12T15:30:00+09:00"
        with self.assertRaises(ValueError):
            register_run(self.db, self.result)
        self.assertFalse(records(self.db, kind="note"))

    def test_openbb_final_turn_with_trading_r1_evidence(self):
        draft = example("note")
        text = {k: draft[k] for k in ("finding", "hypothesis", "counterargument",
                                      "next_check", "source_refs")}
        message = {"type": "message", "role": "assistant",
                   "content": [{"type": "output_text", "text": json.dumps(text)}]}
        args = {
            "request": {"messages": [{"role": "human", "content": "private input"}]},
            "response": {"output": [message], "status": "completed", "model": "fixture",
                         "id": "resp-test", "instructions": "private instructions"},
            "trading_r1": {"session_id": "sample", "id": "e2", "inputs": ["e1"],
                           "tool": "quote", "recorded_at": "2026-12-15T00:00:00Z",
                           "args": {"raw": "private data"}, "output": "private tool"},
            "note_id": "agent-note", "run_id": draft["run_id"], "owner": draft["owner"],
            "prompt_version": "v1", "turn_id": "test-1",
        }
        self.assertTrue(record_openbb(self.db, **args))
        self.assertFalse(record_openbb(self.db, **args))
        args["note_id"] = "different"
        with self.assertRaises(ValueError):
            record_openbb(self.db, **args)
        notes = records(self.db, kind="note")
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["trading_r1"]["inputs"], ["e1"])
        self.assertNotIn("private", json.dumps(notes))


class AceReplayTests(unittest.TestCase):
    """Use only pilot identifiers and synthetic stage files. No external sources or accounts."""

    @staticmethod
    def sample(ticker="0155M0"):
        isin, strategy, benchmark = {
            "0155M0": ("KR70155M0001", "passive", "SOLSN10P-KRW"),
            "0087F0": ("KR70087F0003", "active", "SOLCNT2P-KRW"),
            "435040": ("KR7435040001", "passive", "BGSILTP-KRW"),
        }[ticker]
        fund = {"fund_id": ticker, "isin": isin, "strategy": strategy, "currency": "KRW",
                "benchmark_id": benchmark, "fund_name": "가상 " + ticker}
        return fund, demo_case(fund)

    def test_frozen_forecast_can_be_reviewed_before_later_files_arrive(self):
        fund, case = self.sample()
        case["runs"] = case["runs"][:1]
        forecast, = replay(case, fund)
        self.assertEqual(set(forecast["index"]["sources"]), {"prior_drifted", "forecast"})
        self.assertEqual(forecast["index"]["target"], "forecast")
        self.assertFalse({"execution", "market", "tracking"} & forecast.keys())

    def test_four_dated_runs_for_each_mandate(self):
        for ticker in ("0155M0", "0087F0", "435040"):
            with self.subTest(ticker=ticker):
                fund, case = self.sample(ticker)
                reports = replay(case, fund)
                self.assertEqual([r["context"]["phase"] for r in reports],
                                 ["forecast", "announcement", "implementation", "post"])
                self.assertEqual([r["index"]["target"] for r in reports],
                                 ["forecast", "announced", "effective", "effective"])
                self.assertEqual({r["case_id"] for r in reports}, {case["case_id"]})
                self.assertEqual(len({r["run_id"] for r in reports}), 4)
                self.assertFalse(any(r["checks_failed"] for r in reports))
                forecast, announced, implementation, post = reports
                self.assertNotIn("corrected", announced["index"]["sources"])
                self.assertIn("corrected", implementation["index"]["sources"])
                self.assertEqual(implementation["market"], post["market"])
                self.assertEqual(implementation["execution"]["status"], "unverified")
                self.assertEqual(post["execution"]["totals"]["reconciliation_residual"], 0)
                self.assertAlmostEqual(post["index"]["one_way_turnover"], .24)
                self.assertAlmostEqual(post["market"]["summary"]["trade_coverage"], 1)
                self.assertAlmostEqual(post["market"]["summary"]["stress_max_days_to_trade"],
                                       2 * post["market"]["summary"]["max_days_to_trade"])
                target = forecast["portfolio"]["summary"]["target_turnover"]
                if fund["strategy"] == "active":
                    self.assertAlmostEqual(target, .19)
                    self.assertAlmostEqual(post["tracking"]["difference_bps"], 29.98934)
                else:
                    self.assertIsNone(target)
                    self.assertAlmostEqual(post["tracking"]["difference_bps"], -4.02715016)

    def test_active_forecast_cannot_infer_manager_targets(self):
        fund, case = self.sample("0087F0")
        case["runs"] = case["runs"][:1]
        for row in case["runs"][0]["portfolio"]["rows"]:
            del row["target_weight"]
        forecast, = replay(case, fund)
        self.assertIsNone(forecast["portfolio"]["summary"]["target_turnover"])
        self.assertTrue(all(r["target_gap"] is None for r in forecast["portfolio"]["rows"]))

    def test_manager_proposal_without_index_calendar(self):
        fund, case = self.sample("0087F0")
        case.pop("note")
        case["runs"] = case["runs"][:1]
        run = case["runs"][0]
        del run["index"]
        run["context"]["phase"] = "monitor"
        for field in ("announcement_at", "effective_at"):
            del run["context"][field]
        review, = replay(case, fund)
        self.assertNotIn("index", review)
        self.assertAlmostEqual(review["portfolio"]["summary"]["target_turnover"], .19)
        self.assertEqual(review["context"]["phase"], "monitor")

    def test_pilot_identity_and_each_stage_must_agree(self):
        for field, value in (("isin", "wrong"), ("fund_id", "0087F0"), ("strategy", "active"),
                             ("benchmark_id", "different-variant"), ("currency", "USD")):
            fund, case = self.sample()
            case[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                replay(case, fund)
        for field, value in (("fund_id", "0087F0"), ("strategy", "active"), ("data_kind", "historical"),
                             ("benchmark_id", "different-variant"), ("currency", "USD"),
                             ("announcement_at", "2026-10-20T16:01:00+09:00")):
            fund, case = self.sample()
            case["runs"][2]["context"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                replay(case, fund)

    def test_distinct_ids_ordered_stages_and_cutoffs(self):
        for mutate in (lambda runs: runs[1].update(run_id=runs[0]["run_id"]),
                       lambda runs: runs[2].update(case_id="other"),
                       lambda runs: runs.pop(1),
                       lambda runs: runs[0]["context"].update(as_of=runs[0]["context"]["announcement_at"]),
                       lambda runs: runs[2]["context"].update(as_of=runs[-1]["context"]["as_of"])):
            fund, case = self.sample()
            mutate(case["runs"])
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                replay(case, fund)

    def test_later_stage_cannot_rewrite_an_earlier_version(self):
        for key in ("prior_drifted", "forecast", "announced", "corrected", "effective"):
            fund, case = self.sample()
            weights = case["runs"][-1]["index"][key]["weights"]
            weights["SIM-A"], weights["SIM-B"] = weights["SIM-B"], weights["SIM-A"]
            with self.subTest(key=key), self.assertRaises(ValueError):
                replay(case, fund)

    def test_unknown_index_fields_cannot_bypass_the_mandate(self):
        for key, value in (("benchmark_id", "different-variant"), ("currency", "USD"),
                           ("other_file", {"weights": {"FOREIGN": 1}})):
            fund, case = self.sample()
            case["runs"][0]["index"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                replay(case, fund)

    def test_index_union_requires_exact_ids_and_explicit_zeroes(self):
        for mutate in (lambda weights: weights.pop("SIM-C"), lambda weights: weights.pop("CASH"),
                       lambda weights: weights.update(OTHER=weights.pop("SIM-C")),
                       lambda weights: weights.update({"SIM-A": .50})):
            fund, case = self.sample()
            case["runs"] = case["runs"][:1]
            mutate(case["runs"][0]["index"]["forecast"]["weights"])
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                replay(case, fund)

    def test_forecasts_exclude_later_versions_and_post_trade_results(self):
        for key in ("announced", "corrected", "effective", "execution", "tracking"):
            fund, case = self.sample()
            forecast, *_, post = case["runs"]
            if key in post["index"]:
                forecast["index"][key] = post["index"][key]
            else:
                forecast[key] = post[key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                replay(case, fund)

    def test_matching_market_files_still_need_signed_order_reconciliation(self):
        for factor in (-1, 2):
            fund, case = self.sample()
            for run in case["runs"][2:]:
                run["market"]["basket"][0]["trade_value"] *= factor
            with self.subTest(factor=factor), self.assertRaises(ValueError):
                replay(case, fund)

    def test_post_trade_does_not_reprice_or_resize_frozen_orders(self):
        for mutate in (lambda x: x.update(estimate_frozen_at="2026-10-21T11:01:00+09:00"),
                       lambda x: x["orders"][0].update(estimated_cost_bps=22),
                       lambda x: x["orders"][0].update(quantity=120, reference_price=25000)):
            fund, case = self.sample()
            mutate(case["runs"][-1]["execution"])
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                replay(case, fund)

    def test_partial_fill_differs_from_missing_feed(self):
        fund, case = self.sample("435040")
        partial = replay(case, fund)[-1]["execution"]
        self.assertEqual(partial["status"], "partial")
        self.assertGreater(partial["orders"][-1]["unfilled_quantity"], 0)
        self.assertLess(partial["totals"]["matched_estimated_cost"], partial["totals"]["estimated_cost"])
        case["runs"][-1]["execution"].update(fills=[], fills_complete=False)
        unknown = replay(case, fund)[-1]["execution"]
        self.assertEqual(unknown["status"], "unverified")
        self.assertTrue(all(r["unfilled_quantity"] is None for r in unknown["orders"]))
        self.assertIsNone(unknown["totals"]["realized_cost"])

    def test_post_returns_require_exact_basis_and_an_interval_spanning_effectiveness(self):
        for wrong_basis in (True, False):
            fund, case = self.sample()
            tracking = case["runs"][-1]["tracking"]
            if wrong_basis:
                tracking["basis"] = "total"
            else:
                for field in ("nav_returns", "index_returns"):
                    tracking[field] = tracking[field][-1:]
            with self.subTest(wrong_basis=wrong_basis), self.assertRaises(ValueError):
                replay(case, fund)
