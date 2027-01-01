"""Offline contracts for evidence routing, time boundaries and publication."""

import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from tuna_farm import theme_investigator as search
from tuna_farm import theme_recovery as recovery
from tuna_farm import theme_recovery_view as view
from tuna_farm import theme_universe as store


class Cohorts(unittest.TestCase):
    def test_does_not_promote_later_design_or_additional_screening(self):
        source = {
            "map_rows": [
                [
                    ["레이어", "기업", "시장·티커"],
                    ["설비", "A", "한국 / 123456"],
                    ["설비", "B", "미국 / B"],
                ],
                [
                    ["기업", "코드", "단계", "사유"],
                    ["C", "미국 / C", "2단계 인접", "제외"],
                    ["D", "미국 / D", "이번 추가 검토", "추가 제외"],
                ],
            ],
            "screen": "전체: 3개 국내 순수군: 1개 123456",
            "final_names": {"123456": "A", "B": "B"},
        }
        rows, n, _, _ = recovery.reconstruct(source)
        self.assertEqual(n, 3)
        self.assertEqual([k for k, r in rows.items() if r["initial"]], ["123456", "C"])
        self.assertTrue(rows["B"]["final"])
        self.assertFalse(rows["D"]["initial"])
        with self.assertRaises(ValueError):
            recovery.reconstruct({**source, "final_names": {"C": "C"}})

    def test_count_conflict_is_retained_without_filling_by_subtraction(self):
        source = {
            "map_rows": [
                [["편입 후보"]],
                [
                    ["구분", "종목", "사유"],
                    ["유지 1", "A", "유지"],
                    ["추가 1", "B", "추가"],
                    ["제외 — 국내 1", "이름(123456)", "범위"],
                    ["검토 후 미추가", "D", "범위"],
                ],
            ],
            "screen": "전체 1개",
            "map_note": "2개 → 2개",
            "final_names": {"A": "A", "B": "B"},
        }
        rows, n, _, _ = recovery.reconstruct(source)
        self.assertEqual(n, 1)
        self.assertEqual({k for k, r in rows.items() if r["initial"]}, {"A", "123456"})
        with self.assertRaises(ValueError):
            recovery.reconstruct({**source, "map_note": "3개 → 2개"})

    def test_only_source_dated_before_cutoff(self):
        a = {"filed": "2026-08-14", "end": "2026-06-30", "form": "10-Q"}
        self.assertEqual(
            search.latest(
                [a, {**a, "filed": "2026-10-13", "form": "10-Q/A"}], "2026-10-13"
            )["form"],
            "10-Q",
        )
        self.assertIsNone(search.latest([a], "2026-08-14"))
        self.assertIsNone(search.latest([{**a, "end": "2026-09-30"}], "2026-10-13"))

    def test_no_adr_substitution_or_name_matching(self):
        peer = recovery._peer(
            "fund",
            "name",
            "2026-10-13",
            "pcf",
            "requested",
            [{"security_id": "US8030542042", "name": "SAP SE"}],
            "",
            {"DE0007164600": "SAP.DE"},
            {"SAP.DE": {"initial": True, "name": "SAP SE"}},
        )
        self.assertEqual(peer["matched"], [])
        self.assertEqual(peer["basis"], "requested")

    def test_disclosure_date_is_not_period_end(self):
        with TemporaryDirectory() as d:
            f = Path(d)
            data = {"ticker": "A", "filed_on": "2026-10-13", "as_of": "2026-06-30"}
            self.assertEqual(
                recovery.peers(f, {"us": "A"}, {}, {"links": {}}, [data], []), []
            )


class Investigation(unittest.TestCase):
    def test_try_standalone_only_if_consolidated_unavailable(self):
        one = {"filed": "2026-08-14"}
        for responses, n in [([one], 1), ([None, one], 2), ([None, None], 2)]:
            with (
                TemporaryDirectory() as d,
                patch.object(
                    search.theme_dart, "_fetch", side_effect=responses
                ) as fetched,
                patch.object(search, "_kr_file", return_value=[one]),
            ):
                rows, _ = search._find_dart(Path(d), "123456", {})
                self.assertEqual(fetched.call_count, n)
                self.assertEqual(bool(rows), one in responses)
                self.assertEqual(fetched.call_args.kwargs["standalone"], n == 2)

    def test_missing_market_database_reads_only_verified_cache(self):
        with (
            TemporaryDirectory() as d,
            patch.object(store, "_market_home", side_effect=sqlite3.OperationalError),
        ):
            root = Path(d)
            self.assertFalse(search.market(root, {"A"})[0]["items"])
            data = {"items": {"A": {}}, "audit": "one"}
            key = store.archive(root / "market", data)
            store.save(root / "market.json", {"version": key})
            self.assertEqual(search.market(root, {"A"}), (data, True))
            store.save(root / "market" / (key + ".json"), {})
            with self.assertRaises(ValueError):
                search.market(root, {"A"})

    def test_discovered_file_is_staged_and_never_replaces_a_decision(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            store.save(
                root / "incoming" / "candidates.json",
                {"sample": ["A", "A", {"ticker": "B"}, {"name": "C"}]},
            )
            matches = search.match_local(
                root,
                {
                    "listed_files": ["candidates.json"],
                    "research": {"T01": "sample"},
                    "search_folders": [],
                },
            )
            self.assertEqual(matches[0]["matches"]["T01"]["unique"], ["A", "B"])
            self.assertEqual(matches[0]["matches"]["T01"]["unresolved"], 2)
            self.assertFalse((root / "published.json").exists())

    def test_private_dashboard_and_tampering(self):
        with TemporaryDirectory() as d:
            desk = SimpleNamespace(team_home=d, personal=True)
            p = Path(d) / "feeds" / "reconstruction"
            key = store.archive(
                p / "versions",
                {
                    "batch": "a",
                    "cases": {},
                    "generated_at": "2026-10-14T00:00:00+09:00",
                },
            )
            store.save(p / "published.json", {"version": key})
            self.assertEqual(view.render(desk, {"id": "a"}), "")
            desk.personal = False
            self.assertIn("복원", view.render(desk, {"id": "a"}))
            self.assertIn("보류", view.render(desk, {"id": "b"}))
            store.save(p / "versions" / (key + ".json"), {})
            self.assertIn("보류", view.render(desk, {"id": "a"}))
            self.assertEqual(view.render(desk, {"id": "a"}, {"code": "T03"}), "")
