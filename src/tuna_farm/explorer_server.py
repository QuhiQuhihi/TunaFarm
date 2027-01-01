"""Serve one public Explorer page and a session-bound local research workspace."""

import json
import secrets
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from time import monotonic

from .workspace import load

_MAX_BODY = 128 * 1024
_POLICY = (
    "default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
    "frame-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)


class _ExplorerServer(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR can allow simultaneous listeners on the same port.
    allow_reuse_address = False
    daemon_threads = False  # Let a save finish when the launcher exits.

    def __init__(self, html, handler_factory, port):
        self.html = html.encode("utf-8")
        self._factory = handler_factory
        self._workspace = None
        self._lock = Lock()
        self._session = secrets.token_urlsafe(32)
        super().__init__(("127.0.0.1", port), _Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = "http://" + self.host
        self.url = self.origin + "/#session=" + self._session

    def dispatch(self, request):
        with self._lock:
            if self._workspace is None:
                self._workspace = self._factory()
        return self._workspace.handle(request)

    def serve_until_idle(self, seconds):
        self.last_used = monotonic()
        while (remaining := self.last_used + seconds - monotonic()) > 0:
            self.timeout = min(remaining, 1.0)  # Poll for Ctrl+C on Windows.
            self.handle_request()

    def handle_error(self, request, client_address):
        pass  # Never log requests or private records, including on a disconnected tab.


class _Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *args):
        pass

    def send_error(self, code, message=None, explain=None):
        # BaseHTTPRequestHandler otherwise echoes parts of malformed requests.
        self.close_connection = True
        self._send(code, json.dumps({"error": "지원하지 않는 요청입니다."}).encode())

    def _send(self, status, payload, mime="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", _POLICY)
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def _reject(self, status, message):
        self.close_connection = True
        self._send(status, json.dumps({"error": message}).encode())
        if self.command == "POST" and not getattr(self, "_body_read", False):
            # Windows may reset the connection before the error reaches the client
            # if upload bytes are still pending. Discard bounded bytes only, even
            # for rejected transfers with no usable Content-Length.
            deadline = monotonic() + 0.1
            remaining = _MAX_BODY + 1
            with suppress(OSError):
                while remaining and (timeout := deadline - monotonic()) > 0:
                    self.connection.settimeout(timeout)
                    chunk = self.rfile.read1(min(remaining, 8192))
                    if not chunk:
                        break
                    remaining -= len(chunk)

    def _valid_host(self):
        return self.headers.get_all("Host") == [self.server.host]

    def do_GET(self):
        if not self._valid_host() or self.headers.get_all("Origin") not in (None, [self.server.origin]):
            return self._reject(403, "이 주소에서 대시보드를 열 수 없습니다.")
        if self.path != "/":
            return self._reject(404, "페이지를 찾을 수 없습니다.")
        self.server.last_used = monotonic()
        self._send(200, self.server.html, "text/html")

    def do_POST(self):
        tokens = self.headers.get_all("X-Explorer-Session", [])
        if (not self._valid_host() or self.headers.get_all("Origin") != [self.server.origin]
                or len(tokens) != 1 or not tokens[0].isascii()
                or not secrets.compare_digest(tokens[0], self.server._session)):
            return self._reject(403, "Tuna Farm Explorer 실행 파일로 대시보드를 다시 열어 주세요.")
        if self.path != "/api/workspace":
            return self._reject(404, "지원하지 않는 요청입니다.")
        if (len(self.headers.get_all("Content-Type", [])) != 1
                or self.headers.get_content_type() != "application/json"):
            return self._reject(415, "JSON 요청만 처리할 수 있습니다.")
        sizes = self.headers.get_all("Content-Length", [])
        if ("Transfer-Encoding" in self.headers or len(sizes) != 1 or not sizes[0].isascii()
                or not sizes[0].isdigit() or len(sizes[0]) > 6 or not 0 < int(sizes[0]) <= _MAX_BODY):
            return self._reject(413, "요청 크기는 128 KiB 이하여야 합니다.")
        length = int(sizes[0])
        try:
            body = self.rfile.read(length)
            self._body_read = True
            request = load(body.decode("utf-8"))
            if len(body) != length or not isinstance(request, dict):
                raise ValueError
            json.dumps(request, allow_nan=False, ensure_ascii=False).encode()
        except (ValueError, RecursionError, OSError):
            return self._reject(400, "요청 내용을 확인하세요.")
        self.server.last_used = monotonic()
        try:
            try:
                result = self.server.dispatch(request)
            except ValueError as exc:
                return self._reject(400, str(exc))
            response = json.dumps(result, ensure_ascii=False, allow_nan=False).encode()
        except Exception:  # noqa: BLE001 -- local backend failures must not disclose paths or records
            return self._reject(503, "로컬 연구 기록을 확인할 수 없습니다. 자료와 폴더 접근 권한을 확인하세요.")
        self._send(200, response)


def make_server(html: str, handler_factory, *, port=0):
    """Open server.url in the local browser only. Its fragment grants workspace access."""
    return _ExplorerServer(html, handler_factory, port)
