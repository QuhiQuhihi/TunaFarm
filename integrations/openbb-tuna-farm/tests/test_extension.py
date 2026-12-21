"""Run with the extension installed in its own virtual environment."""

import json
import os
import secrets
import socket
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]


class ExtensionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path(cls.enterClassContext(TemporaryDirectory()))
        cls.enterClassContext(
            patch.dict(
                os.environ,
                {
                    "HOME": str(folder),
                    "USERPROFILE": str(folder),
                    "OPENBB_CONFIG": "",
                    "OPENBB_ENV_FILE": "",
                    "TUNA_FARM_OPENBB_KEY": "",
                    "PYTHON_DOTENV_DISABLED": "1",
                    "PATH": str(Path(sys.executable).parent)
                    + os.pathsep
                    + os.environ["PATH"],
                },
            )
        )
        original = socket.socket.connect

        def loopback(sock, address):
            if address[0] != "127.0.0.1":
                raise AssertionError("Unexpected external network request")
            return original(sock, address)

        cls.enterClassContext(patch.object(socket.socket, "connect", loopback))
        sys.path.insert(0, str(ROOT / "src"))
        cls.addClassCleanup(sys.path.remove, str(ROOT / "src"))
        from openbb import obb

        from tuna_farm.openbb import Connector, make_server
        from tuna_farm.workspace import Desk, load

        cls.obb = obb
        obb.user.preferences.metadata = False
        output = folder / "reports"
        desk = Desk(output, output / "journal.sqlite")
        for stem in ("active", "passive"):
            desk.add(
                load((ROOT / "examples" / f"{stem}.json").read_text(encoding="utf-8"))
            )
        demo = Connector(desk, ROOT / "examples" / "trading-r1", demo=True)
        cls.key = secrets.token_hex(24)
        for label, connector, keys in (
            ("demo", demo, {}),
            ("private", Connector(desk), {"analyst": cls.key}),
        ):
            server = cls.enterClassContext(
                make_server(connector, 0, keys=keys, origin="http://127.0.0.1")
            )
            setattr(cls, label, server.server_port)
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            cls.addClassCleanup(thread.join)
            cls.addClassCleanup(server.shutdown)

    def test_native_tables_and_filters(self):
        self.assertTrue(self.obb.system.logging_suppress)
        self.assertFalse(self.obb.system.allow_on_command_output)
        for view in (
            "summary",
            "holdings",
            "sectors",
            "performance",
            "attribution",
            "etf",
            "rebalance",
            "market",
            "execution",
        ):
            with self.subTest(view=view):
                result = self.obb.tuna_farm.table("KR-P100", view=view, port=self.demo)
                self.assertTrue(result.results)
        self.assertEqual(
            self.obb.tuna_farm.journal("KR-A100", owner="unknown", port=self.demo).results,
            [],
        )

    def test_draft_context_and_key(self):
        from openbb_tuna_farm import draft

        with self.assertRaisesRegex(Exception, "401"):
            self.obb.tuna_farm.table("KR-A100", port=self.private)
        marker = "가상 분석 " + secrets.token_hex(12)
        with patch.dict(os.environ, {"TUNA_FARM_OPENBB_KEY": self.key}):
            with draft(
                fund_id="KR-A100",
                run_id="demo-active-v1",
                source_refs=["active-attribution-v1"],
                finding=marker,
                hypothesis="가설",
                counterargument="반론",
                next_check="추가 점검",
            ):
                receipt = self.obb.tuna_farm.submit(port=self.private)
                self.assertTrue(receipt.results["added"])
                self.assertFalse(
                    self.obb.tuna_farm.submit(port=self.private).results["added"]
                )
            with self.assertRaisesRegex(Exception, "draft"):
                self.obb.tuna_farm.submit(port=self.private)
            output = json.dumps(receipt.model_dump(), ensure_ascii=False, default=str)
            self.assertNotIn(marker, output)
            self.assertNotIn(self.key, output)
            notes = self.obb.tuna_farm.journal(
                "KR-A100", owner="analyst", port=self.private
            ).results
            self.assertEqual([n["finding"] for n in notes], [marker])

    def test_no_requests_from_web_or_logging_sessions(self):
        from openbb_tuna_farm.router import table

        with patch("openbb_tuna_farm.router.HTTPConnection") as connection:
            for mode, suppressed, callback in (
                ("api", True, False),
                ("python", False, False),
                ("python", True, True),
            ):
                settings = SimpleNamespace(
                    logging_sub_app=mode,
                    logging_suppress=suppressed,
                    allow_on_command_output=callback,
                )
                with self.assertRaises(ValueError):
                    table(
                        SimpleNamespace(system_settings=settings),
                        "KR-A100",
                        port=self.demo,
                    )
            connection.assert_not_called()

    def test_trading_r1(self):
        from openbb_tuna_farm import draft

        with draft(
            fund_id="KR-A100",
            run_id="demo-active-v1",
            session_id="desk-review",
            turn_id="t1",
            evidence_id="e1",
        ):
            self.assertTrue(self.obb.tuna_farm.submit(port=self.demo).results["added"])
        journal = self.obb.tuna_farm.journal(
            "KR-A100", run_id="demo-active-v1", owner="demo-manager", port=self.demo
        ).results
        self.assertEqual(journal[0]["origin"], "Trading-R1")


if __name__ == "__main__":
    unittest.main()
