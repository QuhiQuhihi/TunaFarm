"""End-to-end local fund registration using synthetic disclosures and a temporary calendar."""

import hashlib
import json
import sqlite3
import unittest
from contextlib import closing, nullcontext
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tuna_farm import fund_monitor as monitor

_PASSIVE, _ACTIVE = monitor.ARCHIVED_PILOT[:2]
_DATES = ["2024-04-01", "2024-04-02", "2024-04-03"]
_TIMES = [d + "T15:30:00+09:00" for d in _DATES]
_AVAILABLE = "2024-04-03T18:00:00+09:00"
_CUTOFF = "2024-04-03T20:00:00+09:00"


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _issuer(ticker):
    return {
        "fund_id": ticker, "isin": "TEST" + ticker, "issuer_fund_id": "TEST-" + ticker,
        "fund_name": "Test " + ticker, "strategy": "active" if ticker == _ACTIVE else "passive",
        "currency": "KRW", "snapshot_date": _DATES[-1], "listing_date": _DATES[0], "sources": [],
        "benchmark_id": "TEST-PR-KRW", "hedge_policy": "unconfirmed", "creation_payment_type": "현금",
        "benchmark_name": "Synthetic price index", "creation_unit": 100, "basket_weight_total": 1,
        "basket": [{"security_id": "BASKET", "name": "Basket only", "weight": 1, "value": 900, "quantity": 3}],
        "distributions": [], "nav": [{"date": d, "nav": v, "market_price": v + 1}
                                     for d, v in zip(_DATES, (100, 110, 120), strict=True)],
    }


def _account(fund):
    def section(role, **fields):
        return {"source_ref": role, "version": "v1", "observed_at": _TIMES[-1], "effective_at": _TIMES[-1],
                "available_at": _AVAILABLE, **fields}

    data = {k: fund[k] for k in ("fund_id", "isin", "strategy", "currency", "benchmark_id", "snapshot_date")}
    data["schema"] = "fund-records-v1"
    data["holdings"] = section("book", shares_outstanding=100, net_assets=12000, rows=[
        {"security_id": "EQ", "issuer_id": "issuer", "name": "Test equity", "sector": "Tech", "market_value": 10800},
    ])
    data["cash"] = section("cash", amount=1200)
    data["benchmark"] = section("index", rows=[{"security_id": "EQ", "benchmark_weight": 1},
                                                 {"security_id": "CASH", "benchmark_weight": 0}])
    data["tracking"] = section("levels", calendar=[{"at": stamp, "benchmark_level": 200} for stamp in _TIMES],
                               basis="price", frequency="daily", periods_per_year=252, rows=[
                                   {"start_at": _TIMES[i], "end_at": _TIMES[i + 1], "split_ratio": 1,
                                    "distribution": 0, "nav_return": ret, "benchmark_return": 0}
                                   for i, ret in enumerate((.1, 1 / 11))])
    data["attribution"] = section("opening", start_at=_TIMES[0], end_at=_TIMES[2],
                                  basis="price", no_distributions=True, rows=[
                                      {"security_id": sid, "name": sid, "sector": sid, "fund_weight": weight,
                                       "benchmark_weight": index, "total_return": 0}
                                      for sid, weight, index in [("EQ", .8, 1), ("CASH", .2, 0)]])
    return data


