"""The research desk can load both dated events and ACE funds without a matched notice."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from test_rebalance_evidence import _fund

from tuna_farm import rebalance_evidence as reader


class SemiconductorEventTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.run = {
            "scope": "public", "stale": False, "history_stale": False, "run_id": "pilot",
            "sha256": "a" * 64, "as_of": "2026-12-26T07:00:00+09:00",
            "funds": {ticker: _fund(ticker, "passive") for ticker in ("469150", "446770", "0279G0", "0252V0")},
        }
        for ticker in ("483340", "483320", "483330", "0127P0", "494330", "0221Z0"):
            self.run["funds"][ticker] = _fund(ticker, "active")
        self.fetch = self.enterContext(patch.object(reader, "_fetch_ace", side_effect=AssertionError))

    def test_selected_notices_use_issuer_dates_and_keep_fund_order(self):
        with patch.object(reader, "_window", side_effect=lambda folder, fund, notice, fetch: notice) as windows:
            data = reader.evidence(self.run, self.folder)
        self.assertEqual(list(data), list(self.run["funds"]))
        self.assertEqual(windows.call_count, 4)
        for ticker, number, date, anchor in (("469150", "7563", "2026-12-09", "2026-12-14"),
                                             ("446770", "7202", "2026-10-22", "2026-11-05"),
                                             ("483340", "4781", "2025-12-02", "2025-12-04"),
                                             ("494330", "7564", "2026-12-09", "2026-12-14")):
            notice, = data[ticker]["windows"]
            self.assertEqual(notice[:3], ("ACE " + number, date, anchor))
            self.assertEqual(notice[4], "https://www.aceetf.co.kr/cs/notice/" + number)
        self.assertIn("구성종목 파일 반영 예정일", data["483340"]["windows"][0][3])
        self.assertIn("비교지수", data["494330"]["windows"][0][3])

    def test_no_dated_notice_keeps_the_fund_without_fetching_or_guessing(self):
        selected = ["0252V0", "0279G0", "483320", "483330", "0127P0", "0221Z0"]
        self.run["funds"] = {key: self.run["funds"][key] for key in selected}
        data = reader.evidence(self.run, self.folder, fetch=True)
        self.assertEqual(list(data), selected)
        for key, row in data.items():
            self.assertEqual(row["fund_id"], key)
            self.assertEqual(row["windows"], [])
            self.assertTrue(row["retrospective_only"])
        self.fetch.assert_not_called()

    def test_unrecognized_empty_or_mismatched_selection_fails_before_fetch(self):
        first = self.run["funds"]["469150"]
        for funds in ({}, {"469150": first, "unknown": _fund("unknown", "passive")}, {"446770": first}):
            with self.subTest(funds=tuple(funds)), self.assertRaises(ValueError):
                reader.evidence({**self.run, "funds": funds}, self.folder, fetch=True)
        self.fetch.assert_not_called()

    def test_older_replay_notices_remain_available(self):
        for ticker, expected in (("0155M0", ["ACE 7223", "ACE 6602"]),
                                 ("0087F0", ["Solactive 71788"]), ("435040", ["ACE 5383"])):
            self.assertEqual([notice[0] for notice in reader.NOTICES[ticker]], expected)
