"""Explorer uses the public snapshot with a local, session-bound workspace."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tuna_farm import explorer


class ExplorerTests(TestCase):
    def test_unregistered_local_desk_opens_without_a_public_snapshot(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        with (patch.object(explorer, "OUTPUT", folder / "index.html"),
              patch.object(explorer.research_desk, "PILOT_HOME", folder / "pilot"),
              patch.object(explorer.workflow_workspace, "default_home", return_value=folder / "team"),
              patch("sys.argv", ["explorer", "--open"]), patch.object(explorer, "build") as build,
              patch.object(explorer, "open_page") as launch, patch.object(explorer, "_owner", return_value="writer"),
              patch.object(explorer.explorer_server, "make_server") as make, patch("builtins.print")):
            explorer.main()
            build.assert_not_called()
            launch.assert_called_once()
            html, factory = make.call_args.args
            self.assertIn('"funds":[]', html)
            catalog = factory().handle({"op": "catalog"})
            self.assertEqual(catalog["owner"], "writer")
            self.assertEqual(catalog["funds"], [])
            self.assertIn("inbox", [tab["id"] for tab in catalog["tabs"]])

    def test_open_existing_page_skips_refresh_and_handles_browser_failure(self):
        page = Path(self.enterContext(TemporaryDirectory())) / "index.html"
        page.write_text(explorer.render({"funds": ["saved"]}), encoding="utf-8")
        with (patch.object(explorer, "OUTPUT", page), patch("sys.argv", ["explorer", "--open"]),
              patch.object(explorer, "build") as build, patch.object(explorer, "open_page") as launch,
              patch.object(explorer.explorer_server, "make_server") as make_server,
              patch.object(explorer, "_owner", return_value="local-analyst"), patch("builtins.print")):
            explorer.main()
            build.assert_not_called()
            launch.assert_called_once_with(make_server.return_value.url)
            make_server.return_value.serve_until_idle.assert_called_once()
            launch.side_effect = OSError()
            with self.assertRaisesRegex(SystemExit, "index.html"):
                explorer.main()

    def test_failed_refresh_keeps_last_page(self):
        page = Path(self.enterContext(TemporaryDirectory())) / "index.html"
        page.write_text("saved", encoding="utf-8")
        data = {"stale": False, "funds": [{"history_stale": True}]}
        with (patch.object(explorer, "OUTPUT", page), patch.object(explorer.explorer_data, "snapshot", return_value=data),
              patch.object(explorer.explorer_quotes, "enrich") as quotes,
              self.assertRaises(explorer.RefreshUnavailable)):
            explorer.build()
        quotes.assert_not_called()
        self.assertEqual(page.read_text(encoding="utf-8"), "saved")

    def test_old_snapshot_supplies_only_data_to_current_app(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "index.html"
        payload = {"funds": ["saved"], "researchDate": "original", "links": {"old": "localhost:3000"}}
        path.write_text('<script type="application/json" id="data">' + json.dumps(payload)
                        + '</script><script>oldCode()</script>', encoding="utf-8")
        page = explorer.saved_page(path)
        self.assertNotIn("oldCode", page)
        self.assertNotIn("localhost:3000", page)
        self.assertIn("/api/workspace", page)
        self.assertIn('"researchDate":"original"', page)
        self.assertNotIn("#session=", page)

    def test_manager_credentials_are_checked_when_configured(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(explorer._owner(), "local-analyst")
        with (patch.dict("os.environ", {"TUNA_FARM_OPENBB_KEYS": json.dumps({"analyst": "a" * 32})}),
              patch("getpass.getpass", side_effect=["bad", "a" * 32])):
            with self.assertRaises(ValueError):
                explorer._owner()
            self.assertEqual(explorer._owner(), "analyst")

    def test_disclosures_remain_data_in_an_offline_document(self):
        name = "종목 </script><script>unsafe()</script>"
        page = explorer.render({"name": name})
        self.assertNotIn(name, page)
        self.assertEqual(page.count("<script"), 2)
        payload = page.split('id="data">')[1].split("</script>")[0]
        self.assertEqual(json.loads(payload)["name"], name)
        self.assertIn("default-src 'none'", page)
        with self.assertRaises(ValueError):
            explorer.render({"price": float("nan")})
