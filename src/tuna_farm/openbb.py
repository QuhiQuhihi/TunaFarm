"""FINOS Workspace / OpenBB connector for the ETF desk and its journal."""

import json
import os
import secrets
import sqlite3
import webbrowser
from contextlib import closing, suppress
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

from . import lab_widgets
from .analysis import identity, required
from .journal import record, timeline
from .trading_r1 import read_note
from .widgets import WIDGET_IDS, apps, select_item, tables, widgets
from .workspace import Desk, load

_FIELDS = {"finding": "관찰", "hypothesis": "가설", "counterargument": "다른 설명",
           "next_check": "다음 확인 사항"}
_R1 = {"session_id": "Trading-R1 세션", "turn_id": "완료 턴", "evidence_id": "근거 번호 (선택)"}
_DEMO_OWNER = "demo-manager"
_EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def note_form(items, with_r1, *, finos):
    """OpenBB form submissions carry their own fields, independent of GET filters."""
    def field(name, label, **extra):
        return {"type": "text", "paramName": name, "label": label, "description": label,
                "value": None if "options" in extra else "", **extra}

    targets = []
    refs = {}
    for run_id, item in items.items():
        ctx = item["result"]["context"]
        fund = ctx["fund_id"]
        targets.append({"label": f"{fund} · {run_id} · {ctx['as_of']}", "value": run_id})
        for ref in item["refs"]:
            refs.setdefault(ref, []).append(fund)
    inputs = [
        field("run_id", "기록할 ETF · 실행 ID", options=targets),
        field("source_refs", "직접 작성 시 근거 ID", multiSelect=True, options=[
            {"label": f"{ref} · {', '.join(dict.fromkeys(funds))}", "value": ref}
            for ref, funds in refs.items()]),
        *(field(key, label) for key, label in _FIELDS.items()),
    ]
    instructions = ("현재 ETF와 같은 실행 ID를 선택하세요." if finos else
                    "조회 필터와 별개로 아래에서 기록할 ETF와 실행을 선택하세요.")
    instructions += " 직접 작성할 때는 근거를 선택하고 네 항목을 채우세요."
    if with_r1:
        instructions += " Trading-R1 초안을 가져올 때는 실행과 세션, 턴만 지정하세요. 근거 번호는 선택 사항입니다."
        inputs.extend(field(key, label) for key, label in _R1.items())
    inputs.append({"type": "button", "paramName": "save_note", "label": "초안 저장",
                   "description": "매니저의 검토 대기 기록으로 추가", "value": True})
    return {"paramName": "form", "type": "form", "label": "분석 기록 추가",
            "description": instructions, "endpoint": "tuna-farm/notes/{fund_id}" if finos else "tuna-farm/notes",
            "inputParams": inputs}


def _text(value):
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > 4096 or "\0" in value:
        raise ValueError("텍스트는 항목별로 4,096자까지 입력하세요.")
    value.encode("utf-8")
    return value.strip()


