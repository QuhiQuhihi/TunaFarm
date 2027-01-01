"""Temporary, synthetic sources only. Rendering must never write, refresh or register a study."""

import sqlite3
import unittest
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from tuna_farm import (
    feed_archive,
    feed_quality,
    theme_feed_store,
    theme_feeds,
    theme_universe,
)
from tuna_farm.widget_feed_status import render


class WidgetFeedStatusTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.feeds = self.home / "feeds"
        self.inputs = self.home / "research_inputs"
        self.desk = SimpleNamespace(team_home=self.home, personal=False)

    def publish(self, *, old=False, gap=False):
        stamp = (datetime.now(UTC) - timedelta(hours=48 if old else 1)).isoformat()
        sources = {"private-source": {"status": "partial" if gap else "ok", "checked_at": stamp}}
        case = {"source_date": "2022-01-01", "source_time": stamp,
                "source_url": "private-url", "source_version": "private-revision",
                "observations": {"US": [{"date": "2022-01-04", "observed": ["A"], "missing": []}]},
                "us_prices": [{"date": "2022-01-04", "close": 987654, "source": "private-source"}]}
        roster = [{"role": "candidate", "symbol": "A", "identifier": "private-sid", "listing_id": 1,
                   "country": "US", "layer": "private-layer", "statement": {"name": "private-name", "id": "I"}}]
        meta = {"audit_id": "audit", "snapshot": "release", "first_seen": stamp, "cases": {"T01": case}}
        view = {"updated_at": stamp, "sources": sources, "cases": {"T01": {
            "notion": "local" if gap else "unchanged", "roster": roster, "kr": {"K": {}},
            "us": "U", "us_name": "private-fund"}}}
        facts = [{"filed": "2022-01-01", "period_kind": "quarter", "start": "2021-07-01", "end": "2021-09-30",
                  "available_at": None if gap else "2022-01-03T14:00:00Z", "accession": "a1",
                  "source_url": "private-url", "metric": "revenue", "value": 987654, "unit": "USD", "concept": "c1"}]
        kr = {"funds": {"K": {"name": "private-fund", "prices": [
            {"date": "2022-01-04", "market_price": 100, "nav": None if gap else 100, "aum_krw": 10,
             "units": None, "source": "private-source"}], "baskets": [
            {"date": "2022-01-04", "date_basis": "requested" if gap else "reported",
             "rows": [], "source": "private-source"}]}}}
        holdings = [{"ticker": "U", "as_of": "2022-01-04", "filed_on": "2022-02-01", "accepted_at": stamp,
                     "acquired_at": stamp, "accession": "a2", "url": "private-url", "rows": []}]
        version = theme_universe.archive(self.feeds / "views", view)
        theme_feed_store.publish(self.feeds, version, view, meta, [("A", "I", "SEC", facts, stamp, "v1")],
                                 kr, holdings)
        theme_universe.save(self.feeds / "published.json", {"version": version})
        theme_universe.save(self.feeds / "run.json", {"started": stamp, "finished": stamp, "sources": sources,
                                                      "published": True})
        return version

    def page(self, **params):
        def state():
            return {p: (p.stat().st_mtime_ns, p.read_bytes()) if p.is_file() else None for p in self.home.rglob("*")}

        before = state()
        with (patch.object(feed_quality, "sync") as sync, patch.object(theme_feeds, "update") as update,
              patch.object(feed_archive, "capture") as capture):
            data = render(self.desk, params)
            for action in (sync, update, capture):
                action.assert_not_called()
        self.assertEqual(state(), before)
        for hidden in ("private-", self.home.name, "987654", "<script", "<form", "file://", "http://"):
            self.assertNotIn(hidden, data)
        self.assertIn("수집·보관 현황", data)
        return data

    def test_current_and_last_check_do_not_mutate_any_files(self):
        version = self.publish()
        self.assertIn("보관본이 없습니다", self.page())
        self.assertEqual(feed_quality.sync(self.home)["status"], "ok")
        page = self.page(theme="light")
        for term in ('class="tf light"', "정상", "버전이 일치합니다", "마지막 보관 점검", "KST", version,
                     "재무 항목 1행", "2022-01-04", "한국 비교 ETF", "미국 후보 종목"):
            self.assertIn(term, page)

    def test_stale_partial_release_is_distinct_from_last_archive(self):
        first = self.publish()
        feed_quality.sync(self.home)
        new = self.publish(old=True, gap=True)
        page = self.page()
        for term in (first, new[:12], "버전이 다릅니다", "확인 필요", "36시간", "누락 1행",
                     "일부 1", "요청일만 확인 1건", "보관본 사용 1", "시점 검증에서 제외"):
            self.assertIn(term, page)

    def test_failed_refresh_does_not_hide_previous_verified_archive(self):
        version = self.publish()
        feed_quality.sync(self.home)
        theme_universe.save(self.feeds / "run.json", {"finished": datetime.now(UTC).isoformat(), "published": False,
                                                      "sources": {"private-source": {"status": "failed"}}})
        self.assertTrue(feed_quality.record_failure(self.home))
        page = self.page()
        for term in ("최근 수집 실패", "직전 반영본", "실패 1", "마지막 보관본", version):
            self.assertIn(term, page)
        (self.feeds / "published.json").unlink()
        page = self.page()
        self.assertIn("수집 실패", page)
        self.assertIn("대조할 수 없습니다", page)
        self.assertIn(version, page)
        self.assertNotIn("거래일별 관측", page)

    def test_invalid_archive_and_untrusted_check_are_withheld_independently(self):
        self.publish()
        feed_quality.sync(self.home)
        theme_universe.save(self.inputs / "quality.json", {
            "status": "blocked", "issues": ["<script>private-title"], "version": None, "checked_at": "private-time"})
        self.assertIn("마지막 보관 점검 기록을 확인할 수 없습니다", self.page())
        with closing(sqlite3.connect(self.inputs / "feeds.sqlite")) as db, db:
            db.execute("UPDATE fact SET value=0")
        page = self.page()
        self.assertIn("보관본 확인 보류", page)
        self.assertNotIn("버전이 일치합니다", page)
        self.assertIn("거래일별 관측", page)

    def test_in_progress_write_and_changed_release_id_withhold_archive(self):
        self.publish()
        feed_quality.sync(self.home)
        journal = self.inputs / "feeds.sqlite-journal"
        journal.write_bytes(b"private-journal")
        self.assertIn("보관본 확인 보류", self.page())
        journal.unlink()
        with closing(sqlite3.connect(self.inputs / "feeds.sqlite")) as db, db:
            db.execute("UPDATE releases SET version=?", ("a" * 64,))
        page = self.page()
        self.assertIn("보관본 확인 보류", page)
        self.assertNotIn("a" * 12, page)

    def test_empty_workspace_and_errors_do_not_create_or_expose_files(self):
        self.assertIn("조회", self.page())
        self.assertEqual(list(self.home.iterdir()), [])
        with patch.object(feed_quality, "audit", side_effect=OSError("private-reason")):
            self.assertIn("조회 보류", self.page())
        self.publish()
        (self.home / ".git").mkdir()
        self.assertNotIn("거래일별 관측", self.page())
        self.desk.team_home = Path("private-relative")
        self.assertIn("조회 보류", self.page())

    def test_only_team_theme_is_accepted(self):
        with patch.object(feed_quality, "audit") as audit:
            for params in ({"fund_id": "A"}, {"theme": "unknown"}, {"path": "private-input"}, {"theme": None}):
                with self.subTest(params=params), self.assertRaises(ValueError):
                    render(self.desk, params)
            self.desk.personal = True
            with self.assertRaises(ValueError):
                render(self.desk, {})
            audit.assert_not_called()
