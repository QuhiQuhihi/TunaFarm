"""Only synthetic monetary amounts and records. No issuer files required."""

import json
import unittest
from copy import deepcopy
from statistics import stdev

from tuna_farm.fund_records import review_records

DATES = ["2026-12-21", "2026-12-22", "2026-12-23"]
TIMES = [d + "T15:30:00+09:00" for d in DATES]
NAMES = {"A": "Equity A", "B": "Equity B", "CASH": "Cash"}


def section(role, **kwargs):
    return {"source_ref": "test-" + role, "version": "v1", "observed_at": TIMES[-1],
            "effective_at": TIMES[-1], "available_at": DATES[-1] + "T18:30:00+09:00", **kwargs}


def sample(active=False):
    case = {"schema": "fund-records-v1", "strategy": "active" if active else "passive",
            "fund_id": "0087F0" if active else "0155M0", "isin": "KR70087F0003" if active else "KR70155M0001",
            "currency": "KRW", "benchmark_id": "SOLCNT2P-KRW" if active else "SOLSN10P-KRW",
            "snapshot_date": DATES[-1]}
    base = {**case, "as_of": DATES[-1] + "T19:00:00+09:00",
            "nav": [{"date": d, "nav": v, "market_price": 1000000} for d, v in zip(DATES, (100, 110, 50), strict=True)]}
    case["holdings"] = section("positions", net_assets=10000, shares_outstanding=200, rows=[
        {"security_id": k, "name": NAMES[k], "sector": "Tech", "issuer_id": k, "market_value": value}
        for k, value in [("A", 9000), ("B", 0)]])
    case["cash"] = section("cash", amount=1000)
    case["benchmark"] = section("benchmark", rows=[
        {"security_id": k, "benchmark_weight": weight} for k, weight in [("A", .6), ("B", .4), ("CASH", 0)]])
    case["tracking"] = section(
        "returns", basis="price", frequency="daily", periods_per_year=252,
        calendar=[{"at": t, "benchmark_level": v} for t, v in zip(TIMES, [100, 101, 103], strict=True)],
        rows=[{"start_at": TIMES[0], "end_at": TIMES[1], "nav_return": .1,
               "benchmark_return": .01, "split_ratio": 1, "distribution": 0},
              {"start_at": TIMES[1], "end_at": TIMES[2], "nav_return": -1 / 11,
               "benchmark_return": 2 / 101, "split_ratio": 2, "distribution": 0}])
    case["attribution"] = section(
        "contribution", start_at=TIMES[0], end_at=TIMES[-1], basis="price", no_distributions=True,
        rows=[{"security_id": sid, "name": NAMES[sid], "sector": "Cash" if sid == "CASH" else "Tech",
               "fund_weight": fw, "benchmark_weight": bw, "total_return": ret}
              for sid, fw, bw, ret in [("A", .5, .3, .1), ("B", .5, .7, -.1), ("CASH", 0, 0, 0)]])
    return base, case


