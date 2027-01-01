import sqlite3
import unittest
from contextlib import ExitStack, closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tuna_farm import postlaunch_peers as pp


class PostlaunchPeers(unittest.TestCase):
    def setUp(self):
        self.days = [(date(2024, 7, 1) + timedelta(days=i)).isoformat() for i in range(41)]
        self.day = self.days[-1]
        product = {"currency": "KRW", "dates": self.days[-21:], "issue": "", "prices": [100]*21,
                   "code": "PEER", "fit": "국내 경쟁", "name": "비교 상품", "method": "방법", "url": "https://test",
                   "as_of": self.day, "id": "PEER.XKRX"}
        self.peer = product
        self.foreign = {**product, "currency": "USD", "prices": [50]*20+[150]}
        self.ace = {**product, "prices": [100]*10+[125]*10+[110]}
        self.study = {"issue": "", "day": self.day, "window": 20,
                      "products": [self.ace, self.peer, self.foreign], "ref": "P7-test"}
        identity = ("issuer_fund_id", "isin", "strategy", "benchmark_id", "benchmark_name")
        self.fund = {**dict(zip(identity, pp._FUNDS["446770"], strict=True)), "fund_id": "446770",
                     "market_check": {"audit_id": "a", "market_snapshot_id": "s", "listing_id": 7,
                                      "mismatches": [], "unconfirmed_closes": []},
                     "listing_date": self.days[0], "snapshot_date": self.day, "history_stale": False,
                     "scope": "public", "stale": False, "currency": "KRW"}
        event = {"method_change": True, "effective": self.days[20], "category": "방법론",
                 "announced": self.days[0], "rule_date": self.days[3]}
        self.methods = {"as_of": self.day, "benchmark": self.fund["benchmark_name"],
                        "events": [event, {**event, "method_change": False}, {**event, "announced": "2025-01-01"}]}

    def test_each_relative_return_uses_its_own_base_and_a_common_boundary(self):
        result = pp._compare(self.study, set())
        self.assertAlmostEqual(result["full"]["gap"], 10)
        self.assertAlmostEqual(result["early"]["gap"], 25)
        self.assertAlmostEqual(result["late"]["gap"], -12)
        self.assertAlmostEqual(result["late"]["ace_loss"], 12)
        self.assertEqual(result["early"]["end"], result["late"]["start"])
        usd = pp._foreign(self.foreign, self.day)
        self.assertEqual((usd["currency"], usd["return"]), ("USD", 200))
        self.assertNotIn("gap", usd)

    def test_do_not_fill_or_compare_unmatched_or_too_short_periods(self):
        self.assertIsNone(pp._compare(self.study, {self.day})["early"])
        self.assertIsNone(pp._compare({**self.study, "issue": "상장 이후 기간 부족"}, set())["full"])
        self.peer["dates"] = self.days[-22:-1]
        self.assertIsNone(pp._compare(self.study, set())["late"])
        self.peer.update(dates=self.days[-21:], currency="USD")
        self.assertIsNone(pp._compare(self.study, set())["full"])
        self.foreign["issue"] = "휴장"
        self.assertIsNone(pp._foreign(self.foreign, self.day)["return"])

    def test_public_only(self):
        with self.assertRaises(ValueError):
            pp.review(".", {**self.fund, "records_sha256": "private"}, 20, self.methods)

    def test_event_uses_disclosed_application_close_and_exact_sessions(self):
        with ExitStack() as stack:
            root = Path(stack.enter_context(TemporaryDirectory()))
            path = root / "prices.db"
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE trading_calendar(country, trade_date)")
                db.executemany("INSERT INTO trading_calendar VALUES('KR',?)", [(d,) for d in self.days])
                db.execute("CREATE TABLE etf_master(listing_id, identifier, country, currency, listing_date)")
                db.execute("INSERT INTO etf_master VALUES(4,'PEER.XKRX','KR','KRW',?)", (self.days[1],))
                db.commit()

            def watchlist(db, through, day, ids, symbols, market, asset):
                yield {"listing_id": 7 if ids else 4, "identifier": "446770.XKRX" if ids else "PEER.XKRX",
                       "asset_type": "ETF", "country": "KR", "currency": "KRW", "identity": "matched",
                       "range_start": self.days[0], "range_end": self.day}, day, None

            def observations(db, item, days, count):
                self.assertEqual(count, 20)
                return {"issues": [], "split_covered": True,
                        "observations": [{"trade_date": d, "flags": 0, "adjusted_close_usable": True,
                                          "adjusted_close": 100+self.days.index(d)} for d in days]}

            audit = {"release": {"snapshot_id": "s", "through": {"KR": self.day}, "sha256": "d", "source_file": path}}
            stack.enter_context(patch.object(pp, "_state", return_value={"current": "a", "last_attempt": "a"}))
            stack.enter_context(patch.object(pp, "_accepted_report", return_value=audit))
            stack.enter_context(patch.object(pp, "_verify"))
            stack.enter_context(patch.object(pp, "_watchlist", side_effect=watchlist))
            stack.enter_context(patch.object(pp.peer_study, "study", return_value=self.study))
            stack.enter_context(patch.object(pp.postlaunch_performance, "_review", side_effect=observations))

            def review():
                return pp.review(root, self.fund, 20, self.methods)

            result = review()
            self.assertEqual(result["domestic"]["listing_date"], self.days[1])
            self.assertEqual(result["domestic"]["entry"], "ACE 상장 후 진입")
            event, = result["events"]
            self.assertEqual(event["before"]["end"], self.days[20])
            self.assertEqual(event["after"]["start"], self.days[20])
            self.assertAlmostEqual(event["before"]["return"], 20)
            self.assertAlmostEqual(event["after"]["return"], 100/6)
            self.fund["market_check"]["mismatches"] = [self.days[2]]
            result = review()
            self.assertIsNone(result["events"][0]["after"])
            self.assertIsNotNone(result["full"])
            self.fund["market_check"]["mismatches"] = []
            self.methods["events"][0]["effective"] = self.days[21]
            self.assertIsNone(review()["events"][0]["before"])
