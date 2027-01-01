"""Synthetic, offline ACE creation-file comparisons around a date-only notice."""

import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tuna_farm import rebalance_evidence as reader

_BEFORE, _ANCHOR, _AFTER = "2024-04-05", "2024-04-08", "2024-04-09"
_NOTICE = ("example", "2024-04-01", _ANCHOR, "illustrative date", "https://example.invalid/notice")
_DAYS = ("2024-04-04", _BEFORE, "2024-04-07", _ANCHOR, _AFTER, "2024-04-11")


def _fund(ticker, strategy):
    return {
        "fund_id": ticker, "fund_name": "Test " + ticker, "strategy": strategy, "isin": "TEST-" + ticker,
        "issuer_fund_id": "ISSUER-" + ticker, "currency": "KRW", "hedge_policy": "unconfirmed",
        "benchmark_id": "TEST-PR-" + ticker, "benchmark_name": "Sample", "snapshot_date": _DAYS[-1],
        "nav": [{"date": day, "nav": 100 + i} for i, day in enumerate(_DAYS)],
        "market_check": {"audit_id": "test-audit", "missing_nav": [], "off_calendar": ["2024-04-07"]},
    }


def _basket(day):
    weights = ([("EQ", 40), ("AB", 30), ("OLD", 30.01), ("ZERO", 0)] if day == _BEFORE
               else [("NEW", 35), ("AB", 32), ("EQ", 28), ("ZERO", 5)])
    rows = [{"jm_KSC_CD": key, "sec_NM": "예시 " + key, "wg": weight, "cu_ITEM_CNT": "1.5",
             "val_AM": 100, "std_DT": day} for key, weight in weights]
    return json.dumps({"std_DT": day, "pdfList": rows, "page": {"page": 1, "totalElements": len(rows)}},
                      ensure_ascii=False).encode("utf-8-sig")


class RebalanceEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.run = {
            "scope": "public", "stale": False, "history_stale": False, "run_id": "test-run",
            "sha256": "a" * 64, "as_of": "2024-04-12T01:00:00+09:00",
            "funds": {"P": _fund("P", "passive"), "A": _fund("A", "active")},
        }
        self.enterContext(patch.object(reader, "NOTICES", {"P": (_NOTICE,), "A": (_NOTICE,)}))
        self.responses = {}
        for ticker in self.run["funds"]:
            code = "ISSUER-" + ticker
            for day in (_BEFORE, _AFTER):
                url = f"https://papi.aceetf.co.kr/api/funds/{code}/pdf?page=1&size=1000&std_dt={day.replace('-', '')}"
                self.responses[url, "https://www.aceetf.co.kr/fund/" + code] = _basket(day)
        self.fetch = self.enterContext(patch.object(reader, "_fetch_ace", side_effect=lambda *args: self.responses[args]))

    def capture(self):
        return reader.evidence(self.run, self.folder, fetch=True)

    def replay(self):
        self.fetch.side_effect = AssertionError("offline replay cannot fetch")
        return reader.evidence(self.run, self.folder)

    def test_capture_replays_each_mandate_with_matching_pricing_and_provenance(self):
        captured = self.capture()
        self.assertCountEqual([call.args for call in self.fetch.call_args_list], self.responses)
        self.assertEqual(captured, self.replay())
        for ticker, fund in self.run["funds"].items():
            data = captured[ticker]
            self.assertTrue(data["retrospective_only"])
            self.assertEqual(data["ace_sha256"], self.run["sha256"])
            self.assertEqual(data["strategy"], fund["strategy"])
            self.assertEqual(data["market_audit"], "test-audit")
            self.assertEqual(data["evidence_sha256"], reader._digest({k: v for k, v in data.items()
                                                                      if k != "evidence_sha256"}))
            window, = data["windows"]
            self.assertEqual(window["anchor"], _ANCHOR)
            for side, day, price in (("before", _BEFORE, 101), ("after", _AFTER, 104)):
                obs = window[side]
                self.assertEqual(obs["prices"], {"date": day, "nav": price})
                path = self.folder / ticker / (day + ".json")
                self.assertEqual(path.read_bytes(), _basket(day))
                self.assertEqual(obs["source"]["sha256"], hashlib.sha256(_basket(day)).hexdigest())
                self.assertEqual(obs["source"], json.loads(path.with_suffix(".source.json").read_bytes()))

    def test_html_does_not_assign_missing_sides_to_zero(self):
        from tuna_farm.rebalance_render import render
        item = self.capture()["P"]
        for obs in ("before", "after"):
            item["windows"][0][obs]["prices"].update(verified_close=101, premium_bps=0)
        item["windows"][0]["rows"][0]["name"] = "<script>name</script>"
        page = render("evidence", item, "light")
        self.assertIn("미확인", page)
        self.assertIn("이전만", page)
        self.assertIn("이후만", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("<script>", page)

    def test_unpaired_rows_are_unknown_and_paired_weights_preserve_issuer_rounding(self):
        window, = self.capture()["P"]["windows"]
        self.assertEqual(window["paired"], 3)
        self.assertAlmostEqual(window["before"]["weight"], 1.0001)
        self.assertAlmostEqual(window["after"]["weight"], 1)
        self.assertAlmostEqual(window["paired_weight_before"], .70)
        self.assertAlmostEqual(window["paired_weight_after"], .65)
        rows = {row["security_id"]: row for row in window["rows"]}
        for sid, missing, status in (("NEW", "before", "after_only"), ("OLD", "after", "before_only")):
            self.assertEqual(rows[sid]["status"], status)
            self.assertIsNone(rows[sid][missing])
            self.assertIsNone(rows[sid]["delta"])
        self.assertEqual(rows["ZERO"]["status"], "paired")
        self.assertEqual(rows["ZERO"]["delta"], .05)
        self.assertAlmostEqual(rows["EQ"]["delta"], -.12)
        self.assertAlmostEqual(rows["AB"]["delta"], .02)

    def test_replay_rejects_tampered_bytes_and_wrong_fund_or_time(self):
        self.capture()
        path = self.folder / "P" / (_BEFORE + ".json")
        source = path.with_suffix(".source.json")
        expected = json.loads(source.read_bytes())
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaises(ValueError):
            self.replay()
        path.write_bytes(_basket(_BEFORE))
        for change in ({"url": expected["url"].replace("ISSUER-P", "ISSUER-A")},
                       {"retrieved_at": "2024-04-04T14:59:59Z"}, {"retrieved_at": "2999-01-01T12:00:00Z"},
                       {"retrieved_at": "2024-04-06T00:00:00"}):
            source.write_text(json.dumps({**expected, **change}), encoding="utf-8")
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.replay()
        # Midnight on the observation date in Korea.
        source.write_text(json.dumps({**expected, "retrieved_at": "2024-04-04T15:00:00Z"}), encoding="utf-8")
        self.assertEqual(self.replay()["P"]["windows"][0]["before"]["date"], _BEFORE)

    def test_bad_observation_date_rejected_before_recording(self):
        self.fetch.side_effect = lambda *_: _basket(_AFTER)
        with self.assertRaises(ValueError):
            self.capture()
        self.assertFalse(list(self.folder.rglob("*.json")))

    def test_missing_nav_cannot_expand_the_window_or_bridge_the_anchor(self):
        fund = self.run["funds"]["P"]
        original = fund["nav"]
        for day in (_BEFORE, _ANCHOR, _AFTER):
            fund["nav"] = [row for row in original if row["date"] != day]
            fund["market_check"]["missing_nav"] = [day]
            with self.subTest(day=day), self.assertRaises(ValueError):
                self.capture()
        self.fetch.assert_not_called()

    def test_stale_or_account_snapshot_rejected_before_network_access(self):
        for changes in ({"scope": "accounts"}, {"stale": True}, {"history_stale": True}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                reader.evidence({**self.run, **changes}, self.folder, fetch=True)
        self.fetch.assert_not_called()
