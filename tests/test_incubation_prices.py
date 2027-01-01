"""Offline release succession and observed public basket/FX tests for the paper portfolio."""

import json
import sqlite3
import unittest
from contextlib import closing
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from history_fixture import END, START, create_snapshot

from tuna_farm import (
    fund_monitor,
    history,
    incubation_prices,
    index_baskets,
    issuer_research,
)
from tuna_farm.ace_disclosure import _FUNDS

_TICKER = "469150"
_ANCHOR = "2026-04-28"


def _basket(name="보통주"):
    return [{"security_id": "000003", "name": name, "weight": 1.0}]


def _xml(rows):
    return ("<Envelope>" + "".join(
        f'<Cube time="{d}"><Cube currency="USD" rate="1.1"/><Cube currency="KRW" rate="{v}"/></Cube>'
        for d, v in rows.items()) + "</Envelope>").encode()


class IncubationPriceTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.history, self.path = self.home / "history", self.home / "sample.sqlite"
        self.funds = self.home / "funds"
        create_snapshot(self.path)
        self.change(self.path, """
            ALTER TABLE etf_master ADD COLUMN symbol TEXT;
            ALTER TABLE etf_master ADD COLUMN isin TEXT;
            UPDATE listings SET identifier='469150.XKRX', symbol='469150' WHERE listing_id=1;
            UPDATE etf_master SET identifier='469150.XKRX',symbol='469150',isin='KR7469150007',
                management_flag='passive' WHERE listing_id=1;
        """)
        report = history.register(self.path, self.history)
        self.assertFalse(report["failures"])
        issuer, isin, style = _FUNDS[_TICKER][:3]
        self.fund = {"run_id": "anchor", "fund_id": _TICKER, "scope": "public", "issuer_fund_id": issuer,
                     "isin": isin, "strategy": style, "snapshot_date": _ANCHOR, "as_of": datetime.now(UTC).isoformat(),
                     "history_stale": False, "stale": False, "basket": _basket(), "sources": self.sources(_ANCHOR),
                     "market_check": {"audit_id": report["audit_id"], "listing_id": 1, "off_calendar": [],
                                      "mismatches": [], "market_snapshot_id": report["release"]["snapshot_id"]}}
        self.fund["sha256"] = self.monitor(self.fund, "anchor")
        self.old = {START: {"url": "example", "digest": "original", "captured": "2026-04-01T12:00:00+00:00",
                            "basket": _basket()}}
        self.enterContext(patch.object(index_baskets, "load", side_effect=lambda *args: deepcopy(self.old)))

    @staticmethod
    def sources(day):
        return [{"role": "basket", "url": index_baskets._url(_TICKER, day), "sha256": "ticker-basket",
                 "retrieved_at": day + "T08:00:00+00:00"}]

    @staticmethod
    def change(path, sql):
        with closing(sqlite3.connect(path)) as db:
            db.executescript(sql)

    def monitor(self, fund, run, prior=None, scope="public"):
        body = {"run_id": run, "previous": prior, "schema": fund_monitor.SCHEMA, "as_of": fund["as_of"],
                "scope": scope, "history_stale": False, "data_kind": "historical", "funds": {_TICKER: fund}}
        body["sha256"] = fund_monitor._digest(body)
        history._save(self.funds / "runs" / (run + ".json"), body)
        fund_monitor._publish(self.funds, {"current": run, "last_attempt": run}, run)
        return body["sha256"]

    def read(self, **kwargs):
        return incubation_prices.read(self.history, self.home, self.fund, **kwargs)

    def test_supplement_does_not_change_phase_nine(self):
        original = deepcopy(self.fund)
        data = self.read(funds=self.funds)
        self.assertEqual(data["meta"]["end"], END)
        self.assertEqual(data["panel"]["dates"][-1], END)
        self.assertEqual(data["panel"]["ace"][END], 101)
        self.assertEqual(data["baskets"][_ANCHOR]["available_at"], self.fund["as_of"])
        self.assertEqual(data["baskets"][_ANCHOR]["captured"], self.sources(_ANCHOR)[0]["retrieved_at"])
        self.assertEqual(self.fund, original)
        self.assertNotIn(_ANCHOR, self.old)

    def test_newer_audited_branch_can_advance_but_never_skip_the_baseline(self):
        next_path = self.home / "next.sqlite"
        next_path.write_bytes(self.path.read_bytes())
        self.change(next_path, "UPDATE prices SET volume=999 WHERE listing_id=3 AND trade_date='2026-04-30';")
        later = history.register(next_path, self.history)
        self.assertFalse(later["failures"])
        data = self.read()
        self.assertEqual(data["meta"]["audit"], later["audit_id"])
        self.assertEqual(data["panel"]["rows"]["000003"]["amounts"][END], 101*999)
        self.fund["market_check"]["audit_id"] = "unrelated"
        with self.assertRaises(ValueError):
            self.read()

    def test_failed_or_mutated_release_blocks_even_cached_reads(self):
        self.read()
        self.change(self.path, "UPDATE prices SET volume=999 WHERE listing_id=3 AND trade_date='2026-04-30';")
        with self.assertRaises(ValueError):
            self.read()
        state = history._state(self.history)
        history._publish(self.history, {**state, "last_attempt": "bad"})
        with self.assertRaisesRegex(ValueError, "갱신"):
            self.read()

    def test_monitor_roll_forward_is_timed_and_immutable(self):
        new = {**self.fund, "snapshot_date": END, "as_of": datetime.now(UTC).isoformat(),
               "sources": self.sources(END), "basket": _basket("새 이름")}
        self.monitor(new, "next", "anchor")
        data = self.read(funds=self.funds)
        self.assertEqual(list(data["baskets"]), [START, _ANCHOR, END])
        self.assertEqual(data["baskets"][_ANCHOR]["basket"], _basket())
        self.assertEqual(data["baskets"][END]["basket"], _basket("새 이름"))
        self.assertEqual(data["meta"]["basket_at"], new["as_of"])
        self.monitor({**new, "basket": _basket("정정")}, "conflict", "next")
        with self.assertRaisesRegex(ValueError, "정정"):
            self.read(funds=self.funds)

    def test_no_private_stale_or_unrelated_monitor(self):
        self.monitor(self.fund, "private", "anchor", "accounts")
        with self.assertRaises(ValueError):
            self.read(funds=self.funds)
        self.monitor(self.fund, "other")
        with self.assertRaises(ValueError):
            self.read(funds=self.funds)
        fund_monitor._publish(self.funds, {"current": "anchor", "last_attempt": "failed"}, "failed")
        with self.assertRaises(ValueError):
            self.read(funds=self.funds)
        for changes in ({"scope": "private"}, {"stale": True}, {"history_stale": True}, {"strategy": "active"},
                        {"as_of": "2026-04-23T15:00:00+00:00"}, {"as_of": "2099-02-06T05:25:00+00:00"}):
            with self.subTest(changes=changes), patch.dict(self.fund, changes), self.assertRaises(ValueError):
                self.read()

    def capture(self, rows):
        with patch.object(incubation_prices, "urlopen") as open_xml:
            response = open_xml.return_value.__enter__.return_value
            response.geturl.return_value = incubation_prices._ECB
            response.read.return_value = _xml(rows)
            return incubation_prices.capture_fx(self.home)

    def test_fx_capture_detects_conflicts_and_missing_interior_dates(self):
        self.old[START]["basket"].append({"security_id": "TEST US", "name": "ETF", "weight": 0})
        # The old shared FX file can grow, but after the original cutoff we require a timed capture.
        base = {"url": issuer_research.ECB, "rates": {_ANCHOR: {"KRW": "1400", "USD": "1.1"},
                                                     END: {"KRW": "1500", "USD": "1.1"}}}
        (self.home / "ecb_fx.json").write_text(json.dumps(base), encoding="utf-8")
        early = self.read()
        self.assertEqual(early["meta"]["end"], _ANCHOR)
        self.assertIn(END, early["meta"]["issues"][0])
        self.assertEqual(self.capture({END: 1500}), END)
        self.assertEqual(self.capture({END: 1500}), END)
        self.assertEqual(len(list((self.home / "fx10").glob("*.json"))), 1)
        data = self.read()
        self.assertEqual(data["meta"]["end"], END)
        self.assertNotIn("2026-04-29", data["panel"]["dates"])
        self.assertIn("2026-04-29", data["meta"]["issues"][0])
        self.assertEqual(data["meta"]["available_at"], data["meta"]["fx_sources"][END]["captured"])
        for rows in ({END: -1}, {END: "nan"}, {END: 1501}, {_ANCHOR: 1401}, {}):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.capture(rows)
        self.capture({"2026-04-29": 1300, END: 1500})
        self.assertEqual(self.read()["meta"]["issues"], [])
        path = next((self.home / "fx10").glob("*.json"))
        path.write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.read()
        self.old[START]["basket"].pop()
        self.assertEqual(self.read()["meta"]["end"], END)
