"""Offline parser, privacy and temporal boundary checks. Never write to a real desk."""

import hashlib
import json
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from tuna_farm import theme_dart as dart
from tuna_farm import theme_feed_view as panel
from tuna_farm import theme_feeds as feeds
from tuna_farm import theme_universe as universe


# LG CNS consolidated Q3 2026, receipt 20261116001319. Reduced to tested table cells.
def _tables():
    header = [
        ["연결 손익계산서"],
        ["제 40 기 3분기 2026.01.01 부터 2026.09.30 까지"],
        ["(단위 : 천원)"],
    ]
    data = [
        ["", "제 40 기 3분기", "제 39 기 3분기"],
        ["3개월", "누적", "3개월", "누적"],
        [
            "매출 (주4,22,28)",
            "1,664,301,369",
            "4,500,126,701",
            "1,522,342,589",
            "4,193,882,369",
        ],
        ["영업이익", "138,225,040", "360,302,121", "120,174,788", "339,859,503"],
    ]
    return "".join(
        "<table>"
        + "".join(
            "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in t
        )
        + "</table>"
        for t in (header, data)
    )


class ReportTests(unittest.TestCase):
    def test_direct_quarters_and_scale(self):
        rows = dart.parse(_tables().encode(), date(2026, 9, 30))
        self.assertEqual(
            [r["period_kind"] for r in rows], ["quarter", "nine_month"] * 2
        )
        self.assertEqual(rows[0]["value"], 1664301369000)
        self.assertEqual(rows[0]["start"], "2026-07-01")
        self.assertEqual(rows[1]["start"], "2026-01-01")
        self.assertEqual(rows[2]["value"], 138225040000)
        self.assertEqual(rows[2]["scale"], 1000)

    def test_no_silent_scope_or_period_switch(self):
        raw = _tables()
        for changed in [
            raw.replace("연결", "별도"),
            raw.replace("3개월", "누계"),
            raw.replace("2026.", "2025."),
            raw.replace("천원", ""),
            raw + raw,
        ]:
            with (
                self.subTest(changed=changed),
                self.assertRaises((KeyError, ValueError)),
            ):
                dart.parse(changed.encode(), date(2026, 9, 30))

    def test_cutoff_and_different_concepts(self):
        facts = [
            {
                **row,
                "filed": "2026-11-16",
                "accession": "20261116001319",
                "source_url": "https://dart.fss.or.kr/",
            }
            for row in dart.parse(_tables().encode(), date(2026, 9, 30))
        ]
        self.assertIsNone(feeds.latest_quarter(facts, "KRW", cutoff="2026-11-16"))
        self.assertEqual(
            feeds.latest_quarter(facts, "KRW", cutoff="2026-11-17")["operating_income"],
            138225040000,
        )
        self.assertIsNone(feeds.latest_quarter(facts, "USD"))
        facts.append({**facts[0], "value": facts[1]["value"]})
        self.assertIsNone(feeds.latest_quarter(facts, "KRW")["revenue"])
        self.assertEqual(feeds.latest_quarter(facts, "KRW")["conflicts"], ["revenue"])

    def test_later_reissue_does_not_rewrite_old_selection(self):
        r = {
            **dart.parse(_tables().encode(), date(2026, 9, 30))[0],
            "filed": "2026-11-16",
            "accession": "20261116001319",
            "source_url": "https://dart.fss.or.kr/",
        }
        versions = [r, {**r, "filed": "2026-11-17", "accession": "test"}]
        self.assertEqual(
            feeds.latest_quarter(versions, "KRW", cutoff="2026-11-17")["accession"],
            r["accession"],
        )
        self.assertIsNone(feeds.latest_quarter([r, {**r, "accession": "test"}], "KRW"))


