"""Offline tests for the manager-only filing widget."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tuna_farm import filing_search as search


class FilingSearchTest(TestCase):
    def test_home_reads_only_validated_aggregate_counts(self):
        desk = SimpleNamespace(team_home=True, personal=False)
        series = dict(issuers=23, filings=130, text=100, joint=95, with_text=20, with_joint=18)
        progress = dict(phase="loading", updated="2026-12-26T22:04:49+00:00",
                        start="2022-01-03", end="2026-12-24", total=100, counts={"kr": series, "us": series},
                        errors={"confidential": "<script>private</script>"})
        with TemporaryDirectory() as root, patch.dict("os.environ", {"LOCALAPPDATA": root}):
            file = Path(root) / "Tuna Farm/Filings/market/progress.json"
            file.parent.mkdir(parents=True)
            self.assertIn("확인할 수 없습니다", search.render(desk, {}))
            file.write_text(json.dumps(progress))
            page = search.render(desk, {})
            for label in ("2026-12-27 07:04:49 KST", "100개사", "46개사", "수집 중", "Codex 개별 해설", "자동 발췌"):
                self.assertIn(label, page)
            self.assertNotIn("confidential", page)
            for field, value in (("updated", "<script>"), ("total", True), ("total", 45), ("counts", {})):
                file.write_text(json.dumps(dict(progress, **{field: value})))
                page = search.render(desk, {})
                self.assertNotIn("<script>", page)
                self.assertIn("확인할 수 없습니다", page)
            file.write_text(json.dumps(dict(progress, phase="<script>")))
            self.assertIn("상태 미확인", search.render(desk, {}))

    def test_document_and_panel_links_are_bound_to_the_selected_filing(self):
        dart = dict(regulator="DART", accession="20260515000100", symbol="012345")
        link = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + dart["accession"]
        self.assertIn("href=", search._link(link, dart, "공시 원문"))
        for invalid in (link + "1", link + "&rcpNo=2", link.replace(".kr/", ".kr.bad/"),
                        link + "&redirect=https://bad", "javascript:alert(0)"):
            self.assertNotIn("href=", search._link(invalid, dart, "공시 원문"))
        sec = dict(regulator="SEC", accession="0000123456-26-000123", issuer_id="0000123456",
                   symbol="XYZ", raw_kind="dartlab_panel", attribution="DartLab · CC BY 4.0")
        link = "https://www.sec.gov/Archives/edgar/data/123456/000012345626000123/0000123456-26-000123-index.html"
        self.assertIn("href=", search._link(link, sec, "공시 원문"))
        for invalid in (link.replace("/123456/", "/98765/"), link.replace("26000123/", "26000124/"),
                        link.replace("www.sec.gov", "www.sec.gov@bad.example"), link + "/../a.htm"):
            self.assertNotIn("href=", search._link(invalid, sec, "공시 원문"))
        panel = "https://huggingface.co/datasets/eddmpython/dartlab-data/blob/" + "a" * 40 + "/edgar/panel/XYZ.parquet"
        self.assertIn("추출본 버전", search._credit(dict(sec, mirror_url=panel)))
        for invalid in (panel.replace("XYZ", "ABC"), panel.replace("edgar", "dart"), panel + "?next=/other"):
            self.assertNotIn("href=", search._credit(dict(sec, mirror_url=invalid)))

    def test_script_argument_is_literal_and_does_not_inherit_private_environment(self):
        text = '--market="x" & file'
        opts = search._options({"filing_text": text, "filing_metric": "eps_basic"})
        with (patch.dict("os.environ", {"NOTION_TOKEN": "private", "SEC_USER_AGENT": "private",
                                       "DOCKER_HOST": "tcp://remote.example"}),
              patch.object(search.subprocess, "run", return_value=SimpleNamespace(stdout=b"{}")) as run):
            search._search(opts)
        argv = run.call_args.args[0]
        self.assertIn("--text=" + text, argv)
        self.assertIn("--unit=USD/shares", argv)
        self.assertIn("--scope=body", argv)
        self.assertNotIn("--point-in-time", argv)
        self.assertFalse(any(arg.startswith("--mode=") for arg in argv))
        self.assertFalse(run.call_args.kwargs.get("shell"))
        self.assertFalse({"DOCKER_HOST", "NOTION_TOKEN", "SEC_USER_AGENT"} & run.call_args.kwargs["env"].keys())

    def test_only_known_scopes_and_dated_research_queries_reach_cli(self):
        desk = SimpleNamespace(team_home=True, personal=False)
        params = dict(filing_symbol="012345", filing_mode="point_in_time")
        with patch.object(search.subprocess, "run", return_value=SimpleNamespace(stdout=b'{"matches":[]}')) as run:
            for change in ({}, {"filing_mode": "save"}, {"filing_through": "20261228"},
                           {"filing_through": "2026-12-28", "filing_scope": "all --raw"}):
                self.assertIn("조회 보류", search.render(desk, dict(params, **change)))
            run.assert_not_called()
            for scope in ("body", "accounting", "audit", "notes", "boilerplate"):
                html = search.render(desk, dict(params, filing_through="2026-12-28", filing_scope=scope))
                self.assertIn("2026-12-28 0시(KST) 전", html)
                self.assertIn("최초 공개 시각", html)
                argv = run.call_args.args[0]
                self.assertIn("--through=2026-12-28", argv)
                self.assertIn("--point-in-time", argv)
                self.assertIn("--scope=" + scope, argv)
                self.assertFalse(any(arg.startswith("--mode=") for arg in argv))

    def test_engine_decides_unavailable_dates_and_withholds_any_matches(self):
        desk = SimpleNamespace(team_home=True, personal=False)
        for day, message in (("2026-12-27", "저장 기록이 없습니다"), ("2099-01-01", "기준 시각 미도래")):
            result = dict(withheld=True, basis=message + " <script>", matches=[{"excerpt": "사후 자료"}])
            with patch.object(search, "_search", return_value=result) as query:
                html = search.render(desk, dict(filing_symbol="012345", filing_mode="point_in_time",
                                               filing_through=day))
            self.assertEqual(query.call_args.args[0]["through"], day)
            for wanted in ("조회 보류", "연구용 시점 조회", day + " 0시(KST) 전", message, "&lt;script&gt;"):
                self.assertIn(wanted, html)
            for forbidden in ("사후 자료", "찾지 못했습니다", "<script>"):
                self.assertNotIn(forbidden, html)

    def test_amendment_and_research_cutoff_do_not_leak_later_content(self):
        desk = SimpleNamespace(team_home=True, personal=False)
        fact = dict(issuer_id="00123456", issuer_name="공개 기업", symbol="012345", regulator="DART",
                    filed="2026-12-28", form="사업보고서", accession="20261228000123", amount=None)
        hit = dict(facts=[fact], amendment=True, previous="20260505000123", previous_filed="2026-05-05",
                   version_note="이전 문서 <script>",
                   insight={"summary": "사후 분석 문구", "method": "Codex"})
        params = dict(filing_symbol="012345", filing_through="2026-12-28")
        with patch.object(search, "_search", return_value={"matches": [hit]}):
            html = search.render(desk, params)
            for label in ("2026-12-28 제출분까지", "정정 공시", "직전 후보 2026-05-05", "20260505000123",
                          "이전 문서 &lt;script&gt;", "사후 분석 문구"):
                self.assertIn(label, html)
            self.assertNotIn("최초 제출본 대조", html)
            params.update(filing_mode="point_in_time")
            self.assertIn("조회 보류", search.render(desk, params))
            params.update(filing_through="2026-12-29")
            html = search.render(desk, params)
            self.assertIn("정정 공시", html)
            for withheld in ("20260505000123", "이전 문서", "사후 분석 문구", "Codex"):
                self.assertNotIn(withheld, html)
            hit.update(amendment=None)
            self.assertIn("정정 여부 미확인", search.render(desk, params))

    def test_original_and_immediately_preceding_amendment_have_distinct_receipts(self):
        fact = dict(form="사업보고서", filed="2026-12-28", accession="20261228000123")
        hit = dict(amendment=True, original="20260305000123", original_filed="2026-03-05",
                   previous="20260505000123", previous_filed="2026-05-05")
        html = search._version(hit, fact, False)
        self.assertIn("최초 제출본 대조 2026-03-05 · 접수번호 20260305000123", html)
        self.assertIn("직전 제출본 2026-05-05 · 접수번호 20260505000123", html)
        self.assertNotIn("후보", html)
        self.assertNotIn("접수번호", search._version(hit, fact, True))
        same = dict(hit, previous=hit["original"], previous_filed=hit["original_filed"])
        self.assertEqual(search._version(same, fact, False).count("20260305000123"), 1)
        for missing in (dict(original=None), dict(original_filed=None), dict(original_filed="2026-12-28"),
                        dict(original_filed="bad"), dict(original=fact["accession"])):
            html = search._version(dict(hit, **missing), fact, False)
            self.assertNotIn("최초 제출본 대조", html)
            self.assertIn("직전 후보 2026-05-05", html)

    def test_observation_time_is_kst_only_for_aware_pit_results_before_cutoff(self):
        fact = dict(issuer_id="00123456", issuer_name="공개 기업", symbol="012345", regulator="DART",
                    filed="2026-12-25", form="사업보고서", accession="20261225000123", amount=None)
        opts = search._options(dict(filing_symbol="012345", filing_mode="point_in_time",
                                    filing_through="2026-12-29"))
        for raw in ("2026-12-27T17:30:04+00:00", "2026-12-27T17:30:04Z", "2026-12-28T02:30:04+09:00"):
            hit = dict(facts=[dict(fact, observed_at=raw)])
            self.assertIn("자료판 보관 확인 2026-12-28 02:30:04 KST", search._result(hit, opts))
            self.assertNotIn("자료판 보관 확인", search._result(hit, dict(opts, mode="retrospective")))
        for raw in (None, "2026-12-28T02:30:04", "<script>"):
            html = search._result(dict(facts=[dict(fact, observed_at=raw)]), opts)
            self.assertNotIn("자료판 보관 확인", html)
            self.assertNotIn("<script>", html)
        hit = dict(facts=[dict(fact, observed_at="2026-12-28T14:59:59.999999+00:00")])
        self.assertIn("2026-12-28 23:59:59 KST", search._result(hit, opts))
        hit["facts"][0]["observed_at"] = "2026-12-28T15:00:00+00:00"
        with self.assertRaises(ValueError):
            search._result(hit, opts)

    def test_audit_comparison_is_distinct_and_links_only_the_previous_accession(self):
        desk = SimpleNamespace(team_home=True, personal=False)
        fact = dict(issuer_id="00123456", issuer_name="공개 기업", symbol="012345", regulator="DART",
                    filed="2026-12-28", form="사업보고서", accession="20261228000123", amount=None)
        url = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20251228000123"
        info = dict(kind="audit", scope="CFS", topic="한정 의견 <script>", change="변경",
                    previous="20251228000123", previous_filed="2025-12-28", previous_url=url,
                    previous_excerpt="전년도 의견 <script>")
        hit = dict(facts=[fact], amendment=False, accounting=info, excerpt="해당 연도 의견",
                   insight={"summary": "일반 공시 해설", "method": "Codex"})
        params = dict(filing_symbol="012345", filing_scope="audit", filing_through="2026-12-29")
        with patch.object(search, "_search", return_value={"matches": [hit]}):
            html = search.render(desk, params)
            for label in ("감사인 의견", "연결", "한정 의견 &lt;script&gt;", "변경", "전년도 의견",
                          "해당 연도 의견", f'href="{url}"', "정정 표시 없음"):
                self.assertIn(label, html)
            self.assertNotIn("<script>", html)
            self.assertNotIn("일반 공시 해설", html)
            past = search.render(desk, dict(params, filing_mode="point_in_time"))
            self.assertIn("해당 연도 의견", past)
            for withheld in ("변경", "전년도 의견", url, "20251228000123"):
                self.assertNotIn(withheld, past)
            self.assertIn("해당 연도 의견", search.render(desk, dict(params, filing_scope="accounting")))
            for invalid_scope in ("notes", "boilerplate"):
                self.assertIn("조회 보류", search.render(desk, dict(params, filing_scope=invalid_scope)))
            info.update(previous_url=url + "9")
            html = search.render(desk, params)
            self.assertNotIn("href=", html)
            self.assertIn("비교 보류", html)
            self.assertNotIn("전년도 의견", html)
            info.update(previous_filed="2026-12-28")
            html = search.render(desk, params)
            self.assertIn("비교 보류", html)
            self.assertNotIn("전년도 의견", html)

    def test_team_only_and_time_basis(self):
        with self.assertRaises(ValueError):
            search.render(SimpleNamespace(personal=True, team_home="private"), {})
        opts = search._options({"filing_symbol": "AAPL", "filing_metric": "assets", "filing_period": "instant"})
        row = dict(regulator="SEC", issuer_id="0000320193", issuer_name="Apple Inc.", symbol="AAPL",
                   metric="assets", amount="1000", unit="USD", form="10-Q", accession="0000320193-26-000001",
                   filed="2026-05-05", period_kind="instant", period_start="2026-03-31", period_end="2026-03-31")
        html = search._result({"facts": [row]}, opts)
        self.assertIn("애플", html)
        self.assertIn("1,000", html)
        for change in ({"current_period": False}, {"filed": "2026-01-01"}, {"unit": "KRW"}):
            with self.assertRaises(ValueError):
                search._result({"facts": [dict(row, **change)]}, opts)

    def test_related_share_class_requires_verified_query_alias(self):
        opts = search._options({"filing_symbol": "abc/b"})
        f = dict(issuer_id="0000123456", issuer_name="Issuer", symbol="ABC", regulator="SEC",
                 filed="2026-05-05", form="10-Q", accession="0000123456-26-000001", amount=None)
        with self.assertRaises(ValueError):
            search._result({"facts": [f]}, opts)
        html = search._result({"facts": [dict(f, matched_symbol="ABC/B")]}, opts)
        self.assertIn("조회 코드 ABC/B", html)
        self.assertIn("대표 코드 ABC", html)
        self.assertIn("CIK 0000123456", html)
        with self.assertRaises(ValueError):
            search._result({"facts": [dict(f, matched_symbol="ABC/A")]}, opts)
        with self.assertRaises(ValueError):
            search._result({"facts": [dict(f, matched_symbol="ABC/B")]}, dict(opts, metric="eps_basic"))
        domestic = dict(f, regulator="DART", symbol="012340", issuer_id="00012345", matched_symbol="012345")
        opts = search._options({"filing_symbol": "012345"})
        hit = dict(facts=[domestic], insight={"method": "Codex · 검토 대기", "summary": "공개 문단"})
        html = search._result(hit, opts)
        self.assertIn("Codex 개별 해설", html)
        self.assertIn("공시 제출인 고유번호 00012345", html)
        hit["insight"]["method"] = "TF-IDF"
        self.assertIn("자동 발췌", search._result(hit, opts))
        blocked = {"matches": [], "basis": "우선주별 주당이익은 보류합니다. <script>"}
        with patch.object(search, "_search", return_value=blocked):
            html = search.render(SimpleNamespace(team_home=True, personal=False),
                                 {"filing_symbol": "012345", "filing_metric": "eps_basic"})
        self.assertIn("조회 보류", html)
        self.assertIn("주식 종류", html)
        self.assertNotIn("<script>", html)
        self.assertNotIn("찾지 못했습니다", html)
