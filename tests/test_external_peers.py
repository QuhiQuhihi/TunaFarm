"""Curated peer profiles with an isolated, synthetic market release."""

import re
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from history_fixture import END, create_snapshot

from tuna_farm import external_peers as peers
from tuna_farm import history, peer_study


class ExternalPeerTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.path, self.home = root / "prices.db", root / "audit"
        self.desk = SimpleNamespace(markets=SimpleNamespace(home=self.home))

    def render(self, peer="", **extra):
        return peers.render(self.desk, {"peer": peer, **extra})

    def market(self, changes=""):
        create_snapshot(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                UPDATE listings SET identifier='390390.XKRX',symbol='390390' WHERE listing_id=1;
                UPDATE listings SET identifier='SMH.XNAS',symbol='SMH',mic='XNAS' WHERE listing_id=2;
                UPDATE etf_master SET identifier=(SELECT identifier FROM listings
                                                  WHERE listings.listing_id=etf_master.listing_id);
                UPDATE prices SET adjusted_close=111.1, close=111.1,high=111.1
                    WHERE listing_id=1 AND trade_date='2026-04-30';
                UPDATE prices SET adjusted_close=80.8, close=80.8,low=80.8
                    WHERE listing_id=2 AND trade_date='2026-04-30';
            """ + changes)
        audit = history.register(self.path, self.home)
        self.assertFalse(audit["failures"])
        return audit["audit_id"]

    def test_profiles_without_a_fund_market_or_agent(self):
        page = self.render("390390, smh, SOXX", theme="light")
        for value in ("3 / 20건", "KODEX 미국반도체", "반에크 반도체", "아이셰어즈 반도체", "같은 지수명",
                      "2026-12-23", "2026-11-30", "2026-09-30", "시세 대조 보류", 'class="tf light"'):
            self.assertIn(value, page)
        self.assertNotIn("라운드힐", page)
        self.assertIn("자료 기준일 미표기", self.render("479620"))
        self.assertIn("주주가치액티브", self.render("주주환원"))
        self.assertIn("캠브리아", self.render("주주환원"))
        self.assertIn("일치하는 조사 자료가 없습니다", self.render("ACE"))

    def test_no_in_house_candidate_or_fit_can_enter_search_or_output(self):
        page = self.render()
        for own, pair in peer_study.catalog().items():
            self.assertNotIn(own, page)
            for item in pair:
                self.assertNotIn(item["fit"], page)
        kr, us = peer_study.catalog()["446770"]
        for changed in (dict(kr, code="469150"), dict(kr, name="ACE 상품"), dict(kr, url="javascript:alert(1)")):
            with patch.object(peer_study, "catalog", return_value={"anything": (changed, us)}):
                result = self.render()
                self.assertNotIn("KODEX", result)
                self.assertNotIn("ACE 상품", result)
                self.assertNotIn("javascript:", result)
        for illegal in ({"fund_id": "469150"}, {"raw": "true"}, {"peer": "x" * 129}, {"peer": None}):
            with self.assertRaises(ValueError):
                peers.render(self.desk, illegal)
        self.assertNotIn("<script>", self.render("<script>"))

    def test_local_returns_are_separate_and_search_reuses_only_verified_panels(self):
        audit_id = self.market()
        with patch.object(history, "screen", wraps=history.screen) as screen:
            page = self.render("390390, SMH")
            local, overseas = page.split("미국 상장 참고 상품")
            self.assertIn("KRW", local)
            self.assertIn("+10.00%", local)
            self.assertIn("USD", overseas)
            self.assertIn("-20.00%", overseas)
            self.assertEqual(page.count("수정종가 21/21개"), 2)
            self.assertIn(END, page)
            self.assertIn(audit_id, page)
            self.assertNotIn("-20.00%", self.render("390390"))
            self.assertEqual(screen.call_count, 1)
            self.assertNotIn("446770.XKRX", screen.call_args.kwargs["identifiers"])

    def test_one_bad_price_blocks_only_that_return_and_stale_release_blocks_all(self):
        self.market("UPDATE prices SET adjusted_close=NULL,flags=4 WHERE listing_id=1 AND trade_date='2026-04-22';")
        page = self.render("390390, SMH")
        self.assertIn("수정종가 20/21개", page)
        self.assertIn("-20.00%", page)
        self.assertNotIn("+10.00%", page)
        self.assertTrue(history.register(self.path.parent / "absent.db", self.home)["failures"])
        stale = self.render("390390, SMH")
        self.assertIn("시세 대조 보류", stale)
        self.assertNotIn("-20.00%", stale)
        self.assertIn("반에크 반도체", stale)

    def test_market_prompts_refresh_without_writing_a_proposal(self):
        self.assertNotIn("OBS-", peers.opportunities(self.desk))
        audit = self.market()
        before = set(self.home.parent.rglob("*"))
        result = peers.opportunities(self.desk)
        self.assertEqual(result, peers.opportunities(self.desk))
        self.assertEqual(set(self.home.parent.rglob("*")), before)
        refs = re.findall("OBS-[a-f0-9]{16}", result)
        self.assertEqual(len(set(refs)), 2)
        for text in ("국내 · KRW · 1/10건", "미국 · USD · 1/10건", "반도체 공정별", "동일비중안", END, audit):
            self.assertIn(text, result)
        self.assertNotIn("<html", result)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE prices SET volume=700 WHERE listing_id=1 AND trade_date=?", (END,))
        history.register(self.path, self.home)
        updated = peers.opportunities(self.desk)
        self.assertNotIn(refs[0], updated)
        self.assertIn("OBS-", updated)

    def test_missing_price_or_split_blocks_a_prompt_for_that_market_only(self):
        self.market("""
            INSERT INTO etf_splits VALUES(1,1,'390390.XKRX','2026-04-24',2,1,2);
            UPDATE metadata SET value='1' WHERE key='etf_splits';
            UPDATE etf_event_coverage SET result='reported' WHERE listing_id=1 AND event_family='split';
            UPDATE etf_master SET split_status='reported' WHERE listing_id=1;
        """)
        result = peers.opportunities(self.desk)
        self.assertIn("국내 · KRW · 0/10건", result)
        self.assertIn("미국 · USD · 1/10건", result)
        self.assertNotIn("390390", result)
        self.assertEqual(result.count("OBS-"), 1)