class FundRecordTests(unittest.TestCase):
    def test_distinguishes_sampling_from_unexplained_drift(self):
        base, case = sample()
        case["manager"] = section("pm", rows=[{"security_id": "B", "rationale": "Documented sampling"}])
        original = deepcopy(case)
        result = review_records(base, case)
        self.assertEqual(case, original)
        self.assertEqual(result["sampling"], [{"security_id": "B", "reason": "Documented sampling"}])
        self.assertEqual(result["unexplained_drift_ids"], ["A", "CASH"])
        self.assertEqual(result["positions"]["summary"]["cash_weight"], .1)
        self.assertEqual(result["positions"]["summary"]["active_share"], .4)
        self.assertEqual(len(result["sources"]), 6)
        self.assertEqual(result["missing_fund_weight"], 0)
        self.assertEqual(result["missing_benchmark_weight"], 0)
        self.assertIsNone(result["positions"]["summary"]["target_turnover"])
        json.dumps(result, allow_nan=False)

    def test_active_never_substitutes_benchmark_for_target(self):
        base, case = sample(active=True)
        self.assertIsNone(review_records(base, case)["positions"]["summary"]["target_turnover"])
        case["manager"] = section("pm", rows=[
            {"security_id": k, "rationale": "Synthetic thesis", "target_weight": t}
            for k, t in [("A", .8), ("B", .15), ("CASH", .05)]])
        result = review_records(base, case)
        self.assertEqual(result["manager"], case["manager"]["rows"])
        self.assertEqual(result["positions"]["summary"]["target_turnover"], .15)
        self.assertEqual(result["positions"]["rows"][0]["target_gap"], -.1)
        case["manager"]["rows"][0].pop("target_weight")
        with self.assertRaises(ValueError):
            review_records(base, case)

    def test_partial_evidence_survives_without_inventing_cash_or_weights(self):
        base, case = sample()
        case["holdings"]["rows"].pop()
        result = review_records(base, case)
        self.assertEqual(result["unresolved_ids"], ["B"])
        self.assertIsNone(result["positions"])
        case["benchmark"]["rows"].pop(1)
        result = review_records(base, case)
        self.assertEqual(result["missing_benchmark_weight"], .4)
        self.assertIsNone(result["positions"])
        case.pop("benchmark")
        result = review_records(base, case)
        self.assertEqual(result["cash"], 1000)
        self.assertIsNone(result["missing_benchmark_weight"])
        self.assertEqual(len(result["holdings"]), 1)
        case.pop("cash")
        result = review_records(base, case)
        self.assertEqual(result["missing_fund_weight"], .1)
        self.assertIsNone(result["cash"])
        self.assertIsNotNone(result["tracking"])
        self.assertIsNone(review_records(base, None)["tracking"])

    def test_rejects_crossed_fund_class_or_benchmark_and_wrong_currency(self):
        base, case = sample()
        for key in ("fund_id", "strategy", "isin", "currency", "snapshot_date", "benchmark_id", "schema"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                review_records(base, {**case, key: "wrong"})

    def test_source_date_version_and_arithmetic_guards(self):
        for field, value in (("effective_at", TIMES[1]), ("observed_at", TIMES[0]), ("source_ref", "user/key"),
                             ("version", ""), ("available_at", "2026-12-24T09:00:00+09:00"),
                             ("available_at", TIMES[1]), ("net_assets", 9999), ("shares_outstanding", 199)):
            base, case = sample()
            case["holdings"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                review_records(base, case)

    def test_invalid_zero_duplicate_or_excess_data(self):
        for mutator in (lambda c: c["cash"].update(amount=1001), lambda c: c["cash"].update(amount=False),
                        lambda c: c["holdings"]["rows"][0].update(market_value=float("nan")),
                        lambda c: c["benchmark"]["rows"][0].update(benchmark_weight=.61),
                        lambda c: c["benchmark"]["rows"][0].update(benchmark_weight=None),
                        lambda c: c["benchmark"]["rows"][0].update(security_id="b"),
                        lambda c: c["holdings"]["rows"][0].update(security_id="CASH")):
            base, case = sample()
            mutator(case)
            with self.assertRaises(ValueError):
                review_records(base, case)

    def test_price_tracking_split_cumulative_returns_and_starting_attribution(self):
        for active in (True, False):
            base, case = sample(active)
            result = review_records(base, case)
            tracking = result["tracking"]
            self.assertAlmostEqual(tracking["difference_bps"], -300)
            expected = stdev([.09, -1 / 11 - 2 / 101]) * 252 ** .5 * 10000
            self.assertAlmostEqual(tracking["annual_error_bps"], expected)
            summary = result["attribution"]["summary"]
            self.assertAlmostEqual(summary["explained_bps"], 400)
            self.assertAlmostEqual(summary["residual_bps"], -700)
            case["tracking"]["rows"][0]["distribution"] = 1
            payout = review_records(base, case)
            self.assertAlmostEqual(payout["tracking"]["difference_bps"], -300)
            self.assertEqual(payout["actions"][0]["distribution"], 1)
            self.assertEqual(payout["actions"][1]["split_ratio"], 2)
            self.assertTrue(any("reinvestment" in issue for issue in payout["issues"]))
            self.assertIsNone(payout["attribution"])

    def test_rejects_mixed_valuation_times_and_invalid_daily_annualization(self):
        base, case = sample()
        for periods in (1, 367):
            case["tracking"]["periods_per_year"] = periods
            with self.assertRaises(ValueError):
                review_records(base, case)
        base, case = sample()
        for time, valid in (("06:30:00Z", True), ("00:01:00+09:00", False)):
            stamp = DATES[1] + "T" + time
            track = case["tracking"]
            track["calendar"][1]["at"] = track["rows"][0]["end_at"] = track["rows"][1]["start_at"] = stamp
            if valid:
                self.assertIsNotNone(review_records(base, case)["tracking"])
            else:
                with self.assertRaisesRegex(ValueError, "valuation time"):
                    review_records(base, case)

    def test_rejects_ambiguous_opening_ids(self):
        base, case = sample()
        case["attribution"]["rows"][1]["security_id"] = "a"
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            review_records(base, case)

    def test_rejects_calendar_gaps_bad_split_basis_and_wrong_start(self):
        for mutate in (lambda c: c["tracking"]["calendar"].pop(1),
                       lambda c: c["tracking"]["rows"][1].update(split_ratio=1),
                       lambda c: c["tracking"]["rows"][0].update(start_at=TIMES[1]),
                       lambda c: c["tracking"]["rows"][0].pop("distribution"),
                       lambda c: c["tracking"]["rows"][0].update(benchmark_return=.011),
                       lambda c: c["tracking"].update(basis="total"),
                       lambda c: c["attribution"].update(start_at=TIMES[1])):
            base, case = sample()
            mutate(case)
            with self.assertRaises(ValueError):
                review_records(base, case)
        base, case = sample()
        base["nav"].pop(1)
        with self.assertRaises(ValueError):
            review_records(base, case)
