import json
import math
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tuna_farm import postlaunch_performance as pp


class PostlaunchPerformance(unittest.TestCase):
    def setUp(self):
        self.days = ["2024-02-29", "2024-04-30", "2024-05-28", "2024-05-30"]
        self.rows = [{"trade_date": day, "adjusted_close_usable": True, "flags": 0, "adjusted_close": value}
                     for day, value in zip(self.days, [100, 120, 90, 81], strict=True)]
        self.day = "2024-05-30"
        self.fund = {"fund_id": "469150", "isin": "KR7469150007", "issuer_fund_id": "K55101E67600",
                     "snapshot_date": self.day, "listing_date": self.days[0], "as_of": "2024-05-30T19:00:00+09:00",
                     "scope": "public", "currency": "KRW", "stale": False, "history_stale": False,
                     "strategy": "passive", "benchmark_id": "FNG-AITOP3-KRW", "benchmark_name": pp._FUNDS["469150"][4],
                     "sources": [], "latest": {"date": self.day, "nav": 10000,
                                               "issuer_nav_pct": 8.12, "issuer_index_pct": 6.57}}

    def period(self, months=None, conflicts=(), **kwargs):
        review = {"split_covered": True, "issues": [], **kwargs}
        with patch.object(pp, "_review", side_effect=lambda db, item, days, n:
                          {**review, "observations": self.rows[:n+1]}) as check:
            result = pp._period(None, {}, self.days, self.day, months, conflicts)
        return result, check

    def test_calendar_month_anniversary_excludes_later_prices(self):
        self.assertEqual(pp._anniversary("2024-02-29", 12), "2025-02-28")
        result, check = self.period(3)
        check.assert_called_once_with(None, {}, self.days[:3], 2)
        self.assertEqual(result["end"], "2024-05-28")
        self.assertAlmostEqual(result["return"], -10)
        self.assertAlmostEqual(result["loss"], 25)
        self.assertIsNone(result["volatility"])
        short, check = self.period(6)
        check.assert_not_called()
        self.assertEqual(short["status"], "short")
        self.assertIsNone(short["return"])

    def test_volatility_threshold_and_annualized_sample_units(self):
        prices = [100, 110] * 15
        self.assertIsNone(pp._metrics(prices)["volatility"])
        result = pp._metrics(prices+[100])
        self.assertAlmostEqual(result["return"], 0)
        self.assertAlmostEqual(result["volatility"], (.10 + 1/11)/2 * math.sqrt(30/29 * 252)*100)

    def test_gap_withholds_only_affected_windows(self):
        self.rows[-1].update(adjusted_close=None, adjusted_close_usable=False)
        self.assertEqual(self.period(3)[0]["status"], "ok")
        result, _ = self.period()
        self.assertIn(self.day, result["reason"])
        self.assertIsNone(result["return"])
        self.assertIsNone(result["loss"])
        self.rows.pop()
        self.assertIn("거래일", self.period()[0]["reason"])

    def test_actions_flags_and_price_conflicts_block_market_returns(self):
        for fields in ({"conflicts": {self.days[1]}}, {"split_covered": False}, {"issues": ["cash missing"]}):
            self.assertEqual(self.period(**fields)[0]["status"], "missing")
        self.rows[1]["flags"] = 16
        self.assertEqual(self.period()[0]["status"], "missing")

    def test_reject_private_changed_identity_stale_or_future_before_reading_history(self):
        for change in ({"scope": "private"}, {"strategy": "active"}, {"stale": True}, {"history_stale": True},
                       {"records_sha256": "private"}, {"currency": "USD"}):
            with self.assertRaises(ValueError):
                pp.assess(".", {**self.fund, **change})
        with self.assertRaises(ValueError):
            pp.assess(".", self.fund, cutoff="2024-05-31")

    def test_comparison_requires_explicit_published_benchmark_and_original_evidence(self):
        with TemporaryDirectory() as folder:
            root = Path(folder) / self.fund["fund_id"]
            root.mkdir()
            for role, payload in (("overview", {"stockCd": self.fund["isin"], "fundCd": self.fund["issuer_fund_id"],
                                                "stdDt": "20240530", "stpr": 10000, "listNextErnRt": 8.123}),
                                  ("nav", {"listNextErnRt": 8.123, "listNextErnRtBM": 6.568})):
                raw = json.dumps(payload).encode()
                (root / f"{role}.json").write_bytes(raw)
                self.fund["sources"].append({"role": role, "sha256": sha256(raw).hexdigest(),
                                             "retrieved_at": self.fund["as_of"]})
            result = pp._issuer(self.fund, folder, self.day)
            self.assertAlmostEqual(result["difference"], 1.555)
            self.assertIsNone(pp._issuer(self.fund, folder, self.days[1])["nav"])
            self.fund["latest"]["issuer_index_pct"] = 0
            self.assertIsNone(pp._issuer(self.fund, folder, self.day)["benchmark"])
            path = root / "nav.json"
            path.write_bytes(b'{"listNextErnRt":8.123}')
            self.assertIsNone(pp._issuer(self.fund, folder, self.day)["nav"])
            self.fund["sources"][1]["sha256"] = sha256(path.read_bytes()).hexdigest()
            result = pp._issuer(self.fund, folder, self.day)
            self.assertEqual(result["nav"], 8.123)
            self.assertIsNone(result["benchmark"])
            self.assertIsNone(result["difference"])
