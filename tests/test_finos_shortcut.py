"""Legacy readers can only check or open a running Research instance."""

import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest.mock import patch

from tuna_farm import research_desk
from tuna_farm.__main__ import main

_ORIGIN = "http://localhost:3000"
_SHORTCUTS = (
    ("funds", "funds", "runs/ace-ai/funds", 7794),
    ("rebalance", "evidence", "runs/ace-ai/rebalance", 7796),
    ("history", "market", "runs/history", 7793),
)


class FinosShortcutTests(unittest.TestCase):
    def setUp(self):
        self.output = self.enterContext(redirect_stdout(StringIO()))
        self.error = self.enterContext(redirect_stderr(StringIO()))
        self.enterContext(patch.object(research_desk, "ResearchDesk", side_effect=AssertionError))
        self.enterContext(patch.object(research_desk, "_pilot_key", side_effect=AssertionError))
        self.dashboard = self.enterContext(patch.object(research_desk, "_dashboard", return_value=_ORIGIN + "/app"))
        self.browser = self.enterContext(patch("webbrowser.open", return_value=True))
        self.connection = self.enterContext(patch.object(research_desk, "HTTPConnection"))
        response = self.connection.return_value.getresponse.return_value
        response.status = 204
        response.getheader.side_effect = {"Access-Control-Allow-Origin": _ORIGIN,
                                          "Access-Control-Allow-Methods": "GET, OPTIONS"}.get

    def test_shortcuts_use_one_unauthenticated_probe_and_open_the_right_tab(self):
        for key, tab, source, _ in _SHORTCUTS:
            with self.subTest(key=key):
                self.connection.reset_mock()
                self.assertEqual(main([key, "finos", "--local", "--open"]), 0)
                self.connection.assert_called_once_with("127.0.0.1", 7798, timeout=2)
                self.connection.return_value.request.assert_called_once_with(
                    "OPTIONS", "/finos/desk/decision", headers={"Origin": _ORIGIN})
                self.dashboard.assert_called_with(research_desk.HOME, _ORIGIN, tab)
                self.browser.assert_called_with(_ORIGIN + "/app")
                self.browser.reset_mock()
                self.assertEqual(main([key, "finos", "--local", "--port", "7798", "--out", source]), 0)
                self.browser.assert_not_called()
        self.assertIn("연결 확인", self.output.getvalue())

    def test_unavailable_backend_gives_a_start_command_without_starting_a_writer(self):
        self.connection.side_effect = ConnectionRefusedError
        for key, tab, _, _ in _SHORTCUTS:
            self.assertEqual(main([key, "finos", "--local", "--open"]), 1)
            self.assertIn(f"research --local --open --tab {tab}", self.error.getvalue())
        self.dashboard.assert_not_called()
        self.browser.assert_not_called()

    def test_old_ports_and_other_sources_are_never_ignored(self):
        for key, _, _, old_port in _SHORTCUTS:
            for options in (["--out", "runs/rebalance"], ["--port", str(old_port)]):
                with self.subTest(key=key, options=options):
                    self.error.seek(0)
                    self.error.truncate()
                    self.assertEqual(main([key, "finos", "--local", "--open", *options]), 1)
                    self.assertIn("--" + key, self.error.getvalue())
                    self.assertIn("7798", self.error.getvalue())
        self.connection.assert_not_called()
        self.browser.assert_not_called()

    def test_private_mode_and_untrusted_origins_never_open_the_public_pilot(self):
        for key, _, _, _ in _SHORTCUTS:
            self.assertEqual(main([key, "finos", "--open", "--out", "private"]), 1)
            self.assertIn("비공개 자료", self.error.getvalue())
        for address in ("https://example.org", "http://name@localhost:3000", _ORIGIN + "/app"):
            self.assertEqual(main(["funds", "finos", "--local", "--open", "--origin", address]), 1)
        self.connection.assert_not_called()
        self.browser.assert_not_called()
