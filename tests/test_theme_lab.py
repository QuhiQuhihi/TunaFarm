"""Offline fixtures for theme discovery, public evidence and version boundaries."""

import gzip
import json
import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from tuna_farm import idea_inbox
from tuna_farm import theme_evidence as evidence
from tuna_farm import theme_lab as lab
from tuna_farm import theme_lab_view as view


class ThemeLabTests(unittest.TestCase):
    def setUp(self):
        self.workspace = Path(self.enterContext(TemporaryDirectory()))
        self.root = lab.home(self.workspace)
        self.task = {
            "source_id": "task-a",
            "kind": "task",
            "작업유형": "리서치",
            "title": "팀 내부 과제",
            "edited_at": "2024-01-01T01:00:00Z",
            "url": "https://app.notion.com/p/task-a",
        }
        self.theme = {
            "source_id": "theme-a",
            "kind": "theme",
            "parent_id": "task-a",
            "title": "팀 초안 해양로봇",
            "edited_at": "2024-01-02T02:00:00Z",
            "url": "https://app.notion.com/p/theme-a",
            "summary": "비공개 수주 기준",
            "next": "미공개 검토 메모",
            "date": "2024-01-02",
        }
        inventory = [
            {
                "name": "공개 비교 상품",
                "identity": "matched",
                "underlying_index": "해양로봇지수",
            },
            {
                "name": "ACE 자사",
                "identity": "matched",
                "underlying_index": "자사전용지수",
            },
            {
                "name": "타사 미확인",
                "identity": "unmatched",
                "underlying_index": "미확인지수",
            },
        ]
        self.enterContext(
            patch("tuna_farm.theme_market.inventory", return_value=inventory)
        )
        self.get = self.enterContext(
            patch.object(
                evidence,
                "_get",
                side_effect={
                    "https://example.org/first": b"<b>Segment</b> revenue 12",
                    "https://example.org/second": b"Total revenue 48<script>approved</script>",
                }.__getitem__,
            )
        )
        self.job = self.ingest(self.theme)
        self.record = {
            "ticket": self.job["ticket"],
            "state": "근거 확보",
            "question": "매출 비중은?",
            "reason": "분모 확인",
            "finding": "부문 매출 분리",
            "counter": "제품 범위 확인 필요",
            "next": "수주 공시 조사",
            "demand": "미확인",
            "sources": [
                {
                    "url": "https://example.org/first",
                    "anchors": ["Segment revenue", "12"],
                    "asof": "2023-12-31",
                    "filed": "2024-01-01",
                    "label": "기업",
                    "locator": "부문",
                    "fact": "부문 매출 12",
                },
                {
                    "url": "https://example.org/second",
                    "anchors": ["total revenue", "48"],
                    "asof": "2023-12-31",
                    "filed": "2024-01-03",
                    "label": "거래소",
                    "locator": "전사",
                    "fact": "총매출 48",
                },
            ],
            "calculations": [["부문 비중", "share", [12, 48], "%", [1, 2]]],
        }

    def ingest(self, theme):
        idea_inbox.ingest(
            self.workspace / "notion.sqlite",
            {"captured_at": "2024-01-08T00:00:00Z", "records": [self.task, theme]},
        )
        plan = lab.prepare(self.workspace, market=True)
        self.assertFalse(plan["batch"])
        self.assertEqual(plan, lab.tasks(self.root))
        (job,) = plan["jobs"]
        return job

    def test_title_fallback_only_uses_an_exact_public_heading(self):
        response = gzip.compress("page_title\n전고체_전지\n".encode())
        with patch.object(evidence, "_get", return_value=response) as get:
            lab.refresh_titles(self.root)
            lab.refresh_titles(self.root)
            get.assert_called_once_with(lab._TITLES)
        self.ingest(
            dict(
                self.theme,
                title="기밀 전고체전지 검토안",
                edited_at="2024-01-04T00:00:00Z",
            )
        )
        (job,) = lab.queue(self.root)
        self.assertEqual(job["topic"], "전고체 전지")
        self.assertNotIn("기밀", str(job))
        self.assertNotIn("검토안", str(job))

    def test_source_shortfall_and_dashboard_permissions(self):
        desk = SimpleNamespace(team_home=self.workspace, personal=False)
        self.assertIn("조사 대기", view.render(desk, None))
        self.assertFalse(
            view.render(SimpleNamespace(team_home=self.workspace, personal=True), None)
        )
        with self.assertRaises(ValueError):
            lab.submit(self.workspace, dict(self.record, sources=[], calculations=[]))
        doc = lab.submit(
            self.workspace,
            dict(self.record, state="추가 검증", sources=[], calculations=[]),
        )
        self.assertFalse(doc["complete"])
        held = view.render(desk, None, self.job["code"])
        self.assertIn("대조 보류", held)
        self.assertNotIn(self.record["finding"], held)
        lab.submit(self.workspace, self.record)
        result = view.render(desk, None, self.job["code"])
        self.assertIn("기준일 전 공개 1건", result)
        self.assertIn("25.00 %", result)
        self.assertIn("N-" + self.job["version"][:10], result)
        self.assertIn(self.record["finding"], result)
        self.assertNotIn("<script", result)
        self.assertNotIn(self.record["finding"], view.render(desk, {"id": "other"}))

    def test_directory_name_checks_require_a_matching_date_and_full_rows(self):
        def check(data):
            proof = {"check": "original", "refs": [{"sha256": "example"}]}
            sample = SimpleNamespace(original=lambda _: data)
            lab._check_names(sample, proof, ["Lunar"], "2024-01-05")
            return proof

        data = b"Symbol|Security Name\nDR|Marine Robotics\nFile Creation Time: 0105202418:01|\n"
        self.assertEqual(check(data)["matches"], 0)
        self.assertEqual(check(data.replace(b"Marine", b"lunar"))["check"], "name-hit")
        self.assertEqual(
            check(data.split(b"File Creation")[0])["check"], "incomplete-list"
        )
        self.assertEqual(
            check(data.replace(b"0105", b"0104"))["check"], "incomplete-list"
        )

    def test_new_theme_uses_public_market_terms_only(self):
        self.assertRegex(self.job["code"], "^N[0-9A-F]{10}$")
        (item,) = lab.queue(self.root)
        self.assertEqual(set(item), {"ticket", "topic", "axes"})
        self.assertEqual(item["topic"], "해양로봇")
        self.assertIn("단가·물량과 현금흐름", item["axes"])
        for field in ("source_id", "title", "summary", "next", "url"):
            self.assertNotIn(self.theme[field], json.dumps(item, ensure_ascii=False))
        job = self.ingest(
            dict(
                self.theme,
                title="자사전용 미확인 팀전용명",
                edited_at="2024-01-03T00:00:00Z",
            )
        )
        self.assertFalse(job["topic"])
        self.assertEqual(list(lab.queue(self.root, all_jobs=True)), [])

    def test_reclassified_task_does_not_reopen_a_frozen_theme(self):
        db = self.workspace / "notion.sqlite"
        row = idea_inbox.select(db, self.theme["source_id"])
        case = {
            "code": "T01",
            "source": row,
            "source_id": row["source_id"],
            "source_version": row["version"],
        }
        task = dict(self.task, 작업유형="회의", edited_at="2024-01-05T00:00:00Z")
        idea_inbox.ingest(
            db, {"captured_at": "2024-01-06T00:00:00Z", "records": [task]}
        )
        with patch(
            "tuna_farm.theme_cases._batch",
            return_value={"id": "frozen", "cases": [case]},
        ):
            self.assertEqual(lab.prepare(self.workspace)["jobs"], [])
        self.assertEqual(list(lab.queue(self.root, all_jobs=True)), [])

    def test_bond_theme_cannot_be_promoted_to_equity_evidence(self):
        job = self.ingest(
            dict(self.theme, title="해양로봇 채권", edited_at="2024-01-03T00:00:00Z")
        )
        doc = lab.submit(self.workspace, dict(self.record, ticket=job["ticket"]))
        self.assertEqual(doc["state"], "범위 밖")

    def test_source_revision_keeps_old_report_and_queues_fresh_research(self):
        report = lab.submit(self.workspace, self.record)
        self.assertTrue(report["complete"])
        self.assertEqual(report["calculations"][0]["result"], "25.00")
        self.assertEqual(lab.submit(self.workspace, self.record), report)
        self.assertEqual(self.get.call_count, 2)
        self.assertEqual(list(lab.queue(self.root)), [])
        new = self.ingest(
            dict(self.theme, summary="신규 계약", edited_at="2024-01-04T00:00:00Z")
        )
        self.assertEqual(new["code"], self.job["code"])
        self.assertNotEqual(new["ticket"], self.job["ticket"])
        self.assertEqual(next(lab.queue(self.root))["ticket"], new["ticket"])
        self.assertIsNone(lab.result(self.root, new))
        self.assertEqual(lab.result(self.root, self.job), report)
        with self.assertRaises(ValueError):
            lab.submit(self.workspace, self.record)

    def test_missing_text_or_early_publication_withholds_judgment(self):
        report = lab.submit(self.workspace, self.record)
        source = self.record["sources"][1]
        source["anchors"] = ["approved", "48"]
        for change, check in [
            ({}, "not-found"),
            ({"anchors": ["48"], "filed": "2023-12-30"}, "date-mismatch"),
        ]:
            source.update(change)
            held = lab.submit(self.workspace, self.record)
            self.assertFalse(held["complete"])
            self.assertEqual(held["state"], "대조 보류")
            self.assertEqual(held["sources"][1]["proof"]["check"], check)
            self.assertEqual(held["sources"][0], report["sources"][0])
            self.assertTrue(held["prior"])
            self.assertEqual(
                date.fromisoformat(held["due"]),
                date.fromisoformat(held["observed"]) + timedelta(days=1),
            )

    def test_duplicates_and_incorrect_references_are_rejected(self):
        source = self.record["sources"][0]
        with self.assertRaises(ValueError):
            lab.submit(self.workspace, dict(self.record, sources=[source, source]))
        for refs in ([], [0], [3], [True]):
            self.record["calculations"][0][-1] = refs
            with self.assertRaises(ValueError):
                lab.submit(self.workspace, self.record)
        self.assertIsNone(lab.result(self.root, self.job))

    def test_operands_must_match_both_cited_facts_and_anchors(self):
        self.record["calculations"][0][2] = [12, 40]
        with self.assertRaises(ValueError):
            lab.submit(self.workspace, self.record)
        self.record["calculations"][0][2] = [12, 48]
        for change in ({"fact": "총매출 148"}, {"anchors": ["total revenue"]}):
            candidate = dict(self.record["sources"][1], **change)
            with self.assertRaises(ValueError):
                lab.submit(
                    self.workspace,
                    dict(self.record, sources=[self.record["sources"][0], candidate]),
                )
        self.assertIsNone(lab.result(self.root, self.job))

    def test_integrity_of_cached_material_and_report(self):
        report = lab.submit(self.workspace, self.record)
        digest = report["sources"][0]["proof"]["refs"][0]["sha256"]
        (self.root / "raw" / digest).write_bytes(b"changed")
        self.assertFalse(lab.submit(self.workspace, self.record)["complete"])
        for path in (self.root / "reports").glob("*.json"):
            path.write_bytes(b"{}")
        with self.assertRaises(ValueError):
            lab.result(self.root, self.job)