class Connector:
    def __init__(self, desk, sessions=None, *, demo=False, finos=False, lab_sources=()):
        self.desk = desk
        self.sessions = sessions
        self.demo = demo
        self.definitions = widgets(desk.items)
        form = note_form(desk.items, sessions is not None, finos=finos)
        self.columns = {}
        if finos:
            # The public FINOS build includes the HTML viewer. No proprietary
            # grid plugin or script execution in the widget is needed.
            for slug in WIDGET_IDS:
                widget = self.definitions["tuna_farm_" + slug]
                self.columns[slug] = widget.pop("data")["table"]["columnsDefs"]
                widget.update(type="html", endpoint="finos/" + slug)
        self.definitions["tuna_farm_journal"]["params"].append(form)
        self.templates = apps(desk.items)
        kinds = {item["result"]["context"]["data_kind"] for item in desk.items.values()}
        if len(kinds) != 1 or (demo and kinds != {"synthetic"}):
            raise ValueError("Use one data kind per backend and synthetic examples only for demo")
        self.data_kind = kinds.pop()
        if lab_sources and (not finos or demo):
            raise ValueError("--lab-source requires a non-demo FINOS connector")
        self.lab_sources = lab_widgets.read_sources(lab_sources, self.data_kind)
        if finos:
            lab_widgets.install(self, self.lab_sources)

    def get(self, route, params):
        if route == "/":
            return {"name": "Tuna Farm ETF", "demo": self.demo, "finos": bool(self.columns)}
        if route == "/widgets.json":
            return self.definitions
        if route == "/apps.json":
            return self.templates
        if route == "/agents.json":
            return {}  # The journal imports selected local turns, without a live agent.
        if self.columns and route.startswith("/finos/lab/") and route[11:] in lab_widgets.SLUGS:
            from .lab_render import render
            return render(self.desk.db, self.data_kind, route[11:], params)
        if route.startswith("/finos/") and (slug := route.removeprefix("/finos/")) in self.columns:
            from .finos_render import render_widget
            item = select_item(self.desk.items, params.get("fund_id"), params.get("run_id") or None)
            rows = self.get("/tuna-farm/" + slug, params)
            theme = "light" if params.get("theme") == "light" else "dark"
            fragment = render_widget(slug, rows, item["result"]["context"], self.columns[slug], theme)
            return ('<!doctype html><html lang="ko"><head><meta charset="utf-8"></head>'
                    '<body style="margin:0">' + fragment + '</body></html>')
        slug = route.removeprefix("/tuna-farm/")
        if not route.startswith("/tuna-farm/") or slug not in WIDGET_IDS:
            raise LookupError
        fund_id, run_id = params.get("fund_id"), params.get("run_id") or None
        if slug == "journal":
            select_item(self.desk.items, fund_id)
            return timeline(self.desk.db, fund_id, self.data_kind, run_id=run_id,
                            owner=params.get("owner"))
        return tables(self.desk.items, slug, fund_id, run_id)

    def submit(self, owner, data):
        allowed = {"run_id", "fund_id", "source_refs", "save_note", *_FIELDS, *_R1}
        if not isinstance(data, dict) or data.keys() - allowed or data.get("save_note") is not True:
            raise ValueError("지원하지 않는 입력 항목입니다.")
        run_id = data.get("run_id")
        if not isinstance(run_id, str) or run_id not in self.desk.items:
            raise ValueError("현재 연결에서 기록할 ETF와 실행 ID를 선택하세요.")
        ctx = self.desk.items[run_id]["result"]["context"]
        fund = ctx["fund_id"]
        if data.get("fund_id", fund) != fund:
            raise ValueError("ETF와 실행 ID가 일치하지 않습니다.")
        item = {"kind": "note", "owner": owner, "run_id": run_id}
        manual = {key: _text(data.get(key)) for key in _FIELDS}
        session, turn, evidence = (_text(data.get(key)) for key in _R1)
        refs = data.get("source_refs")
        if session or turn or evidence:
            if not self.sessions or not (session and turn) or any(manual.values()) or refs:
                raise ValueError("Trading-R1을 연결하고 직접 작성란을 비운 뒤 세션과 턴을 함께 입력하세요.")
            if self.demo and session != "desk-review":
                raise ValueError("데모에서는 desk-review 합성 세션만 사용할 수 있습니다.")
            folder = self.sessions if self.demo else self.sessions / identity(owner)
            draft = read_note(folder, session, turn, evidence_id=evidence or None)
            if draft.pop("fund_id") != fund or draft["run_id"] != run_id:
                raise ValueError("Trading-R1 초안의 ETF 또는 실행 ID가 다릅니다.")
            item.update(draft, origin="trading_r1", r1_session=session, r1_turn=turn)
            # One immutable draft per manager and session turn, even if the file changes.
            unique = ["trading_r1", owner, session, turn]
        else:
            required(manual, " ".join(_FIELDS))
            if isinstance(refs, str):
                refs = [refs]
            if not isinstance(refs, list) or not refs or not all(isinstance(s, str) for s in refs):
                raise ValueError("선택한 실행의 근거를 지정하세요.")
            item.update(manual, origin="human", source_refs=sorted(set(refs)))
            unique = item
        digest = sha256(json.dumps(unique, sort_keys=True).encode()).hexdigest()
        item["id"] = "note-" + digest
        added = record(self.desk.db, item)
        status = "검토 대기 초안을 저장했습니다." if added else "이미 저장된 초안입니다."
        return {"id": item["id"], "added": added, "fund_id": fund, "run_id": run_id,
                "message": f"{fund} · {run_id} · {status}"}


def manager_keys():
    try:
        keys = load(os.environ.get("TUNA_FARM_OPENBB_KEYS", "{}"))
        if (isinstance(keys, dict) and keys and len(set(keys.values())) == len(keys)
                and len({name.casefold() for name in keys}) == len(keys)
                and all(identity(name) and isinstance(key, str) and len(key) >= 32
                        and key.isascii() and key.isprintable() and not key.isspace()
                        and key == key.strip() for name, key in keys.items())):
            return keys
    except (ValueError, TypeError):
        pass
    raise ValueError("Set TUNA_FARM_OPENBB_KEYS to a JSON map of manager IDs to unique API keys (32+ ASCII characters)")


