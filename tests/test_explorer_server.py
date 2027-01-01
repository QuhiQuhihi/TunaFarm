"""Explorer keeps local records off the public page and requires one launch session."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from threading import Thread
from unittest import TestCase
from unittest.mock import Mock
from urllib.parse import urlsplit

from tuna_farm.explorer_server import make_server


class ExplorerServerTests(TestCase):
    def setUp(self):
        self.workspace = Mock()
        self.workspace.handle.return_value = {"ideas": ["비공개 초안"]}
        self.factory = Mock(return_value=self.workspace)
        self.server = self.enterContext(make_server("<p>공시</p>", self.factory))
        thread = Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        page = urlsplit(self.server.url)
        self.assertEqual(self.server.server_address, ("127.0.0.1", page.port))
        self.assertEqual(page.path, "/")
        self.assertFalse(page.query)
        self.assertTrue(page.fragment.startswith("session="))
        self.token = page.fragment.removeprefix("session=")
        self.headers = {"Content-Type": "application/json", "Origin": f"http://{page.netloc}",
                        "X-Explorer-Session": self.token}

    def request(self, status=200, path="/api/workspace", body=b'{"op":"catalog"}', headers=None, method="POST"):
        with closing(HTTPConnection(*self.server.server_address, timeout=3)) as client:
            client.request(method, path, body, self.headers if headers is None else headers)
            response = client.getresponse()
            raw = response.read().decode()
            self.assertEqual(response.status, status)
            self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
            self.assertNotIn(self.token, raw)
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            policy = response.getheader("Content-Security-Policy")
            self.assertIn("connect-src 'self'", policy)
            self.assertIn("frame-ancestors 'none'", policy)
            if method == "GET" and status == 200:
                return raw
            data = json.loads(raw)
            if status >= 400:
                self.assertEqual(set(data), {"error"})
            return data

    def test_public_page_is_independent_and_workspace_is_shared_per_launch(self):
        self.assertEqual(self.request(path="/", body=None, headers={}, method="GET"), "<p>공시</p>")
        self.factory.assert_not_called()
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda _: self.request(), range(4)))
        self.assertEqual(results, [{"ideas": ["비공개 초안"]}] * 4)
        self.workspace.handle.assert_called_with({"op": "catalog"})
        self.factory.assert_called_once_with()
        with make_server("공시", self.factory) as another:
            self.assertNotEqual(self.token, urlsplit(another.url).fragment.removeprefix("session="))

    def test_only_session_bound_same_origin_requests_can_open_the_workspace(self):
        for field in ("Origin", "X-Explorer-Session"):
            self.request(403, headers={k: v for k, v in self.headers.items() if k != field})
        for field, value in (("Host", "example.invalid"), ("Origin", "null"), ("Origin", "https://example.invalid"),
                             ("X-Explorer-Session", self.token + "x"), ("X-Explorer-Session", "é")):
            self.request(403, headers={**self.headers, field: value})
        self.request(403, path="/", headers={"Host": "example.invalid"}, method="GET", body=None)
        self.request(404, method="GET", body=None)
        self.request(404, path="/api/workspace?op=submit")
        self.request(404, path="/tuna-farm/desk/ideas")
        self.request(501, method="OPTIONS", body=None)
        self.factory.assert_not_called()

    def test_only_bounded_unambiguous_json_objects_are_dispatched(self):
        for body in (b"[]", b"not json", b'{"op":1,"op":2}', b'{"field":NaN}', b'{"field":"\xff"}'):
            self.request(400, body=body)
        self.request(415, headers={**self.headers, "Content-Type": "text/plain"})
        self.request(413, headers={**self.headers, "Transfer-Encoding": "chunked"})
        self.request(413, body=b"")
        self.request(413, body=b"{}" + b" " * (128 * 1024 - 1))
        self.factory.assert_not_called()
        self.request(body=b"{}" + b" " * (128 * 1024 - 2))
        self.workspace.handle.assert_called_once_with({})

    def test_retry_after_initialization_failure_and_safe_errors(self):
        self.factory.side_effect = [OSError("private path"), self.workspace]
        self.assertNotIn("private path", self.request(503)["error"])
        self.workspace.handle.side_effect = ValueError("날짜 확인")
        self.assertEqual(self.request(400), {"error": "날짜 확인"})
        self.workspace.handle.side_effect = RuntimeError("private details")
        self.assertNotIn("private details", self.request(503)["error"])

    def test_idle_launcher_exits_without_initializing_workspace(self):
        with make_server("공시", self.factory) as server:
            thread = Thread(target=server.serve_until_idle, args=(0.05,), daemon=True)
            thread.start()
            thread.join(2)
            self.assertFalse(thread.is_alive())
        self.factory.assert_not_called()
