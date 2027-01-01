"""Verify the standalone dashboard against temporary fund registrations."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from test_fund_monitor import _ACTIVE, _AVAILABLE, _DATES, _PASSIVE, MonitorFixture

from tuna_farm import explorer_data, fund_monitor, issuer_research, peer_study
from tuna_farm.ace_disclosure import _FUNDS


class MarketSourceTests(TestCase):
    def test_replaced_file_is_rejected_once_before_repeated_studies(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "prices.sqlite"
        path.write_bytes(b"test")
        release = {"source_file": str(path), "snapshot_id": "version", "bytes": 4, "sha256": "digest"}
        funds = {i: {"market_check": {"audit_id": "one", "market_snapshot_id": "version"}} for i in range(10)}
        state = {"current": "one", "last_attempt": "one"}
        with (patch.object(explorer_data.history, "_state", return_value=state),
              patch.object(explorer_data.history, "_accepted_report", return_value={"release": release}),
              patch.object(explorer_data.issuer_risk, "_verify") as verify):
            self.assertTrue(explorer_data._market_available(funds))
            verify.assert_called_once()
            path.write_bytes(b"longer")
            self.assertFalse(explorer_data._market_available(funds))
            verify.assert_called_once()
            path.write_bytes(b"edit")
            verify.side_effect = ValueError("digest mismatch")
            self.assertFalse(explorer_data._market_available(funds))
            self.assertEqual(verify.call_count, 2)


class ExplorerDataTests(MonitorFixture):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(fund_monitor, "PILOT_HOME", self.home.parent))
        self.enterContext(patch.object(explorer_data, "_market_available", return_value=True))
        self.study = self.enterContext(patch.object(issuer_research, "study", side_effect=ValueError("PRIVATE")))
        for ticker, f in self.funds.items():
            remaining = .1 if ticker == _ACTIVE else 0
            f["basket"] = [
                {"security_id": code, "name": name, "weight": weight}
                for code, name, weight in (("A", "A", .3), ("NVDA US", "NVIDIA Corp", .5 - remaining),
                                            ("B", "B", .2), ("C", "C", remaining))
            ]

    def test_public_fields_only_and_unverified_close_is_not_a_zero(self):
        f = self.funds[_PASSIVE]
        f["sources"] = [
            {"url": "https://papi.aceetf.co.kr/api/funds/TEST", "retrieved_at": _AVAILABLE,
             "role": "overview", "secret": "PRIVATE"},
            {"url": "file:///PRIVATE", "retrieved_at": _AVAILABLE, "role": "other"},
        ]
        f["nav"][0]["internal_note"] = f["basket"][0]["value"] = "PRIVATE"
        f["nav"].pop(1)
        self.db.execute("UPDATE prices SET flags=64 WHERE listing_id=1 AND trade_date=?", (_DATES[0],))
        run = self.build()
        data = explorer_data.snapshot()
        self.assertEqual((data["run_id"], data["as_of"]), (run["run_id"], run["as_of"]))
        self.assertNotIn("PRIVATE", json.dumps(data))
        fund = data["funds"][0]
        self.assertEqual(len(fund["sources"]), 2)  # Public overview and verified issuer chart.
        self.assertEqual(fund["missing_nav"], [_DATES[1]])
        self.assertEqual([r["close"] for r in fund["nav"]], [None, 121])
        self.assertIsNone(fund["nav"][0]["premium_bps"])
        self.assertEqual(fund["basket"][0]["name"], "엔비디아")
        self.assertEqual(fund["basket"][-1]["weight"], 0)
        self.assertTrue(fund["warnings"])
        self.assertIsNone(fund["risk"])
        self.assertEqual(fund["studies"], {})
        self.assertIsNone(fund["proposal"])
        self.assertTrue(all(r["risk"] is None and r["rank"] is None for r in fund["basket"]))
        self.assertEqual(fund["top3"], 100)
        pair = data["comparisons"][_PASSIVE][_ACTIVE]
        self.assertEqual(pair["warning"], "")
        self.assertIn("10.00%p 높습니다", pair["message"])
        self.assertIn("낮습니다", data["comparisons"][_ACTIVE][_PASSIVE]["message"])

    def test_preserves_signed_krw_contributions_zero_and_uncovered_weight(self):
        self.build(tickers=(_ACTIVE,))
        self.study.side_effect = None
        self.study.return_value = {
            "combined": {"start": "2024-01-04", "end": _DATES[-1], "n": 58, "count": 3, "weight": .9,
                         "volatility": 12, "residual": 0, "other": "PRIVATE"},
            "rows": [{"code": code, "krw_contribution": value, "rank": rank, "estimate": "PRIVATE"}
                     for code, value, rank in (("B", 0, 2), ("NVDA US", 13, 1), ("C", None, None), ("A", -1, 3))],
            "warnings": ["부분 분석"],
        }
        data = explorer_data.snapshot()
        self.assertNotIn("PRIVATE", json.dumps(data))
        self.assertEqual(self.study.call_args.args[-1], 60)
        fund = data["funds"][0]
        self.assertEqual([r["risk"] for r in fund["basket"]], [.13, -.01, 0, None])
        self.assertEqual([r["rank"] for r in fund["basket"]], [1, 3, 2, None])
        self.assertEqual(fund["risk"]["volatility"], .12)
        self.assertEqual(fund["risk"]["weight"], .9)
        self.assertEqual(fund["warnings"], ["부분 분석"])

    def test_peer_studies_retain_windows_currency_and_failed_experiment(self):
        run = self.build(tickers=(_PASSIVE,))
        code = "469150"
        fund = run["funds"].pop(_PASSIVE)
        fund.update(fund_id=code, isin=_FUNDS[code][1])
        run["funds"][code] = fund

        def quotes(home, check, day, keys, window):
            if window == 120:
                raise ValueError("PRIVATE")
            return {key: {"listing_id": i, "issue": "", "count": window + 1, "dates": list(range(window + 1)),
                          "prices": [100 + n * i for n in range(window + 1)]}
                    for i, key in enumerate(peer_study.identifiers(code), 1)}

        with (patch.object(fund_monitor, "read_run", return_value={**run, "stale": False}) as read,
              patch.object(peer_study.peer_prices, "read", side_effect=quotes)):
            result = explorer_data.snapshot()["funds"][0]
        read.assert_called_once()
        studies = result["studies"]
        self.assertEqual(set(studies), {"20", "60", "120"})
        self.assertTrue(studies["60"]["ref"].startswith("P7-469150-60-1-"))
        self.assertEqual(len(studies["60"]["products"][0]["prices"]), 61)
        self.assertEqual([p["currency"] for p in studies["20"]["products"]], ["KRW", "KRW", "USD"])
        self.assertEqual(len(studies["20"]["trials"]), 3)
        self.assertTrue(studies["120"]["issue"])
        self.assertFalse(studies["120"]["trials"])
        self.assertNotIn("return", studies["120"]["products"][0])
        self.assertEqual(result["proposal"], peer_study.proposal(code, fund["fund_name"]))

    def test_incompatible_or_insufficient_disclosures_survive_without_comparison(self):
        for changes, warning in (({"snapshot_date": _DATES[1]}, "기준일"),
                                 ({"basket": self.funds[_ACTIVE]["basket"][:2]}, "3개 미만")):
            with self.subTest(changes=changes):
                run = self.build()
                run["funds"][_ACTIVE].update(changes)
                with patch.object(fund_monitor, "read_run", return_value={**run, "stale": False}):
                    data = explorer_data.snapshot()
                self.assertEqual(len(data["funds"]), 2)
                if "basket" in changes:
                    self.assertIsNone(data["funds"][1]["top3"])
                pair = data["comparisons"][_PASSIVE][_ACTIVE]
                self.assertIn(warning, pair["warning"])
                self.assertEqual(pair["message"], "")

    def test_stale_public_disclosures_keep_rows_and_withhold_risk_and_comparison(self):
        self.build()
        self.chart(_ACTIVE, points=[0, 2])
        with self.assertRaises(ValueError):
            self.build()
        data = explorer_data.snapshot()
        self.assertTrue(data["stale"])
        self.assertEqual(data["funds"][1]["top3"], 90)
        self.assertIn("갱신", data["comparisons"][_ACTIVE][_PASSIVE]["warning"])
        self.assertIsNone(data["funds"][0]["risk"])
        self.study.assert_not_called()

    def test_rejects_private_and_mixed_inputs_before_any_study(self):
        self.save_account(_ACTIVE)
        with patch.object(fund_monitor, "PILOT_HOME", self.home.parent / "separate"):
            run = self.build(records=self.records)
        with self.assertRaises(ValueError):
            explorer_data.snapshot()
        with (patch.object(fund_monitor, "read_run", return_value={**run, "scope": "public", "stale": False}),
              self.assertRaises(ValueError)):
            explorer_data.snapshot()
        self.study.assert_not_called()