class MonitorFixture(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.home, self.history = root / "funds", root / "market"
        self.source, self.records = root / "issuer", root / "private"
        _write(self.history / "state.json", {"current": "audit-one", "last_attempt": "audit-one"})
        self.release = {"audit_id": "audit-one", "release": {
            "snapshot_id": "snapshot", "updated_utc": _AVAILABLE, "first_seen_at": _AVAILABLE,
            "source_file": "synthetic", "sha256": "a" * 64, "through": {"KR": _DATES[-1]},
        }}
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE trading_calendar(country, trade_date);
            CREATE TABLE prices(listing_id, trade_date, close, flags);
            CREATE TABLE etf_master(listing_id, isin, management_flag, country, symbol, currency);
        """)
        self.db.executemany("INSERT INTO trading_calendar VALUES ('KR',?)", [(d,) for d in _DATES])
        self.funds = {}
        for lid, ticker in enumerate((_PASSIVE, _ACTIVE), start=1):
            fund = self.funds[ticker] = _issuer(ticker)
            self.db.execute("INSERT INTO etf_master VALUES (?,?,?,'KR',?,'KRW')",
                            (lid, fund["isin"], fund["strategy"], ticker))
            self.db.executemany("INSERT INTO prices VALUES (?,?,?,0)",
                                [(lid, r["date"], r["market_price"]) for r in fund["nav"]])
            self.chart(ticker)

        def from_issuer(folder, stamp):
            return {**deepcopy(self.funds[folder.name]), "as_of": stamp}

        self.enterContext(patch.object(monitor, "read_ace", side_effect=from_issuer))
        self.enterContext(patch.object(monitor, "_accepted_report", return_value=self.release))
        self.enterContext(patch.object(monitor, "snapshot", side_effect=lambda *_: nullcontext((self.db, {}, {}))))

    def chart(self, ticker, *, points=None, **changes):
        asset = self.source / ticker
        issuer = self.funds[ticker]["issuer_fund_id"]
        _write(asset / "graph.json", {
            "dateLabel": _DATES, "graphPrices": [
                {"indexLabel": "기준가격(NAV)", "rateTick": [0, 10, 20]},
                {"indexLabel": "기초지수", "rateTick": [0, 2, 3] if points is None else points},
            ],
        })
        info = {
            "url": (f"https://papi.aceetf.co.kr/api/funds/{issuer}/performance/graph"
                    "?baseIndexCodes=B&fromDate=20240401&toDate=20240403"),
            "retrieved_at": _AVAILABLE, "sha256": hashlib.sha256((asset / "graph.json").read_bytes()).hexdigest(),
        }
        _write(asset / "supplement.json", {"graph.json": {**info, **changes}})

    def build(self, *, tickers=(_PASSIVE, _ACTIVE), cutoff=_CUTOFF, **kwargs):
        return monitor.build(home=self.home, history=self.history, source=self.source, cutoff=cutoff,
                             tickers=tickers, **kwargs)

    def save_account(self, ticker, exclude=()):
        account = _account(self.funds[ticker])
        for role in exclude:
            account.pop(role)
        _write(self.records / (ticker + ".json"), account)
        return account


class FundMonitorTests(MonitorFixture):
    def test_public_only_and_flagged_prices_never_infer_positions_or_tracking(self):
        self.db.execute("UPDATE prices SET flags=64 WHERE listing_id=1 AND trade_date=?", (_DATES[0],))
        self.db.execute("UPDATE prices SET close=999 WHERE listing_id=1 AND trade_date=?", (_DATES[1],))
        run = self.build()
        self.assertEqual((run["phase"], run["scope"], run["review"]), ("monitor", "public", "pending"))
        self.assertTrue(run["retrospective_only"])
        for ticker, fund in run["funds"].items():
            self.assertEqual(fund["case_id"], "ACE-" + ticker)
            self.assertEqual(fund["status"], "unresolved")
            self.assertIsNone(fund["review"]["cash"])
            self.assertIsNone(fund["review"]["tracking"])
            self.assertIsNone(fund["review"]["positions"])
            self.assertFalse(fund["review"]["holdings"])
            self.assertEqual(fund["nav"][-1]["issuer_index_pct"], 3)
        passive = run["funds"][_PASSIVE]
        self.assertEqual(passive["market_check"]["unconfirmed_closes"], [_DATES[0]])
        self.assertEqual(passive["market_check"]["mismatches"], [_DATES[1]])
        self.assertEqual([r["premium_bps"] for r in passive["nav"][:2]], [None, None])
        self.assertAlmostEqual(passive["nav"][-1]["premium_bps"], 10000 / 120)
        self.assertEqual(run["funds"][_ACTIVE]["market_check"]["matched"], 3)

    def test_current_records_are_isolated_and_promoted_only_after_reconciliation(self):
        self.save_account(_ACTIVE, exclude=("cash", "tracking", "attribution"))
        partial = self.build(records=self.records)
        self.assertEqual(partial["scope"], "accounts")
        self.assertIsNone(partial["funds"][_PASSIVE]["review"]["cash"])
        active = partial["funds"][_ACTIVE]["review"]
        self.assertAlmostEqual(active["missing_fund_weight"], .1)
        self.assertIsNone(active["positions"])
        self.assertIsNone(active["cash"])
        self.save_account(_ACTIVE, exclude=("holdings", "tracking", "attribution"))
        with self.assertRaisesRegex(ValueError, "discard portfolio evidence"):
            self.build(records=self.records)
        self.assertEqual(monitor.read_run(self.home)["run_id"], partial["run_id"])
        for ticker in self.funds:
            self.save_account(ticker)
        complete = self.build(records=self.records)
        for ticker, fund in complete["funds"].items():
            self.assertEqual(fund["status"], "review")
            review = fund["review"]
            self.assertEqual(review["cash"], 1200)
            self.assertEqual([h["security_id"] for h in review["holdings"]], ["EQ"])
            self.assertIsNone(review["positions"]["summary"]["target_turnover"])
            self.assertAlmostEqual(review["positions"]["summary"]["cash_weight"], .1)
            self.assertEqual(review["unexplained_drift_ids"], ["EQ", "CASH"] if ticker == _PASSIVE else [])
            self.assertAlmostEqual(review["tracking"]["difference_bps"], 2000)
            self.assertAlmostEqual(review["attribution"]["summary"]["residual_bps"], 2000)
        self.assertEqual(complete["previous"], partial["run_id"])
        self.assertTrue(monitor.read_run(self.home, partial["run_id"])["pinned"])

    def test_missing_calendar_nav_cannot_be_silently_bridged(self):
        self.funds[_PASSIVE]["nav"].pop(1)
        case = self.save_account(_PASSIVE)
        case["tracking"]["calendar"].pop(1)
        case["tracking"]["rows"] = [{"start_at": _TIMES[0], "end_at": _TIMES[-1], "split_ratio": 1,
                                    "distribution": 0, "nav_return": .2, "benchmark_return": 0}]
        _write(self.records / (_PASSIVE + ".json"), case)
        fund = self.build(records=self.records)["funds"][_PASSIVE]
        self.assertEqual(fund["market_check"]["missing_nav"], [_DATES[1]])
        self.assertIsNone(fund["review"]["tracking"])
        self.assertIsNone(fund["review"]["attribution"])
        self.assertIsNotNone(fund["review"]["positions"])
        self.assertEqual(fund["status"], "unresolved")

    def test_prior_filing_cash_is_distinct_and_must_reconcile(self):
        filings = self.source.parent / "statements"
        directory = filings / _PASSIVE
        directory.mkdir(parents=True)
        doc = b"synthetic filing"
        (directory / "prospectus.pdf").write_bytes(doc)
        data = {k: self.funds[_PASSIVE][k] for k in ("fund_id", "isin", "issuer_fund_id", "currency")}
        data.update(date="2024-03-29", document_date=_DATES[0], retrieved_at=_AVAILABLE,
                    sha256=hashlib.sha256(doc).hexdigest(), page=10, hedge_page=2, hedge_policy="unhedged_intent",
                    securities=100, derivatives=0, cash_and_deposits=7, other_assets=3, total_assets=110,
                    liabilities=4, net_assets=106)
        _write(directory / "filing.json", data)
        passive = self.build(filings=filings)["funds"][_PASSIVE]
        self.assertEqual(passive["statement"]["cash_and_deposits"], 7)
        self.assertIsNone(passive["review"]["cash"])
        with self.assertRaisesRegex(ValueError, "historical statements"):
            self.build()
        for key, value in (("net_assets", 107), ("sha256", "0" * 64), ("isin", "wrong"), ("date", _DATES[1])):
            _write(directory / "filing.json", {**data, key: value})
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.build(filings=filings)

    def test_bad_chart_rejects_whole_refresh_and_preserves_pinned_version(self):
        original = self.build()
        for changes in (
            {"sha256": "1" * 64}, {"points": [0, 1]}, {"points": [0, -110, 1]},
            {"url": "https://unrelated.invalid/index"}, {"retrieved_at": "2024-04-04T10:00:00Z"},
            {"retrieved_at": "2024-04-02T02:00:00Z"},
        ):
            self.chart(_ACTIVE, **changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.build()
            retained = monitor.read_run(self.home)
            self.assertTrue(retained["stale"])
            self.assertEqual(retained["run_id"], original["run_id"])
        self.assertEqual(len(list((self.home / "runs").glob("*.json"))), 1)
        self.chart(_ACTIVE, points=[0, 2, 4])
        updated = self.build()
        self.assertEqual(updated["previous"], original["run_id"])
        fresh = monitor.read_run(self.home)
        self.assertFalse(fresh["stale"])
        self.assertFalse(fresh["pinned"])
        self.assertEqual(fresh["funds"][_ACTIVE]["nav"][-1]["issuer_index_pct"], 4)
        frozen = monitor.read_run(self.home, original["run_id"])
        self.assertTrue(frozen["pinned"])
        self.assertEqual(frozen["funds"][_ACTIVE]["nav"][-1]["issuer_index_pct"], 3)

    def test_fund_integrity_and_run_id_checks(self):
        with self.assertRaises(ValueError):
            monitor.read_run(self.home)
        current = self.build()
        with self.assertRaises(ValueError):
            monitor.read_run(self.home, "../outside")
        path = self.home / "runs" / (current["run_id"] + ".json")
        current["funds"][_PASSIVE]["nav"][-1]["nav"] += 1
        _write(path, current)
        with self.assertRaisesRegex(ValueError, "integrity"):
            monitor.read_run(self.home)
        with self.assertRaisesRegex(ValueError, "integrity"):
            self.build()

    def test_no_loss_of_mandate_or_registered_sections(self):
        for ticker in self.funds:
            self.save_account(ticker)
        good = self.build(records=self.records)
        with self.assertRaises(ValueError):
            self.build()
        with self.assertRaises(ValueError):
            self.build(tickers=(_PASSIVE,))
        for role in ("cash", "tracking", "attribution"):
            self.save_account(_ACTIVE, exclude=(role,))
            with self.subTest(role=role), self.assertRaises(ValueError):
                self.build(records=self.records)
        self.assertEqual(monitor.read_run(self.home)["run_id"], good["run_id"])

    def test_no_silent_loss_of_nav_manager_or_zero_turnover_targets(self):
        case = self.save_account(_ACTIVE)
        manager = {**case["benchmark"], "source_ref": "manager", "rows": [
            {"security_id": sid, "target_weight": weight, "rationale": "기존 비중 유지"}
            for sid, weight in (("EQ", .9), ("CASH", .1))]}
        path = self.records / (_ACTIVE + ".json")
        _write(path, {**case, "manager": manager})
        result = self.build(records=self.records)
        self.assertEqual(result["funds"][_ACTIVE]["review"]["positions"]["summary"]["target_turnover"], 0)
        _write(path, case)
        with self.assertRaisesRegex(ValueError, "manager evidence"):
            self.build(records=self.records)
        for row in manager["rows"]:
            del row["target_weight"]
        _write(path, {**case, "manager": manager})
        with self.assertRaisesRegex(ValueError, "manager targets"):
            self.build(records=self.records)
        self.funds[_PASSIVE]["nav"].pop(1)
        with self.assertRaisesRegex(ValueError, "NAV history"):
            self.build(records=self.records)
        self.assertEqual(monitor.read_run(self.home)["run_id"], result["run_id"])

    def test_history_staleness_mandate_mismatch_and_unavailable_vintage(self):
        _write(self.history / "state.json", {"current": "audit-one", "last_attempt": "failed"})
        self.assertTrue(self.build()["history_stale"])
        self.release["release"]["first_seen_at"] = "2024-04-04T00:00:00+09:00"
        with self.assertRaisesRegex(ValueError, "vintage"):
            self.build()
        self.release["release"]["first_seen_at"] = _AVAILABLE
        with self.assertRaisesRegex(ValueError, "backwards"):
            self.build(cutoff="2024-04-03T19:59:00+09:00")
        self.db.execute("UPDATE etf_master SET management_flag='passive' WHERE listing_id=2")
        with self.assertRaisesRegex(ValueError, "mandate"):
            self.build()

    def test_database_read_error_marks_existing_run_stale(self):
        initial = self.build()
        self.db.execute("DROP TABLE prices")
        with self.assertRaises(ValueError):
            self.build()
        stale = monitor.read_run(self.home)
        self.assertTrue(stale["stale"])
        self.assertEqual(stale["sha256"], initial["sha256"])

    def test_invalid_scope_and_ticker_selection(self):
        for selection in ((), (_PASSIVE, _PASSIVE), ("not-an-issuer",)):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                self.build(tickers=selection)
        self.save_account(_ACTIVE)
        with self.assertRaises(ValueError):
            self.build(tickers=(_PASSIVE,), records=self.records)
        with self.assertRaises(ValueError):
            monitor.build(history=self.history, home=self.history, source=self.source)
        with self.assertRaises(ValueError):
            monitor.build(history=self.history, source=self.source, records=self.records)
        with self.assertRaises(ValueError):
            monitor.read_run(self.home)
