"""Native FINOS agent relay, public projection boundary and account selection without model calls."""
import json
import secrets
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest.mock import Mock, patch

from agent_fixture import DASHBOARD, displayed

from tuna_farm import research_agent as agent


def request_for(fund="469150", peer="auto", tier="secondary"):
    widget = {"widget_id": "tuna_farm_desk_overview", "uuid": "instance", "data": "PRIVATE",
              "params": [{"name": "fund_id", "current_value": fund, "default_value": "PRIVATE"},
                         {"name": "peer_id", "current_value": peer}]}
    return {"widgets": {tier: [widget], "extra": [{"widget_id": "tuna_farm_desk_history", "notes": "PRIVATE"}]},
            "messages": [{"role": "human", "content": "PRIVATE"}, {"role": "ai", "content": "PRIVATE"},
                         {"role": "human", "content": "종목별 차이"}],
            "workspace_state": {"current_dashboard_uuid": DASHBOARD, "data": "PRIVATE"},
            "tools": [{"id": "PRIVATE"}], "context": []}


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.desk = SimpleNamespace(sources=SimpleNamespace(scope="public"), _comparison=Mock(return_value=[
            {"상품명": "ACE AI반도체TOP3+", "기준일": "2026-12-23", "갱신 실패": False,
             "상위 3개 합계(%)": 74.21, "출처": "PRIVATE"},
            {"상품명": "ACE 글로벌반도체TOP4 Plus", "기준일": "2026-12-23", "갱신 실패": False,
             "상위 3개 합계(%)": 62.49, "출처": "PRIVATE"}]))
        self.ask = self.enterContext(patch.object(agent.accounts, "ask", return_value="연구 가설\n검증"))
        self.status = self.enterContext(patch.object(agent.accounts, "status", return_value="connected"))
        self.login = self.enterContext(patch.object(agent.accounts, "login"))
        self.desk.displayed = displayed({"fund_id": "469150", "peer_id": "auto"})

    def test_only_public_projection_and_current_question_are_forwarded(self):
        self.desk.displayed = displayed({"fund_id": "483320", "peer_id": "483330"})
        for provider, tier in (("codex", "secondary"), ("claude", "primary"), ("agy", "secondary")):
            body = request_for("483320", "483330", tier)
            result = agent.answer(self.desk, provider, body)
            self.desk._comparison.assert_called_with({"fund_id": "483320", "peer_id": "483330"})
            self.assertIn("연구 가설", result)
            self.assertIn("2026-12-23", result)
            name, prompt = self.ask.call_args.args
            self.assertEqual(name, provider)
            self.assertNotIn("PRIVATE", prompt + result)
            self.assertIn("종목별 차이", prompt)
            self.assertIn("11.72%p", prompt)

    def test_agent_controls_are_local_and_isolated_by_service(self):
        catalog = agent.agents()
        options = {"codex_model": "gpt-6.3-astra", "codex_fast": True, "codex_effort": "high",
                   "claude_model": "claude-opus-5-5", "claude_effort": "max", "claude_fast": True,
                   "agy_model": "gemini-4-neon", "agy_effort": "xhigh", "unused": "PRIVATE"}
        for provider, summary in (("codex", "GPT-6.3 Astra · 추론 강도 높음 · Fast 켜짐"),
                                  ("claude", "Claude Opus 5.5 · 추론 강도 최대 · Fast 켜짐"),
                                  ("agy", "Gemini Neon · 추론 강도 매우 높음")):
            controls = catalog["tuna_" + provider]["features"]
            self.assertEqual({k for k in options if k in controls}, {k for k in options if k.startswith(provider)})
            self.assertNotIn("agy_fast", controls)
            if provider != "agy":
                self.assertFalse(controls[provider + "_fast"]["default"])
            self.assertIn(options[provider + "_model"], [opt["value"] for opt in controls[provider + "_model"]["options"]])
            body = dict(request_for(), workspace_options=options)
            check = dict(body, messages=[{"role": "human", "content": "모델 설정"}])
            self.ask.reset_mock()
            self.assertIn(summary, agent.answer(self.desk, provider, check))
            self.ask.assert_not_called()
            agent.answer(self.desk, provider, body)
            settings = self.ask.call_args.kwargs["settings"]
            self.assertEqual(settings.provider, provider)
            self.assertEqual(settings.summary(), summary)
            self.assertNotIn("PRIVATE", str(self.ask.call_args))
            agent.answer(self.desk, provider, request_for())
            self.assertEqual(self.ask.call_args.kwargs["settings"], agent.accounts.AgentSettings(provider))

    def test_incompatible_settings_stop_before_login_or_model_use(self):
        for provider, options in [
            ("codex", ["PRIVATE"]), ("codex", {"codex_model": "PRIVATE"}),
            ("codex", {"codex_fast": "false"}), ("codex", {"codex_effort": "PRIVATE"}),
            ("claude", {"claude_fast": True, "claude_model": "claude-sonnet-5-5"}),
            ("claude", {"claude_model": "gpt-6.3-astra"}), ("agy", {"agy_fast": True}),
            ("agy", {"agy_model": "gemini-4-carbon", "agy_effort": "xhigh"}),
            ("agy", {"agy_model": "gemini-4-neon", "agy_effort": "max"}),
            ("agy", {"agy_effort": "low"}), ("agy", {"agy_model": ["PRIVATE"]}),
        ]:
            reply = agent.answer(self.desk, provider, dict(request_for(), workspace_options=options))
            self.assertRegex(reply, "설정|Fast|추론 강도")
            self.assertNotIn("PRIVATE", reply)
        self.ask.assert_not_called()
        self.status.assert_not_called()

    def test_fail_closed_without_an_unambiguous_fresh_public_comparison(self):
        bad = request_for()
        bad["widgets"]["secondary"][0]["params"][0]["executed_value"] = "446770"
        duplicate = request_for()
        duplicate["widgets"]["secondary"] *= 2
        for data in (request_for("", "auto"), request_for(tier="extra"), bad, duplicate,
                     {**request_for(), "documents": [{"content_b64": "PRIVATE"}]},
                     {**request_for(), "context": ["PRIVATE"]}):
            self.assertNotIn("PRIVATE", agent.answer(self.desk, "codex", data))
        self.desk._comparison.assert_not_called()
        self.desk._comparison.return_value[1]["갱신 실패"] = True
        self.assertIn("보류", agent.answer(self.desk, "codex", request_for()))
        self.desk.sources.scope = "private"
        with self.assertRaises(ValueError):
            agent.answer(self.desk, "codex", request_for())
        with self.assertRaises(ValueError):
            agent.make_agent_server(self.desk, secrets.token_hex(24), 0)
        self.ask.assert_not_called()

    def test_standalone_answer_needs_a_confirmed_comparison_but_local_commands_do_not(self):
        del self.desk.displayed
        for question, label in (("모델 설정", "설정"), ("계정 상태", "연결됨"), ("계정 연결", "연결됨")):
            body = {"messages": [{"role": "human", "content": question}]}
            self.assertIn(label, agent.answer(self.desk, "codex", body))
        self.status.reset_mock()
        self.assertIn("전략 연구", agent.answer(self.desk, "codex", request_for()))
        for guard in (None, agent.DisplayedComparison(DASHBOARD), agent.DisplayedComparison("broken")):
            self.desk.displayed = guard
            self.assertIn("전략 연구", agent.answer(self.desk, "codex", request_for()))
        self.desk._comparison.assert_not_called()
        self.ask.assert_not_called()
        self.status.assert_not_called()

    def test_registration_must_be_valid_at_render_and_question_time(self):
        self.desk.idea_path = Path(self.enterContext(TemporaryDirectory())) / "ideas.sqlite"
        bookmark = self.desk.idea_path.parent / "finos-app.id"
        params = {"fund_id": "469150", "peer_id": "auto"}
        body = request_for()
        with patch.object(agent, "make_agent_server"), patch.object(agent, "Thread"), agent.serve(self.desk, "test"):
            for stamp, content in enumerate((None, b"", b"bad-id", b"\xff", b"00000000-0000-0000-0000-000000000000")):
                if content is not None:
                    bookmark.write_bytes(content)
                self.desk.displayed.record(params, stamp, stamp)
                self.assertIn("전략 연구", agent.answer(self.desk, "codex", body))
            bookmark.write_text(DASHBOARD + "\n", encoding="ascii")
            self.assertIn("전략 연구", agent.answer(self.desk, "codex", body))
            self.desk._comparison.assert_not_called()
            self.ask.assert_not_called()
            self.desk.displayed.record(params, 100, 110)
            self.assertIn("연구 가설", agent.answer(self.desk, "codex", body))
            self.desk._comparison.assert_called_once_with(params)
            self.ask.assert_called_once()
            self.ask.reset_mock()
            other = "1919734f-4880-4feb-b8ad-17bfb453a85c"
            bookmark.write_text(other, encoding="ascii")
            for dashboard in (DASHBOARD, other):
                body["workspace_state"]["current_dashboard_uuid"] = dashboard
                self.assertIn("전략 연구", agent.answer(self.desk, "codex", body))
            self.desk.displayed.record(params, 200, 210)
            bookmark.unlink()
            self.assertIn("전략 연구", agent.answer(self.desk, "codex", body))
            self.ask.assert_not_called()
        self.assertIsNone(self.desk.displayed)

    def test_conflicting_widgets_or_unconfirmed_selections_are_rejected(self):
        conflicting = request_for(tier="primary")
        conflicting["widgets"]["secondary"] = request_for("483320")["widgets"]["secondary"]
        same_params = request_for(tier="primary")
        same_params["widgets"]["secondary"] = request_for()["widgets"]["secondary"]
        same_params["widgets"]["secondary"][0]["uuid"] = "other-instance"
        for body in (conflicting, same_params, dict(request_for(), workspace_state={}),
                     request_for("483320"), request_for(peer="483320")):
            self.assertIn("전략 연구", agent.answer(self.desk, "codex", body))
        self.desk._comparison.assert_not_called()
        self.ask.assert_not_called()
        same_params["widgets"]["secondary"][0]["uuid"] = "instance"
        self.assertIn("연구 가설", agent.answer(self.desk, "codex", same_params))
        self.ask.assert_called_once()

    def test_connection_is_explicit_and_never_routes_to_another_account(self):
        self.status.side_effect = lambda name: "connected" if name == "codex" else "login"
        query = {"messages": [{"role": "human", "content": "계정 상태"}]}
        status = agent.answer(self.desk, "agy", query)
        for phrase in ("Codex · 연결됨", "Claude · 로그인 필요", "agy · 로그인 필요"):
            self.assertIn(phrase, status)
        self.assertIn("로그인 필요", agent.answer(self.desk, "claude", request_for()))
        self.login.assert_not_called()
        query["messages"][0]["content"] = "계정 연결"
        self.assertIn("연결됨", agent.answer(self.desk, "codex", query))
        self.login.assert_not_called()
        self.assertIn("로그인 절차", agent.answer(self.desk, "agy", query))
        self.login.assert_called_once_with("agy")
        self.ask.assert_not_called()

    def test_authenticated_discovery_and_event_stream(self):
        key = secrets.token_hex(24)
        with agent.make_agent_server(self.desk, key, 0) as server:
            thread = Thread(target=server.serve_forever, args=(.01,), daemon=True)
            thread.start()

            def query(path, payload=None, token=key, expected=200):
                with closing(HTTPConnection(*server.server_address, timeout=5)) as conn:
                    conn.request("POST" if payload else "GET", path, json.dumps(payload) if payload else None,
                                 {"X-API-KEY": token, "Content-Type": "application/json"})
                    r = conn.getresponse()
                    self.assertEqual(r.status, expected)
                    self.assertEqual(r.getheader("Cache-Control"), "no-store")
                    return r.getheader("Content-Type"), r.read().decode()
            try:
                query("/agents.json", token="manager", expected=401)
                query("/v1/codex/query", request_for(), token="", expected=401)
                query("/v1/other/query", request_for(), expected=404)
                query("/v1/codex/query", {"messages": "wrong"}, expected=400)
                descriptor = json.loads(query("/agents.json")[1])
                self.assertEqual({a["name"] for a in descriptor.values()}, {"Codex", "Claude", "agy"})
                for spec in descriptor.values():
                    self.assertTrue(spec["features"]["widget-dashboard-select"])
                    mime, event = query(spec["endpoints"]["query"], request_for())
                    self.assertIn("text/event-stream", mime)
                    self.assertTrue(event.startswith("event: copilotMessageChunk\ndata: "))
                    self.assertTrue(event.endswith("\n\n"))
                    self.assertIn("연구 가설", json.loads(event.split("data: ", 1)[1])["delta"])
                self.ask.side_effect = ValueError("PRIVATE")
                self.assertNotIn("PRIVATE", query("/v1/codex/query", request_for())[1])
            finally:
                server.shutdown()
                thread.join()
