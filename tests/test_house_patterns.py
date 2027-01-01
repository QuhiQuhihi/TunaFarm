"""Local synthetic listing profiles. No fund positions or test portfolios are inputs."""

import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from history_fixture import END, UPDATED, create_snapshot

from tuna_farm import history, house_patterns


class HousePatternsTests(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(TemporaryDirectory()))
        self.path = home / "synthetic.sqlite"
        self.markets = home / "history"
        self.desk = SimpleNamespace(markets=SimpleNamespace(home=self.markets),
                                    catalog={"000001": {"name": "do-not-display"}})
        create_snapshot(self.path)

    def register(self, profile=True):
        if profile:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.executescript("""
                    ALTER TABLE etf_master ADD COLUMN provider TEXT;
                    ALTER TABLE etf_master ADD COLUMN name TEXT;
                    UPDATE etf_master SET provider='한국투자신탁운용',
                        name='Example ACE top3+ valuechain <script>not-a-label</script>';
                """)
        report = history.register(self.path, self.markets)
        self.assertFalse(report["failures"])
        return report

    def test_verified_release_membership_dates_and_no_private_catalog_or_price_output(self):
        report = self.register()
        before = self.path.read_bytes()
        html = house_patterns.render(self.desk, {"theme": "light"})
        self.assertEqual(before, self.path.read_bytes())
        for value in (END, UPDATED, report["audit_id"], report["release"]["snapshot_id"],
                      "등록 상품 1/1건 대조", "자사 1건", "타사 0건", "tf light", "신상품 실험에 쓰지 않습니다",
                      "자사 전체와 같습니다"):
            self.assertIn(value, html)
        for value in ("not-a-label", "do-not-display", str(self.path), "수익률"):
            self.assertNotIn(value, html)
        self.desk.catalog = {}
        empty = house_patterns.render(self.desk, {})
        self.assertIn("등록 ACE 0건", empty)
        self.assertIn("자사 1건", empty)
        self.assertNotIn("자사 전체와 같습니다", empty)

    def test_naming_rules_overlap_deduplication_and_provider_identity(self):
        rows = [
            ("a", "XKRX", "matched", "한국투자신탁운용", "Issuer ACE top4 Plus", "active", END),
            ("b", "XKRX", "KRX", "한국투자신탁운용", "Issuer ACE ValueChain", "passive", END),
            ("c", "XKRX", "KRX", "한국투자신탁운용", "ACE TOP10", "passive", END),
            ("d", "XKRX", "matched", "타사", "Value Chain TOP 3 +", "passive", END),
            ("e", "XKRX", "matched", "타사", "STOP3+ NONVALUE CHAIN", "active", END),
        ]
        (sample, own, others), dates, skipped = house_patterns._summarize(rows, {"a"}, END)
        self.assertEqual((dates, skipped), ([END], 0))
        self.assertEqual((sample["total"], sample["active"], sample["top"]), (1, 1, 1))
        self.assertEqual((own["total"], own["either"], own["prefix"]), (3, 2, 1))
        self.assertEqual((others["total"], others["top"], others["chain"], others["both"], others["either"]),
                         (2, 1, 1, 1, 1))

    def test_unverified_members_and_profile_dates_never_count_as_peers(self):
        rows = [
            ("a", "XKRX", "matched", "타사", "TOP4+", "active", END),
            ("b", "XKRX", "matched", "타사", "Issuer ACE TOP4+", "active", END),
            ("c", "XKRX", "matched", None, "TOP4+", "active", END),
            ("d", "XKRX", "matched", "타사", "TOP4+", "active", "2026-05-01"),
            ("e", "XKRX", "matched", "타사", "TOP4+", "active", None),
            ("f", "XKRX", "matched", "타사", "TOP4+", "active", END),
            ("f", "XKRX", "matched", "타사", "TOP4+", "active", END),
            ("g", "XKRX", "unknown", "타사", "TOP4+", "active", END),
        ]
        groups, dates, skipped = house_patterns._summarize(rows, {"a"}, END)
        self.assertEqual((skipped, dates), (len(rows), []))
        self.assertFalse(any(g["total"] for g in groups))
        missing = house_patterns._counts([(None, "active")])
        self.assertIn("보류", house_patterns._cell(missing, "either"))
        self.assertIn("100.0%", house_patterns._cell(missing, "active"))

    def test_symbols_include_verified_isin_for_products_outside_the_catalog(self):
        self.desk.catalog = {}
        self.register()
        self.assertEqual(house_patterns.verified_symbols(self.desk), {"000001"})
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("""
                ALTER TABLE etf_master ADD COLUMN isin TEXT;
                UPDATE etf_master SET asset_class='기타', provider='한국투자신탁운용(주)',
                       name='KINDEX 예시', isin='KR7000001000';
            """)
        self.register(profile=False)
        self.assertEqual(house_patterns.verified_symbols(self.desk), {"000001", "KR7000001000"})
        self.assertIn("집계 보류", house_patterns.render(self.desk, {}))
        with self.path.open("ab") as stream:
            stream.write(b"changed")
        with self.assertRaisesRegex(ValueError, "상품코드 확인 보류"):
            house_patterns.verified_symbols(self.desk)

    def test_historical_brand_aliases_do_not_match_unrelated_product_names(self):
        def row(code, alias, provider=None, as_of=END, identity="matched"):
            return (code, "XKRX", identity, provider, "Example", "active", as_of, "주식",
                    "2026-04-20", "KR7999999000", alias)

        rows = [row("1234B0", "KINDEX 예시"), row("123450", "ACE 국내"),
                row("123451", "Aerospace"), row("123452", "KINDEX", "다른 운용사"),
                row("123453", "ACE", as_of="2026-05-01"), row("123454", "ACE", identity="unknown")]
        release = (rows, {"current": "ok", "last_attempt": "ok"}, {"through": {"KR": END}})
        with patch.object(house_patterns, "_release", return_value=release):
            self.assertEqual(house_patterns.verified_symbols(self.desk), {"1234B0", "123450"})
        for empty in (Mock(), SimpleNamespace(), SimpleNamespace(markets=None)):
            self.assertFalse(house_patterns.verified_symbols(empty))

    def test_stale_registration_changed_bytes_and_missing_profile_fields(self):
        self.assertIn("집계 보류", house_patterns.render(self.desk, {}))
        self.register(profile=False)
        self.assertIn("집계 보류", house_patterns.render(self.desk, {}))
        self.register()
        history.register(self.path.with_name("missing.sqlite"), self.markets)
        self.assertIn("최근 갱신 실패", house_patterns.render(self.desk, {}))
        with self.path.open("ab") as stream:
            stream.write(b"changed")
        page = house_patterns.render(self.desk, {})
        self.assertIn("집계 보류", page)
        self.assertNotIn("자사 1건", page)

    def test_no_experiment_filters_or_raw_projection(self):
        for params in ({"fund_id": "000001"}, {"idea_id": "idea"}, {"raw": "true"}, {"theme": "unknown"}):
            with self.assertRaises(ValueError):
                house_patterns.render(self.desk, params)
