"""Public product parser contracts using synthetic rows only."""
import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from tuna_farm import theme_kr_peers as kr

_DAY = "2026-11-06"
_STAMP = _DAY.replace("-", "")


def _reply(data):
    return (json.dumps(data) if not isinstance(data, str) else data), "https://example.invalid/source"


def _tr(*values):
    return '<tr data-tot-cnt="1">' + "".join(f"<td>{v}</td>" for v in values) + "</tr>"


class PeerTests(unittest.TestCase):
    def test_tiger_reconciles_amount_and_actual_units(self):
        code = "0142D0"
        name, isin, _, _ = kr._FUNDS[code]
        for amount, expected in (("20,000", 20000), ("19,000", None)):
            issues = []
            read = Mock(side_effect=[_reply(name + code + isin), _reply(_tr(_DAY, 11, "상승", 10)),
                                     _reply(_tr(_DAY, "2,000", amount, 1, "20,000", 0, 0))])
            row = kr._prices(read, code, _STAMP, _STAMP, issues)[_DAY]
            self.assertEqual(row["nav"], 10)
            self.assertEqual(row["market_price"], 11)
            self.assertEqual(row["aum_krw"], expected)
            self.assertEqual(row["units"], 2000 if expected else None)
            self.assertEqual(bool(issues), not expected)

    def test_issuer_cash_and_weights_are_not_normalized(self):
        sol = {"ETF_CD6": "481180", "FUND_CD": "211058", "WORK_DT": _STAMP, "STOCK_CODE": "S1",
               "SEC_NM": "테스트", "QTY": 0.55, "WT_DISP": "99.99%", "PRICE": 123}
        cash = {**sol, "STOCK_CODE": "CASH00000001", "SEC_NM": "설정현금액", "WT_DISP": " "}
        basket = kr._basket(Mock(return_value=_reply([sol, cash])), "481180", _DAY, _DAY)
        self.assertEqual((basket["kind"], basket["date_basis"], basket["weight_sum_pct"]), ("pcf", "reported", 99.99))
        self.assertEqual(basket["rows"][0]["quantity"], .55)
        self.assertEqual(basket["rows"][1]["kind"], "creation_cash")
        self.assertIsNone(basket["rows"][1]["weight_pct"])
        for change in ({"WORK_DT": "20261105"}, {"ETF_CD6": "999999"}, {"WT_DISP": "60%"},
                       {"WT_DISP": "nan"}, {"STOCK_CODE": ""}, {"STOCK_CODE": "CASH00000001"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                kr._basket(Mock(return_value=_reply([{**sol, **change}, cash])), "481180", _DAY, _DAY)

    def test_tiger_and_plus_expose_requested_day_only(self):
        for code in ("0142D0", "0050E0"):
            data = (_tr("S1", "Example &amp; Co", 1, "2,000", 100, 0) if code == "0142D0" else
                    [{"grpItmNo": "S1", "citmNm": "Example & Co", "icuStkc": 1, "evP": 100,
                      "evAmt": 2000, "etfCd": kr._FUNDS[code][1], "total": 1}])
            read = Mock(return_value=_reply(data))
            basket = kr._basket(read, code, _DAY, _DAY)
            self.assertEqual(basket["date_basis"], "requested")
            self.assertEqual(basket["rows"][0]["name"], "Example & Co")
            self.assertIn(_STAMP, read.call_args.args[1].values())
        with self.assertRaises(ValueError):
            kr._basket(Mock(return_value=_reply(_tr("S", "S", 1, 10, 100).replace('cnt="1"', 'cnt="2"'))),
                       "0142D0", _DAY, _DAY)

    def test_kodex_rejects_fallback_day_and_incomplete_results(self):
        data = {"gijunYMD": _STAMP, "totalCnt": 1, "list": [
            {"itmNo": "S", "secNm": "S", "applyQ": "6.5", "ratio": "100", "evalA": "575"}]}
        for change in ({"gijunYMD": "20261105"}, {"totalCnt": 2}):
            with self.assertRaises(ValueError):
                kr._basket(Mock(return_value=_reply({"pdf": {**data, **change}})), "0241D0", _DAY, _DAY)
        self.assertEqual(kr._basket(Mock(return_value=_reply({"pdf": data})), "0241D0", _DAY, _DAY)["date"], _DAY)

    def test_chart_uses_assets_only_and_never_derives_units(self):
        prices = {_DAY: kr._price(_STAMP, 10, 11, "source")}
        data = [{"evalD": _STAMP, "netAssets": 0.01234567, "nav": -3.4, "closeP": -3.5}]
        kr._assets(Mock(return_value=_reply(data)), "example", prices, [])
        self.assertEqual(prices[_DAY]["aum_krw"], 1234567)
        self.assertEqual(prices[_DAY]["nav"], 10)
        self.assertEqual(prices[_DAY]["market_price"], 11)
        self.assertIsNone(prices[_DAY]["units"])

    def test_signed_cash_preserved_and_unconfirmed_closes_withheld(self):
        rows = [{"grpItmNo": key, "citmNm": name, "icuStkc": qty, "evP": weight, "evAmt": qty,
                 "etfCd": kr._FUNDS["0050E0"][1], "total": 3}
                for key, name, qty, weight in (("S", "S", 100, 60), ("T", "T", 100, 40.4),
                                               ("KRD010010001", "원화현금", -1, -0.4))]
        basket = kr._basket(Mock(return_value=_reply(rows)), "0050E0", _DAY, _DAY)
        self.assertEqual(basket["rows"][-1]["weight_pct"], -.4)
        self.assertEqual(basket["rows"][-1]["quantity"], -1)
        self.assertEqual(basket["weight_sum_pct"], 100)
        prices = {d: kr._price(d, 10, 11, "source") for d in ("2026-11-05", _DAY)}
        kr._sol_calendar(Mock(return_value=_reply([{"gijunYmd": _STAMP, "clsp": 11}])), "example", prices, [])
        self.assertEqual(prices[_DAY]["market_price"], 11)
        self.assertIsNone(prices["2026-11-05"]["market_price"])
        self.assertEqual(prices["2026-11-05"]["nav"], 10)
        self.assertEqual(prices["2026-11-05"]["issuer_market_price"], 11)

    def test_missing_run_days_are_caught_up_without_reloading_all_baskets(self):
        days = [f"2026-10-{n:02d}" for n in range(1, 22)]
        rows = {d: kr._price(d, 20, 19, "source") for d in days}
        old = {"prices": list(rows.values())[:6], "baskets": [{"date": d} for d in days[:6]]}

        def read(_, code, day, end):
            if day == days[8]:
                raise ValueError
            return {"date": day}

        with (patch.object(kr, "_prices", return_value=rows), patch.object(kr, "_basket", side_effect=read) as basket):
            result = kr._collect(None, "0142D0", old, "20261021", False)
            self.assertEqual(basket.call_count, len(days) - 6)
            self.assertEqual(result["pending_baskets"], [days[8]])
            basket.reset_mock()
            kr._collect(None, "0142D0", result, "20261021", False)
            self.assertEqual(basket.call_count, 2)

    def test_month_ends_and_last_ten_not_backfilled_on_failure(self):
        rows = {str(date(2026, month, d)): kr._price(str(date(2026, month, d)), 20, 19, "source")
                for month in (10, 11) for d in range(1, 14)}
        with (patch.object(kr, "_prices", return_value=rows),
              patch.object(kr, "_basket", side_effect=lambda _, code, day, end: {"date": day})):
            data = kr._collect(None, "0142D0", {}, "20261118", True)
        self.assertEqual(len(data["baskets"]), 11)
        self.assertEqual(data["baskets"][0]["date"], "2026-10-13")
        with patch.object(kr, "_prices", side_effect=ValueError):
            failed = kr._collect(None, "0142D0", data, "20261118", False)
        self.assertEqual(data["prices"], failed["prices"])
        self.assertEqual(data["baskets"], failed["baskets"])
        self.assertIn("확인 실패", failed["issues"][0])

    def test_atomic_runs_and_public_source_renaming_hold(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        with patch.object(kr._Archive, "__call__", return_value=_reply("unrelated brand page")):
            kr.refresh(root, bootstrap=True)
            result = kr.refresh(root)
        self.assertEqual(result, json.loads((root / "current.json").read_text(encoding="utf-8")))
        self.assertEqual(len(list((root / "runs").glob("*.json"))), 2)
        self.assertEqual(set(result["funds"]), set(kr._FUNDS))
        for fund in result["funds"].values():
            self.assertFalse(fund["prices"])
            self.assertFalse(fund["baskets"])
            self.assertTrue(fund["issues"])
