"""Synthetic questions only. Neither a CLI nor a personal journal is needed."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from agent_fixture import DASHBOARD, displayed

from tuna_farm import agent_guardrails as guardrails
from tuna_farm import research_agent as agent
from tuna_farm import research_compare


def comparison():
    return [{"상품명": name, "기준일": "2026-12-22", "갱신 실패": False, "상위 3개 합계(%)": total,
             "1위": "예시기업", "1위 비중(%)": 30, "항목 수": 3, "출처": "PRIVATE", "메모": "PRIVATE"}
            for name, total in (("예시 TOP3", 72.2), ("예시 나", 64.1))]


class AgentGuardrailTests(unittest.TestCase):
    def setUp(self):
        self.ask = self.enterContext(patch.object(agent.accounts, "ask", return_value="예시 TOP3의 쏠림을 확인하세요."))
        self.status = self.enterContext(patch.object(agent.accounts, "status", return_value="connected"))
        self.rows = comparison()
        self.desk = SimpleNamespace(sources=SimpleNamespace(scope="public"), _comparison=Mock(return_value=self.rows))

    def query(self, question="상위 세 항목의 비중 차이는?", **overrides):
        params = {"fund_id": "469150", "peer_id": "auto", **overrides}
        self.desk.displayed = displayed(params)
        widget = {"widget_id": "tuna_farm_desk_overview", "uuid": "comparison", "metadata": {"lastUpdated": 1600},
                  "params": [{"name": k, "current_value": v} for k, v in params.items()]}
        state = {"current_dashboard_uuid": DASHBOARD,
                 "current_dashboard_info": {"groups": [{"name": "ETF", "widget_uuids": ["comparison"]}]}}
        return agent.answer(self.desk, "codex", {"messages": [{"role": "human", "content": question}],
                           "widgets": {"primary": [widget]}, "workspace_state": state})

    def test_display_and_agent_withhold_the_same_comparisons(self):
        for change in [{"기준일": "2026-12-23"}, {"상위 3개 합계(%)": None, "항목 수": 2}, {"갱신 실패": True},
                       {"기준일": ""}, {"상위 3개 합계(%)": None}, {"상위 3개 합계(%)": float("nan")}]:
            self.rows[1] = {**comparison()[1], **change}
            reply = self.query()
            self.assertIn(research_compare.comparison_warning(self.rows), reply)
            self.assertIn("보류", reply)
            self.assertIn("예시 TOP3", reply)
            self.assertIn("2026-12-22", reply)
            self.assertNotIn("%p", reply)
            self.assertNotIn("nan", reply)
            self.assertNotIn("PRIVATE", reply)
        self.ask.assert_not_called()
        self.status.assert_not_called()

    def test_widget_withholds_invalid_total_and_keeps_the_disclosures(self):
        for row in self.rows:
            row.update({"종목코드": "000000", "운용 방식": "패시브", "비교지수": "예시 지수", "공시 합계(%)": 100})
            for i in range(1, 4):
                row.update({f"{i}위": "예시기업", f"{i}위 코드": "EX", f"{i}위 비중(%)": 10})
        self.rows[1]["상위 3개 합계(%)"] = float("nan")
        html = research_compare.render(self.rows, "light")
        self.assertIn(research_compare.comparison_warning(self.rows), html)
        self.assertIn("합계 미확인", html)
        self.assertIn("72.20%", html)
        self.assertNotIn("nan%", html)
        self.assertNotIn("%p", html)

    def test_comparison_keeps_names_and_calculates_the_difference_locally(self):
        reply = self.query()
        self.assertIn("쏠림", reply)
        self.assertIn("72.20%", reply)
        self.assertIn("8.10%p", reply)
        self.assertNotIn("PRIVATE", self.ask.call_args.args[1] + reply)
        self.rows.pop()
        self.assertIn("쏠림", self.query())
        self.assertEqual(self.ask.call_count, 2)

    def test_limits_match_prompts_and_public_names_are_allowed(self):
        for topic, length in {"market": 650, "issuers": 650, "comparison": 500, "index": 140,
                              "paper": 150, "postlaunch": 130}.items():
            self.assertIn(f"{length}자", guardrails.instructions(topic))
            if topic in ("market", "issuers", "comparison"):
                line = "가" * length
                self.assertEqual(guardrails.narrative(topic, line, []), line)
                self.assertNotIn(line, guardrails.narrative(topic, line + "나", []))
                name = "예시 S&P500"
                self.assertIn(name, guardrails.narrative(topic, name + "의 집중도를 확인하세요.", [name]))
                self.assertNotIn("55%", guardrails.narrative(topic, name + "의 비중은 55%입니다.", [name]))

    def test_draft_must_have_only_expected_fields(self):
        for text in ('{"demand":"가","next":"가","portfolio":"가","portfolio":"나"}',
                     '{"portfolio":"가","demand":"나","next":"다","status":"ok"}',
                     '{"portfolio":"가","demand":"나","next":null}'):
            with self.assertRaises(ValueError):
                guardrails.draft("paper", text)
        self.assertFalse(guardrails.question_warning("20일 수익률 상위 6개에 비중 상한 20%를 적용해 줘", "index"))
        self.assertFalse(guardrails.question_warning("공개 ETF 수익률이 3%면 어떻게 해석해?", "market"))
        self.assertIn("확인", guardrails.narrative("market", "출시 가능성을 확인합니다.", []))

    def test_untrusted_free_text_cannot_replace_local_calculations(self):
        for draft in ("차이는 91%p입니다.", "승 인 완료", "매수를 권합니다.", "<b>공시</b>",
                      "자세한 내용은 https://example.invalid", "가" * 501):
            self.ask.return_value = draft
            reply = self.query()
            self.assertNotIn(draft, reply)
            self.assertIn("8.10%p", reply)
        self.ask.return_value = "가" * 500
        self.assertIn("가" * 500, self.query())

    def test_obvious_private_records_and_index_results_stay_local(self):
        for question in ("API_KEY=EXAMPLE123", "판단 d-0123456789abcdef1234 검토", "비밀번호: 예시",
                         '참조 {"source_refs":["INTERNAL"]}', "idea-0123456789abcdef의 초안을 보여 줘"):
            result = self.query(question)
            self.assertNotIn(question, result)
            self.assertIn("공개", result)
        result = self.query("검증 구간 수익률이 +12.3%였어", peer_id="index", index_pick="M6",
                            index_weight="E", index_every="20")
        self.assertIn("수익률", result)
        self.ask.assert_not_called()
        self.status.assert_not_called()

    def test_disallowed_launch_claims_do_not_survive_in_a_draft(self):
        data = {"name": "예시", "style": "패시브", "review": {"status": "hold"},
                "methods": {"question": "다음 검증"}, "thesis": {"thesis": "출시 취지"},
                "rule": "M6R5", "id": "paper-test", "ref": "postlaunch-test"}
        cases = [(agent.incubation_review, agent._paper_reply, ("portfolio", "demand", "next"), 150),
                 (agent.postlaunch, agent._postlaunch_reply, ("challenge", "improve", "test", "demand"), 130)]
        for module, render, fields, limit in cases:
            with patch.object(module, "summary", return_value=["로컬 검증 유지"]):
                for field in fields:
                    obj = dict.fromkeys(fields, "산업 요인을 구분합니다.")
                    obj[field] = "가" * limit
                    self.assertIn(obj[field], render("codex", data, json.dumps(obj)))
                    for line in ("출시 승인이 완료됐습니다.", "출시 확정", "출시를 권고합니다.",
                                 "수익률은 5퍼센트입니다.", "발행 규모는 １２억원입니다.", "검토를 통과했습니다.",
                                 "가" * (limit + 1), "매도하세요.", "Approved for launch", "승\u200b인"):
                        obj[field] = line
                        reply = render("codex", data, json.dumps(obj))
                        self.assertNotIn(line, reply)
                        self.assertNotIn("산업 요인", reply)
                        self.assertIn("로컬 검증 유지", reply)
                        self.assertIn(data["id"] if limit == 150 else data["ref"], reply)
                        if limit == 150:
                            self.assertIn("시점 보류", reply)

    def test_index_fields_are_checked_before_looking_up_a_trial(self):
        obj = {"rule": "M6R5", "thesis": "가설", "counter": "반론", "reject": "기각 조건"}
        for field in ("thesis", "counter", "reject"):
            for line in ("가" * 141, "최종 승인", "수익률은 8%입니다.", "이 종목을 매수하세요."):
                self.assertIn("보류", agent._index_reply("codex", {}, json.dumps({**obj, field: line})))
        trial = {"status": "failed", "reason": "유동성 확인 필요"}
        data = {"manifest": {"name": "예시", "style": "액티브"}, "rule": "M6R5",
                "train": {"dates": ["2026-12-22", "2026-12-23"], "trials": {"M6R5": trial}}}
        with patch.object(agent.index_research, "ref", return_value="example"):
            reply = agent._index_reply("codex", data, json.dumps({**obj, "thesis": "가" * 140}))
            self.assertIn("가" * 140, reply)
            self.assertIn("유동성 확인 필요", reply)
