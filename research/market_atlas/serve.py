"""Read-only, offline Market Atlas preview and standalone HTML export."""

import argparse
import base64
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if __package__:
    from .config import DATA, ROOT
else:
    from config import DATA, ROOT


ASSETS = Path(__file__).resolve().parent
UI = ROOT / "src" / "tuna_farm" / "web" / "explorer" / "atlas"
SCRIPTS = ("atlas.js", "terrain.js", "detail.js", "controls.js")
DEFAULT_PORT = 52483
POLICY = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "connect-src 'none'; base-uri 'none'; form-action 'none'"
)


def render(compact=False):
    """Inline the local assets and only the assembled public atlas payload."""
    template = (ASSETS / "atlas.html").read_text(encoding="utf-8")
    for marker in ("/*ATLAS_CSS*/", "<!--ATLAS_VIEW-->", "/*ATLAS_JS*/", "__ATLAS_DATA__"):
        if template.count(marker) != 1:
            raise ValueError(f"atlas.html에서 {marker} 위치를 확인하세요.")
    css = (UI / "atlas.css").read_text(encoding="utf-8")
    view = (UI / "view.html").read_text(encoding="utf-8")
    scripts = "\n;\n".join(
        path.read_text(encoding="utf-8")
        for path in (ASSETS / "preview.js", *(UI / name for name in SCRIPTS))
    )
    path = DATA / ("core.json.gz" if compact else "atlas.json.gz")
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return (
        template.replace("/*ATLAS_CSS*/", css)
        .replace("<!--ATLAS_VIEW-->", view)
        .replace("/*ATLAS_JS*/", scripts)
        .replace("__ATLAS_DATA__", encoded)
    )


def page(compact=False):
    """Return a complete self-contained page, including the offline policy."""
    return f"""<!doctype html>
<html lang="ko"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{POLICY}">
<title>시장 지형도 · Tuna Farm</title>
<style>html,body{{margin:0}}</style>
</head><body>{render(compact)}</body></html>"""


class _Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *args):
        pass

    def _send(self, status, body=b""):
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", POLICY + "; frame-ancestors 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        if status == 405:
            self.send_header("Allow", "GET")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def send_error(self, code, message=None, explain=None):
        # Avoid echoing request data on unsupported methods or malformed input.
        self.close_connection = True
        self._send(405 if code == 501 else code)

    def do_GET(self):
        if self.headers.get_all("Host") != [self.server.host] or self.headers.get_all(
            "Origin"
        ) not in (None, [self.server.origin]):
            return self._send(403)
        if self.path != "/" or self.requestline.split()[1] != "/":
            return self._send(404)
        self._send(200, self.server.html)


class _Preview(ThreadingHTTPServer):
    allow_reuse_address = False


def make_server(*, port=DEFAULT_PORT, compact=False):
    """Read all local files before opening a loopback-only socket."""
    html = page(compact).encode("utf-8")
    server = _Preview(("127.0.0.1", port), _Handler)
    server.html = html
    server.host = f"127.0.0.1:{server.server_port}"
    server.origin = "http://" + server.host
    server.url = server.origin + "/"
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--compact", action="store_true", help="Use core.json.gz.")
    parser.add_argument(
        "--open", action="store_true", help="Open the preview in a browser."
    )
    parser.add_argument(
        "--export",
        type=Path,
        help="Write a standalone HTML file outside the repository.",
    )
    args = parser.parse_args(argv)
    try:
        if args.export:
            target = args.export.expanduser().resolve()
            if target.is_relative_to(ROOT):
                parser.error("내보낼 HTML 파일은 저장소 밖에 지정하세요.")
            html = page(args.compact)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(html, encoding="utf-8")
            print(target)
            if args.open:
                webbrowser.open(target.as_uri())
            return
        if not 1 <= args.port <= 65535:
            parser.error("포트는 1~65535 사이에서 선택하세요.")
        with make_server(port=args.port, compact=args.compact) as server:
            print(server.url, flush=True)
            if args.open:
                webbrowser.open(server.url)
            server.serve_forever()
    except FileNotFoundError as exc:
        parser.error(
            f"{Path(exc.filename).name} 파일을 찾을 수 없습니다. 화면 파일과 자료 생성 여부를 확인하세요."
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
