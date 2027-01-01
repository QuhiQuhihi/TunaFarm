"""Synthetic sessions for the read-only stock and ETF activity review."""
import json
import unittest
from datetime import date, timedelta

from tuna_farm.history_window import analyze_window


def quotes(*volumes):
    return [
        {"trade_date": (date(2026, 1, 1) + timedelta(days=i)).isoformat(),
         "open": 10, "high": 11, "low": 9, "close": 10, "adjusted_close": 5,
         "adjustment_factor": 0.5, "volume": volume, "flags": int(volume == 0), "source_id": 1}
        for i, volume in enumerate(volumes)
    ]


def review(rows, lookback=2, *, splits=(), covered=True):
    report = analyze_window(rows, lookback=lookback, split_dates=list(splits), split_covered=covered)
    json.dumps(report, allow_nan=False)
    return report


class HistoryWindowTests(unittest.TestCase):
    def test_count_includes_selected_session_baseline_excludes_it(self):
        for zeros in (1, 8):
            with self.subTest(zeros=zeros):
                rows = quotes(0, *([4] * (20 - zeros)), *([0] * zeros))
                report = review(rows, 20)
                self.assertEqual(report["status"], "review")
                self.assertEqual(report["zero_volume_days"], zeros)
                self.assertEqual(report["last_positive_date"], rows[-1-zeros]["trade_date"])
                self.assertEqual(report["valid_sessions"], 20)
                self.assertEqual(report["vs_prior_mean"], 0)
                self.assertEqual(report["vs_prior_median"], 0)
                self.assertEqual(report["observations"][-1]["status"], "reference")
                self.assertFalse(report["observations"][-1]["adjusted_close_usable"])

    def test_reference_ratios_using_invented_volumes(self):
        for spike, latest, ratios in [(11373, 219, (0.33, 2.19)), (382, 97, (0.85, 0.97))]:
            with self.subTest(spike=spike):
                rows = quotes(*([100] * 19), spike, latest)
                rows[-1].update(flags=32, source_id=6)
                report = review(rows, 20)
                self.assertEqual(report["status"], "ok")
                self.assertEqual(report["issues"], [])
                self.assertEqual(report["prior_start"], rows[0]["trade_date"])
                self.assertEqual(report["window_start"], rows[1]["trade_date"])
                self.assertEqual(report["prior_end"], rows[-2]["trade_date"])
                self.assertEqual(report["as_of_date"], rows[-1]["trade_date"])
                self.assertEqual(report["observations"][-1]["source_id"], 6)
                self.assertEqual(tuple(round(report[k], 2) for k in ("vs_prior_mean", "vs_prior_median")), ratios)

    def test_gap_does_not_become_zero_or_shorten_baseline(self):
        rows = quotes(2, 4, 6)
        rows[1] = {"trade_date": rows[1]["trade_date"]}
        report = review(rows)
        self.assertEqual(report["observations"][1]["status"], "missing")
        self.assertEqual(report["status"], "unresolved")
        self.assertEqual(report["zero_volume_days"], 0)
        self.assertEqual(report["valid_prior_sessions"], 1)
        self.assertEqual(report["valid_sessions"], 1)
        self.assertIsNone(report["vs_prior_mean"])
        self.assertIsNone(report["prior_mean"])

    def test_missing_latest_never_replaced_by_previous_observation(self):
        for value in (None, -1, "0", True, float("inf"), float("nan")):
            with self.subTest(value=value):
                rows = quotes(0.5, 1, value)
                report = review(rows)
                self.assertEqual(report["prior_median"], 0.75)
                self.assertIsNone(report["vs_prior_median"])
                self.assertEqual(report["last_positive_date"], rows[1]["trade_date"])
                self.assertEqual(report["zero_volume_days"], 0)
                self.assertEqual(report["status"], "unresolved")

    def test_zero_denominator_affects_only_its_ratio(self):
        r = review(quotes(0, 0, 6, 10), 3)
        self.assertEqual(r["prior_median"], 0)
        self.assertEqual(r["vs_prior_mean"], 5)
        self.assertIsNone(r["vs_prior_median"])
        self.assertEqual(r["status"], "unresolved")
        r = review(quotes(0, 0, 0))
        self.assertIsNone(r["vs_prior_mean"])
        self.assertIsNone(r["last_positive_date"])

    def test_adjustment_or_listing_warnings_do_not_discard_raw_volume(self):
        for bit in (4, 8, 16, 128):
            with self.subTest(bit=bit):
                rows = quotes(2, 4, 6)
                rows[-1]["flags"] = bit
                report = review(rows)
                current = report["observations"][-1]
                self.assertEqual(report["status"], "review")
                self.assertEqual(report["vs_prior_mean"], 2)
                self.assertEqual(current["adjusted_close_usable"], bit in (8, 16))
                self.assertEqual(current["adjusted_close"], 5)
                self.assertEqual(current["close"], 10)
        rows[-1].update(flags=0, adjusted_close=None)
        self.assertFalse(review(rows)["observations"][-1]["adjusted_close_usable"])

    def test_disputed_rows_preserve_evidence_but_withhold_comparisons(self):
        for change in ({"flags": 1}, {"flags": 2}, {"flags": 64}, {"flags": 256},
                       {"flags": -1}, {"flags": False}, {"flags": None}, {"source_id": None},
                       {"low": 10.5}, {"high": 0}, {"open": float("inf")}, {"close": -1},
                       {"volume": 0, "flags": 0}):
            with self.subTest(change=change):
                rows = quotes(2, 4, 6)
                rows[0].update(change)
                report = review(rows)
                self.assertEqual(report["observations"][0]["status"], "disputed")
                self.assertEqual(report["observations"][0]["volume"], rows[0]["volume"])
                self.assertFalse(report["observations"][0]["volume_usable"])
                self.assertIsNone(report["vs_prior_median"])

    def test_split_or_unknown_history_blocks_incomparable_units(self):
        rows = quotes(2, 0, 4)
        for options in ({"splits": ["2026-01-02"]}, {"covered": False}):
            with self.subTest(options=options):
                report = review(rows, **options)
                self.assertEqual(report["status"], "unresolved")
                self.assertEqual(report["zero_volume_days"], 1)
                self.assertIsNone(report["prior_mean"])
                self.assertIsNone(report["vs_prior_mean"])
        self.assertEqual(review(rows, splits=["2025-12-20", "2026-01-04"])["vs_prior_mean"], 4)

    def test_short_or_malformed_calendar(self):
        for rows in ([], quotes(1), quotes(1, 2)):
            self.assertEqual(review(rows)["status"], "unresolved")
        rows = quotes(1, 2)
        for bad in (rows + rows[:1], rows[::-1], [{"trade_date": "2026-02-30"}], quotes(1, 2, 3, 4)):
            with self.assertRaises(ValueError):
                review(bad)
        with self.assertRaises(ValueError):
            review(rows, 0)

    def test_overflow_does_not_emit_json_infinity(self):
        report = review(quotes(1e-300, 1e-300, 1e300))
        self.assertEqual(report["status"], "unresolved")
        self.assertIsNone(report["vs_prior_mean"])
