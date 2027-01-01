"""Never start a real CLI, login or paid provider turn in this suite."""

import json
import os
import subprocess
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tuna_farm import agent_accounts as accounts


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.run = self.enterContext(patch.object(accounts.subprocess, "run"))
        self.start = self.enterContext(patch.object(accounts.subprocess, "Popen"))

    def test_provider_allowlist_and_missing_executable(self):
        for function in (accounts.status, accounts.login, lambda p: accounts.ask(p, "질문")):
            with self.assertRaises(ValueError):
                function("other.exe")
        with patch.object(accounts.shutil, "which", return_value=None), patch.object(Path, "is_file", return_value=False):
            self.assertEqual(accounts.status("codex"), "missing")
            with self.assertRaises(ValueError):
                accounts.ask("codex", "질문")
            with self.assertRaises(ValueError):
                accounts.login("codex")
        self.run.assert_not_called()
        self.start.assert_not_called()

    @patch.dict(os.environ, {"APPDATA": "Roaming"})
    def test_explorer_launch_resolves_the_installed_codex_binary(self):
        with patch.object(accounts.shutil, "which", return_value=None), patch.object(Path, "is_file", return_value=True):
            binary = Path(accounts._exe("codex"))
        self.assertEqual(binary.name, "codex.exe")
        self.assertIn("codex-win32-x64", binary.parts)

    @patch.object(accounts, "_exe", return_value="test.exe")
    def test_native_status_without_identity(self, _exe):
        for provider in accounts.LABELS:
            for code, expected in ((0, "connected"), (1, "login"), (2, "error")):
                self.run.return_value = Mock(returncode=code, stdout=b'{"loggedIn":true,"email":"private"}')
                self.assertEqual(accounts.status(provider), expected)
        self.run.return_value = Mock(returncode=0, stdout=b'{"loggedIn":false}')
        self.assertEqual(accounts.status("claude"), "login")
        self.run.side_effect = subprocess.TimeoutExpired("secret", 10)
        self.assertEqual(accounts.status("agy"), "error")

    @patch.object(accounts, "_exe", return_value="test.exe")
    def test_sign_in_is_bounded_and_single_per_provider(self, _exe):
        with patch.object(accounts, "Thread") as thread:
            accounts.login("agy")
            accounts.login("agy")
            self.start.assert_called_once()
            cmd, = self.start.call_args.args
            self.assertEqual(cmd, ["test.exe", "login"])
            for stream in ("stdin", "stdout", "stderr"):
                self.assertEqual(self.start.call_args.kwargs[stream], subprocess.DEVNULL)
            thread.return_value.start.assert_called_once()
            child = self.start.return_value
            child.wait.side_effect = [subprocess.TimeoutExpired(cmd, 180), 0]
            thread.call_args.kwargs["target"](*thread.call_args.kwargs["args"])
            child.kill.assert_called_once()
            self.assertFalse(accounts._LOCKS["agy"].locked())

    @patch.object(accounts, "_exe", return_value=__file__)
    @patch.object(accounts, "_codex_native_flags", return_value=False)
    @patch.dict(os.environ, {"TUNA_FARM_OPENBB_KEYS": "hidden", "CODEX_THREAD_ID": "hidden",
                             "ANTHROPIC_API_KEY": "hidden", "USERPROFILE": "pilot"})
    def test_only_input_and_final_answers_are_exchanged(self, _flags, _exe):
        prompt = '분석 요청\n"테스트"'
        for provider, stdout, flag in [
            ("codex", " 응답\n", "--ignore-user-config"),
            ("claude", '{"is_error":false,"result":"응답","metadata":"secret"}', "--strict-mcp-config"),
            ("agy", '{"event":"init"}\n{"event":"result","result":{"status":"SUCCESS","response":"응답"}}\n',
             "--sandbox"),
        ]:
            self.run.return_value = Mock(returncode=0, stdout=stdout.encode())
            self.assertEqual(accounts.ask(provider, prompt), "응답")
            cmd, = self.run.call_args.args
            args = self.run.call_args.kwargs
            self.assertIn(flag, cmd)
            self.assertNotIn(prompt, " ".join(cmd))
            self.assertNotIn("hidden", args["env"].values())
            self.assertEqual(args["env"]["USERPROFILE"], "pilot")
            self.assertLessEqual(args["timeout"], 95)
            self.assertFalse(Path(args["cwd"]).exists())
            if provider == "agy":
                self.assertEqual(len(args["input"].splitlines()), 1)
                self.assertEqual(json.loads(args["input"]), {"event": "user", "message": {"content": prompt}})
            else:
                self.assertEqual(args["input"].decode(), prompt)

    @patch.object(accounts, "_exe", return_value=__file__)
    @patch.object(accounts, "_codex_native_flags", return_value=False)
    def test_explicit_codex_settings_are_cli_only_and_preserve_sandbox(self, _flags, _exe):
        self.run.return_value = Mock(returncode=0, stdout=b"answer")
        for level in ("low", "medium", "high", "xhigh", "max"):
            for fast in (False, True):
                settings = accounts.AgentSettings("codex", "gpt-6.3-astra", level, fast)
                accounts.ask("codex", "prompt", settings=settings)
                cmd, = self.run.call_args.args
                self.assertEqual(cmd[-1], "-")
                self.assertEqual(cmd[cmd.index("--model") + 1], "gpt-6.3-astra")
                self.assertIn(f'model_reasoning_effort="{level}"', cmd)
                self.assertIn('service_tier="fast"' if fast else 'service_tier="default"', cmd)
                self.assertIn("--ignore-user-config", cmd)
                self.assertIn("memories.use_memories=false", cmd)
                self.assertIn('web_search="disabled"', cmd)
                self.assertIn("read-only", cmd)
                self.assertEqual(self.run.call_args.kwargs["input"], b"prompt")
        self.assertNotIn("--model", accounts._ASK["codex"])

    @patch.object(accounts, "_exe", return_value=__file__)
    def test_codex_detects_native_options_once_without_resending_prompts(self, _exe):
        accounts._codex_native_flags.cache_clear()
        self.addCleanup(accounts._codex_native_flags.cache_clear)
        self.run.side_effect = [
            Mock(returncode=0, stdout=b"--effort <LEVEL> --service-tier --web-search --no-read-memories"),
            Mock(returncode=0, stdout=b"ok"), Mock(returncode=0, stdout=b"ok"), Mock(returncode=1, stdout=b""),
        ]
        for level, fast in (("high", True), ("low", False)):
            settings = accounts.AgentSettings("codex", "gpt-6.3-astra", level, fast)
            accounts.ask("codex", "prompt", settings=settings)
            cmd, = self.run.call_args.args
            self.assertEqual(cmd[cmd.index("--service-tier") + 1], "fast" if fast else "default")
            self.assertEqual(cmd[cmd.index("--effort") + 1], level)
            self.assertEqual(cmd[cmd.index("--web-search") + 1], "disabled")
            self.assertIn("--no-read-memories", cmd)
            self.assertIn("read-only", cmd)
            self.assertEqual(cmd[-1], "-")
            self.assertNotIn("service_tier=", " ".join(cmd))
        with self.assertRaises(ValueError):
            accounts.ask("codex", "prompt")
        self.assertEqual(self.run.call_count, 4)
        self.assertEqual(self.run.call_args_list[0].args[0][1:], ["exec", "--help"])
        self.assertEqual(self.run.call_args_list[0].kwargs["input"], b"")

    @patch.object(accounts, "_exe", return_value="test.exe")
    def test_claude_fast_and_effort_preserve_restrictions_between_requests(self, _exe):
        self.run.return_value = Mock(returncode=0, stdout=b'{"result":"ok"}')
        for model, fast in (("claude-opus-5-5", True), ("claude-sonnet-5-5", False)):
            for level in ("low", "medium", "high", "xhigh", "max"):
                settings = accounts.AgentSettings("claude", model, level, fast)
                accounts.ask("claude", "prompt", settings=settings)
                cmd, = self.run.call_args.args
                self.assertEqual(cmd[cmd.index("--model") + 1], model)
                self.assertEqual(cmd[cmd.index("--effort") + 1], level)
                self.assertEqual(json.loads(cmd[cmd.index("--settings") + 1]),
                                 {"disableAllHooks": True, "autoMemoryEnabled": False, "fastMode": fast})
                self.assertEqual(cmd[cmd.index("--tools") + 1], "")
                self.assertIn("--no-session-persistence", cmd)
        self.assertNotIn("fastMode", " ".join(accounts._ASK["claude"]))

    @patch.object(accounts, "_exe", return_value="test.exe")
    def test_agy_selects_the_exact_model_variant_and_retains_json_input(self, _exe):
        output = b'{"event":"result","result":{"status":"SUCCESS","response":"ok"}}'
        self.run.return_value = Mock(returncode=0, stdout=output)
        for model in ("gemini-4-neon", "gemini-4-carbon", "gemini-helium", "gemini-4-hydrogen",
                      "claude-opus-5-5", "claude-sonnet-5-5"):
            for level in ("default", "low", "medium", "high", "xhigh"):
                if level == "xhigh" and model in ("gemini-4-carbon", "claude-opus-5-5", "claude-sonnet-5-5"):
                    with self.assertRaises(ValueError):
                        accounts.AgentSettings("agy", model, level)
                    continue
                accounts.ask("agy", "prompt", settings=accounts.AgentSettings("agy", model, level))
                cmd, = self.run.call_args.args
                self.assertEqual(cmd[-2:], ["--model", model + "-" + ("medium" if level == "default" else level)])
                self.assertNotIn("--effort", cmd)
                self.assertIn("--sandbox", cmd)
                self.assertEqual(json.loads(self.run.call_args.kwargs["input"])["message"]["content"], "prompt")
        self.assertNotIn("--model", accounts._ASK["agy"])

    @patch.object(accounts, "_exe", return_value="test.exe")
    def test_wrong_service_settings_never_launch(self, _exe):
        with self.assertRaises(ValueError):
            accounts.ask("agy", "prompt", settings=accounts.AgentSettings("claude"))
        self.run.assert_not_called()

    @patch.object(accounts, "_exe", return_value=__file__)
    @patch.object(accounts, "_codex_native_flags", return_value=False)
    def test_errors_are_opaque_and_never_fall_back_to_another_account(self, _flags, _exe):
        for name, code, body in [
            ("codex", 1, b"secret"),
            ("claude", 0, b'{"is_error":true,"result":"secret"}'),
            ("agy", 0, b'{"event":"result","result":{"status":"ERROR","response":"secret"}}'),
            ("agy", 0, b"secret"),
        ]:
            self.run.reset_mock()
            self.run.return_value = Mock(returncode=code, stdout=body)
            with self.assertRaises(ValueError) as error:
                accounts.ask(name, "secret")
            self.assertNotIn("secret", str(error.exception))
            self.run.assert_called_once()
        self.run.side_effect = subprocess.TimeoutExpired("secret", 90)
        with self.assertRaisesRegex(ValueError, "초과"):
            accounts.ask("codex", "secret")
