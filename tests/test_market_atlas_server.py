"""Synthetic, loopback-only checks for the standalone atlas preview."""

import base64
import gzip
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from http.client import HTTPConnection
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from research.market_atlas import serve


class AtlasServerTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(serve, "ASSETS", self.root))
        self.enterContext(patch.object(serve, "UI", self.root))
        self.enterContext(patch.object(serve, "DATA", self.root))
        (self.root / "atlas.html").write_text(
            '<style>/*ATLAS_CSS*/</style><main data-input="__ATLAS_DATA__"><!--ATLAS_VIEW--></main>'
            "<script>/*ATLAS_JS*/</script>",
            encoding="utf-8",
        )
        (self.root / "atlas.css").write_text("main{display:grid}", encoding="utf-8")
        (self.root / "view.html").write_text("관측", encoding="utf-8")
        for file in ("preview.js", "atlas.js", "terrain.js", "detail.js", "controls.js"):
            (self.root / file).write_text(f"// {file}", encoding="utf-8")
        for part in ("atlas", "core"):
            payload = gzip.compress(f'["{part}"]'.encode())
            (self.root / f"{part}.json.gz").write_bytes(payload)

    def test_inline_assets_and_explicit_compact_data(self):
        for compact, part in ((False, "atlas"), (True, "core")):
            fragment = serve.render(compact)
            self.assertNotIn("<html", fragment)
            self.assertIn("<style>main{display:grid}</style>", fragment)
            self.assertIn("관측</main>", fragment)
            order = [
                fragment.index(file)
                for file in ("preview.js", "atlas.js", "terrain.js", "detail.js", "controls.js")
            ]
            self.assertEqual(order, sorted(order))
            encoded = fragment.split('data-input="')[1].split('"')[0]
            self.assertEqual(
                gzip.decompress(base64.b64decode(encoded)), f'["{part}"]'.encode()
            )
            document = serve.page(compact)
            self.assertIn(fragment, document)
            self.assertIn('<html lang="ko">', document)
            self.assertIn("width=device-width", document)
            self.assertIn(serve.POLICY, document)

    def test_only_local_get_root_exposes_page(self):
        server = self.enterContext(serve.make_server(port=0))
        self.assertEqual(server.server_address[0], "127.0.0.1")
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        for method, path, headers, status in [
            ("GET", "/", {}, 200),
            ("GET", "/", {"Origin": server.origin}, 200),
            ("GET", "/", {"Host": "example.invalid"}, 403),
            ("GET", "/", {"Origin": "https://example.invalid"}, 403),
            ("GET", "/", {"Origin": "null"}, 403),
            ("GET", "/?path=data", {}, 404),
            ("GET", "/api/workspace", {}, 404),
            ("GET", "/atlas.json.gz", {}, 404),
            ("POST", "/", {}, 405),
            ("POST", "/api/workspace", {"Origin": server.origin}, 405),
        ]:
            with (
                self.subTest(method=method, path=path, headers=headers),
                closing(HTTPConnection(*server.server_address, timeout=3)) as conn,
            ):
                conn.request(method, path, headers=headers)
                response = conn.getresponse()
                self.assertEqual(response.status, status)
                self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
                self.assertEqual(response.getheader("Cache-Control"), "no-store")
                policy = response.getheader("Content-Security-Policy")
                for rule in (
                    "default-src 'none'",
                    "connect-src 'none'",
                    "frame-ancestors 'none'",
                    "script-src 'unsafe-inline'",
                    "style-src 'unsafe-inline'",
                ):
                    self.assertIn(rule, policy)
                self.assertEqual(
                    response.read().decode(), serve.page() if status == 200 else ""
                )

    def test_export_stays_outside_repo_and_opens_only_on_request(self):
        target = self.root / "export" / "preview.html"
        with (
            patch.object(serve, "make_server") as server,
            patch.object(serve.webbrowser, "open") as browser,
        ):
            with redirect_stdout(StringIO()):
                serve.main(["--export", str(target)])
                browser.assert_not_called()
                self.assertEqual(target.read_text(encoding="utf-8"), serve.page())
                serve.main(["--export", str(target), "--compact", "--open"])
                self.assertEqual(target.read_text(encoding="utf-8"), serve.page(True))
                browser.assert_called_once_with(target.resolve().as_uri())
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                serve.main(["--export", str(serve.ROOT / "atlas-preview.html")])
            server.assert_not_called()

    def test_missing_data_fails_before_binding(self):
        (self.root / "atlas.json.gz").unlink()
        with (
            patch.object(serve, "_Preview") as server,
            redirect_stderr(StringIO()) as messages,
        ):
            with self.assertRaises(SystemExit) as caught:
                serve.main([])
            self.assertEqual(caught.exception.code, 2)
            self.assertIn("atlas.json.gz", messages.getvalue())
            server.assert_not_called()