class _WorkspaceServer(ThreadingHTTPServer):
    # Windows SO_REUSEADDR permits two active listeners on the same endpoint.
    allow_reuse_address = os.name != "nt"


def make_server(connector, port, *, keys, origin, reader_key=None):
    if not connector.demo and not keys:
        raise ValueError("Manager keys required")
    read_routes = getattr(connector, "read_routes", None)
    write_routes = getattr(connector, "write_routes", {})
    reader_routes = getattr(connector, "reader_routes", frozenset())
    if reader_key is not None and (
        connector.demo or not reader_routes or not reader_routes.issubset(read_routes)
        or not isinstance(reader_key, str) or not reader_key.isascii() or not reader_key.isprintable()
        or len(reader_key) < 32 or reader_key.split() != [reader_key] or reader_key in keys.values()
    ):
        raise ValueError("Provide a distinct read-only key for the public research service")
    url = urlsplit(origin)
    if (not url.hostname or origin != f"{url.scheme}://{url.netloc}" or url.username is not None
            or "*" in origin or not origin.isascii() or any(ch.isspace() for ch in origin)
            or not (url.scheme == "https" or
                    (url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1"}))):
        raise ValueError("Provide the exact HTTPS Workspace origin or a loopback origin")

    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def log_message(self, *args):
            pass  # Never log manager filters, note content, headers or session identifiers.

        def _send(self, status, response):
            html = isinstance(response, str)
            body = (response.encode() if html else
                    b"" if status == 204 else json.dumps(response, ensure_ascii=False, allow_nan=False).encode())
            self.send_response(status)
            if status == 204 and getattr(connector, "team_home", None) is not None:
                self.send_header("X-Tuna-Workspace", "workflow")
            if self.headers.get("Origin") == origin:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
                methods = "GET, OPTIONS" if read_routes else "GET, POST, OPTIONS"
                if self.path.split("?")[0] in write_routes:
                    methods = "POST, OPTIONS"
                self.send_header("Access-Control-Allow-Methods", methods)
                self.send_header("Access-Control-Allow-Headers", "Content-Type, X-API-KEY, Accept")
                self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Content-Type", ("text/html" if html else "application/json") + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _reject(self, status, message):
            self.close_connection = True
            self._send(status, {"error": message})
            if self.command != "POST":
                return
            # Unread upload bytes can reset the socket on Windows before the client
            # receives the rejection. Bound the reads and never process the body.
            with suppress(OSError, ValueError):
                length = int(self.headers.get("Content-Length", 0))
                self.connection.settimeout(0.1)
                for _ in range(4):
                    if length <= 0:
                        break
                    chunk = self.rfile.read1(min(length, 64 * 1024))
                    if not chunk:
                        break
                    length -= len(chunk)

        def _handle(self):
            # The FINOS API container rewrites localhost to host.docker.internal.
            hosts = {"localhost", "127.0.0.1", "host.docker.internal"}
            if (self.headers.get("Host") not in {f"{host}:{self.server.server_port}" for host in hosts}
                    or self.headers.get("Origin") not in (None, origin)):
                return self._reject(403, "Workspace origin or host not allowed")
            if self.command == "OPTIONS":
                if read_routes:
                    route = self.path.split("?")[0]
                    return self._send(204 if route in read_routes or route in write_routes else 404, {})
                routes = {"/", "/widgets.json", "/apps.json", "/agents.json", "/tuna-farm/notes",
                          *("/finos/" + slug for slug in connector.columns),
                          *("/tuna-farm/" + slug for slug in WIDGET_IDS)}
                if connector.columns:
                    routes.update("/finos/lab/" + slug for slug in lab_widgets.SLUGS)
                    routes.update("/tuna-farm/research/" + slug for slug in lab_widgets.SLUGS)
                valid = self.path.split("?")[0] in routes or self.path.startswith("/tuna-farm/notes/")
                return self._send(204 if valid else 404, {})
            owner = _DEMO_OWNER if connector.demo else None
            reader = False
            if not connector.demo:
                key = self.headers.get("X-API-KEY", "").encode()
                reader = reader_key is not None and secrets.compare_digest(key, reader_key.encode())
                owner = next((user for user, expected in keys.items()
                              if secrets.compare_digest(key, expected.encode())), None)
            if not owner and not reader:
                return self._reject(401, "Manager key required")
            if reader and self.command != "GET":
                return self._reject(403, "Read-only source key")
            if read_routes and self.command != "GET" and self.path not in write_routes:
                return self._reject(405, "Read-only endpoint")
            try:
                path = urlsplit(self.path)
                if self.command == "GET":
                    if reader and path.path not in reader_routes:
                        return self._reject(403, "Read-only source key")
                    params = parse_qsl(path.query, max_num_fields=32)
                    if len(dict(params)) != len(params):
                        raise ValueError("Duplicate query field")
                    response = connector.get(path.path, dict(params))
                elif (path.path in write_routes or path.path == "/tuna-farm/notes"
                      or path.path.startswith("/tuna-farm/notes/")
                      or (connector.columns and path.path.startswith("/tuna-farm/research/"))) and not path.query:
                    if self.headers.get_content_type() != "application/json":
                        return self._reject(415, "Use application/json")
                    length = int(self.headers.get("Content-Length", 0))
                    if not 0 < length <= 128 * 1024 or "Transfer-Encoding" in self.headers:
                        return self._reject(413, "Expected a JSON body up to 128 KiB")
                    data = load(self.rfile.read(length).decode("utf-8"))
                    if path.path in write_routes:
                        return self._send(200, connector.submit(owner, path.path, data))
                    if path.path.startswith("/tuna-farm/research/"):
                        slug = path.path.removeprefix("/tuna-farm/research/")
                        return self._send(200, lab_widgets.submit(connector, slug, owner, data))
                    if path.path != "/tuna-farm/notes":
                        fund_id = unquote(path.path.removeprefix("/tuna-farm/notes/"))
                        if not isinstance(data, dict) or data.setdefault("fund_id", fund_id) != fund_id:
                            raise ValueError("ETF 필터가 변경되었습니다.")
                    response = connector.submit(owner, data)
                else:
                    return self._reject(404, "Unknown endpoint")
                self._send(200, response)
            except (UnicodeError, RecursionError, json.JSONDecodeError):
                self._send(400, {"error": "Invalid JSON or UTF-8"})
            except (ValueError, ArithmeticError) as exc:
                self._send(400, {"error": str(exc)})
            except LookupError:
                self._send(404, {"error": "Unknown endpoint"})
            except (OSError, sqlite3.Error):
                if read_routes:
                    return self._send(503, {"error": "History unavailable. Check the local audit and SQLite release."})
                self._send(503, {"error": "기록 DB와 세션 파일 접근을 확인하세요."})

        do_GET = do_POST = do_OPTIONS = _handle

    return _WorkspaceServer(("127.0.0.1", port), Handler)


def launch(args):
    if not 0 <= args.port <= 65535:
        raise ValueError("Invalid connector port")
    if args.demo:
        if args.inputs or args.out or args.db or args.sessions:
            raise ValueError("--demo uses only the bundled examples and its own journal")
        inputs = [_EXAMPLES / name for name in ("passive.json", "active.json")]
        out, sessions, keys = Path("runs/openbb-demo"), _EXAMPLES / "trading-r1", {}
    else:
        if not args.inputs or not args.out:
            raise ValueError("Specify input files and --out, or use --demo")
        inputs, out, sessions, keys = args.inputs, args.out, args.sessions, manager_keys()
    desk = Desk(out, args.db or out / "desk.sqlite")
    for path in inputs:
        desk.add(load(path.read_text(encoding="utf-8-sig")))
    connector = Connector(desk, sessions, demo=args.demo, finos=args.action == "finos",
                          lab_sources=args.lab_source)
    if args.demo and args.action == "finos":
        from .lab_commands import seed
        seed(desk.db)
    try:
        server = make_server(connector, args.port, keys=keys, origin=args.origin)
    except OSError:
        # Double-clicking the local launcher again should reopen the existing desk.
        if not (args.demo and args.open and args.action == "finos" and _running_demo(args.port)):
            raise
        webbrowser.open(args.origin + "/app")
        return 0
    with server:
        print(f"FINOS Workspace  |  Tuna Farm ETF  |  {connector.data_kind}")
        print(f"Connections > Connect Backend  |  http://localhost:{server.server_port}")
        print(f"Workspace: {args.origin}  |  Ctrl+C to stop", flush=True)
        if args.open:
            webbrowser.open(args.origin + "/app")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


def _running_demo(port):
    try:
        with closing(HTTPConnection("127.0.0.1", port, timeout=2)) as client:
            client.request("GET", "/")
            res = client.getresponse()
            return res.status == 200 and json.loads(res.read(1024)) == {
                "name": "Tuna Farm ETF", "demo": True, "finos": True}
    except (OSError, ValueError, HTTPException):
        return False