class FeedTests(unittest.TestCase):
    def test_amendment_distinct_from_mirror_copy(self):
        item = {
            "ticker": "A",
            "as_of": "2026-01-31",
            "accession": "v1",
            "source": "XSL",
            "rows": [{"market_value_usd": 100}],
        }
        mirror = {**item, "source": "mirror"}
        amended = {**item, "accession": "v2"}
        self.assertEqual(feeds._filings([item, mirror, amended]), [item, amended])
        with self.assertRaises(ValueError):
            feeds._filings([item, {**mirror, "rows": []}])

    def test_broken_index_preserves_last_publication(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "current.sqlite"
            path.write_bytes(b"prior")
            with self.assertRaises(KeyError):
                feeds.theme_feed_store.publish(Path(tmp), "", {}, {}, [], {}, [])
            self.assertEqual(path.read_bytes(), b"prior")
            self.assertEqual(list(Path(tmp).iterdir()), [path])

    def test_coverage_is_not_historical_membership(self):
        self.assertEqual(
            universe.coverage(
                {"2026-04-01": {"A"}, "2026-04-02": {"A"}, "2026-04-03": set()},
                ["A"],
                "2026-04-02",
            ),
            [{"date": "2026-04-03", "observed": [], "missing": ["A"]}],
        )

    def test_roster_is_pinned_and_no_control_leakage(self):
        ref = {
            "url": "https://app.notion.com/",
            "edited_at": "2026-01-01",
            "title": "시장 지도",
        }
        seed = {
            **ref,
            "code": "T01",
            "tables": [
                [["구분", "편입 후보"], ["기업", "A"]],
                [["구분", "종목"], ["제외", "B"]],
            ],
        }
        case = {"references": [ref], "code": "T01", "owns": ["A"], "excluded": ["B"]}
        self.assertEqual(
            [r["role"] for r in universe.members(seed, case)],
            ["candidate", "comparison"],
        )
        for edits in ({"owns": ["A", "B"]}, {"excluded": ["A"]}, {"owns": ["A", "A"]}):
            with self.assertRaises(ValueError):
                universe.members(seed, {**case, **edits})
        with self.assertRaises(ValueError):
            universe.members({**seed, "edited_at": "2026-01-02"}, case)

    def test_tokenless_uses_frozen_source_without_network(self):
        with (
            patch.dict("os.environ", {}, clear=True),
            patch.object(universe, "_api") as api,
        ):
            self.assertEqual(universe.check_changes(None, {}), "local")
            api.assert_not_called()

    def test_private_snapshot_integrity(self):
        with TemporaryDirectory() as tmp:
            desk = SimpleNamespace(team_home=Path(tmp), personal=False)
            folder = Path(tmp) / "feeds"
            batch = {"id": "a", "cases": []}
            doc = {"batch": "a", "cases": {}, "updated_at": "2026-11-16T08:00:00Z"}
            version = universe.archive(folder / "views", doc)
            universe.save(folder / "published.json", {"version": version})
            self.assertIn("수집 현황", panel.render(desk, batch))
            self.assertIn("보류", panel.render(desk, {"id": "b"}))
            self.assertEqual(panel.render(desk, batch, {"code": "T03"}), "")
            universe.save(
                folder / "views" / (version + ".json"),
                {**doc, "cases": {"data": "private"}},
            )
            self.assertIn("보류", panel.render(desk, batch))
            self.assertNotIn("private", panel.render(desk, batch))
            desk.personal = True
            self.assertEqual(panel.render(desk, batch), "")

    def test_reject_untrusted_source(self):
        self.assertNotIn(
            "href", panel._link("https://www.sec.gov.example.org/x", "<tag>")
        )
        self.assertIn("&lt;tag&gt;", panel._link("https://www.sec.gov/x", "<tag>"))

    def test_cik_and_hash(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            ref = {"symbol": "A", "cik": "1234", "path": "data.json"}
            data = json.dumps({**ref, "records": []}).encode()
            (root / ref["path"]).write_bytes(data)
            ref["sha256"] = hashlib.sha256(data).hexdigest()
            self.assertEqual(feeds._facts(root, ref), [])
            for override in [
                {"cik": "123"},
                {"sha256": "123"},
                {"path": "../data.json"},
            ]:
                with self.assertRaises(ValueError):
                    feeds._facts(root, {**ref, **override})