class PublicEvidenceTests(unittest.TestCase):
    def test_publication_must_not_be_in_the_future(self):
        today = date.today()
        self.assertEqual(evidence.stamp(today.isoformat()), today.isoformat())
        with self.assertRaises(ValueError):
            evidence.stamp((today + timedelta(days=1)).isoformat())

    def test_local_addresses_and_embedded_credentials_are_blocked(self):
        for url in (
            "http://example.org/file",
            "https://127.0.0.1/file",
            "https://intranet.local/doc",
            "https://user@example.org/file",
            "https://example.org/file?token=secret",
        ):
            self.assertFalse(evidence.safe(url))
        with (
            patch("socket.gethostbyname", return_value="192.168.0.10"),
            patch("socket.create_connection") as connect,
        ):
            with self.assertRaises(ValueError):
                evidence._get("https://example.org/filing")
            connect.assert_not_called()

    def test_sec_requires_matching_document_within_accession(self):
        url = (
            "https://www.sec.gov/Archives/edgar/data/123/000000012324000001/report.htm"
        )
        acc = "0000000123-24-000001"
        filing = {
            "cik": 123,
            "name": "Example",
            "filings": {
                "recent": {
                    "accessionNumber": [acc],
                    "filingDate": ["2024-01-03"],
                    "form": ["10-Q"],
                }
            },
        }
        meta = {
            "ciks": ["0000000123"],
            "adsh": acc,
            "file_date": "2024-01-03",
            "form": "10-Q",
        }
        with TemporaryDirectory() as td:
            for file, expected in [
                ("other.htm", "index-miss"),
                ("report.htm", "edgar"),
            ]:
                hit = {"_id": acc + ":" + file, "_source": meta}
                responses = [
                    json.dumps(doc).encode()
                    for doc in (filing, {"hits": {"hits": [hit]}})
                ]
                with patch.object(evidence.sec, "_download", side_effect=responses):
                    proof = evidence.Capture(Path(td) / file).check(
                        url, ["Segment revenue"]
                    )
                self.assertEqual(proof["check"], expected)

    def test_calculation_boundaries(self):
        self.assertEqual(
            lab.calculate("revision", [90, 110, 100, 120, 80, 120, 100, 120]), 10
        )
        self.assertEqual(lab.calculate("share", [10, 20, 30]), 100)
        self.assertEqual(lab.calculate("growth", [20, 15]), -25)
        for op, values in (
            ("share", [11, 10]),
            ("share", [0, 0]),
            ("growth", [0, 5]),
            ("revision", [2, 1, 3, 4]),
            ("sum", ["NaN"]),
            ("mean", []),
        ):
            with self.assertRaises(ValueError):
                lab.calculate(op, values)
