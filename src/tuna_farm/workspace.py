"""A single local ETF desk. The HTML export also works without a server."""
import json
import secrets
import sqlite3
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

from .analysis import analyze, identity
from .journal import record, records, register_run, source_refs
from .report import render


def _unique(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("duplicate JSON field or security identifier")
    return result


def load(text):
    return json.loads(text, object_pairs_hook=_unique)


def save(path, text):
    if path.exists():
        if path.read_text(encoding="utf-8") != text:
            raise ValueError("output differs. Use a new ID or filename to preserve the prior report")
        return
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def calculate(data, out, db=None):
    result = analyze(data)
    folder = out / result["run_id"]
    note = render(result)

    def persist():
        folder.mkdir(parents=True, exist_ok=True)
        save(folder / "result.json", json.dumps(result, indent=2, allow_nan=False, ensure_ascii=False) + "\n")
        save(folder / "review.md", note)

    if db:
        out.mkdir(parents=True, exist_ok=True)
        register_run(db, result, persist=persist)
    else:
        persist()
    return result


class Desk:
    """Only explicitly selected runs are visible, even when sharing a local journal."""

    def __init__(self, out, db):
        self.out = out
        self.db = db
        self.items = {}

    def add(self, data):
        result = calculate(data, self.out, self.db)
        run_id = result["run_id"]
        history = records(self.db, case_id=result["case_id"])
        notes = [r for r in history if r.get("run_id") == run_id]
        targets = {run_id, *(r["id"] for r in notes)}
        reviews = [r for r in history if r.get("target_id") in targets]
        self.items[run_id] = {
            "result": result, "report": render(result), "refs": source_refs(result),
            "notes": notes, "reviews": reviews,
        }
        return self.items[run_id]

    def add_note(self, note):
        if (not isinstance(note, dict) or note.get("kind") != "note" or note.get("origin") != "human"
                or identity(note["run_id"]) not in self.items):
            raise ValueError("expected a manager note for a loaded run")
        item = self.items[note["run_id"]]
        record(self.db, note)
        history = records(self.db, kind="note", case_id=item["result"]["case_id"])
        item["notes"] = [row for row in history if row["run_id"] == note["run_id"]]
        return item["notes"]

    def page(self, token=None):
        root = Path(__file__).parent / "web"
        template = (root / "index.html").read_text(encoding="utf-8")
        data = json.dumps({"token": token, "items": list(self.items.values())},
                          allow_nan=False, ensure_ascii=False).replace("<", "\\u003c")
        return (template.replace("/*CSS*/", (root / "style.css").read_text(encoding="utf-8"))
                .replace("/*JS*/", (root / "desk.js").read_text(encoding="utf-8"))
                .replace("/*DATA*/", data))


def local_server(desk, port=0):
    token = secrets.token_urlsafe(32)
    lock = Lock()

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, content, mime="application/json"):
            payload = content.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(payload)

        def _host(self):
            return f"127.0.0.1:{self.server.server_port}"

        def do_GET(self):
            if self.headers.get("Host") != self._host() or self.path != "/":
                return self._send(404, "{}")
            with lock:
                page = desk.page(token)
            self._send(200, page, "text/html")

        def do_POST(self):
            if (self.headers.get("Host") != self._host()
                    or self.headers.get("Origin") != "http://" + self._host()
                    or self.headers.get("X-Tuna-Farm") != token):
                return self._send(403, "{}")
            actions = {"/analyze": desk.add, "/note": desk.add_note}
            if self.path not in actions:
                return self._send(404, "{}")
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 16 * 1024 * 1024:
                    return self._send(413, '{"error":"Expected a JSON file up to 16 MiB"}')
                data = load(self.rfile.read(length).decode("utf-8-sig"))
                with lock:
                    output = actions[self.path](data)
                    response = json.dumps(output, ensure_ascii=False, allow_nan=False)
                self._send(200, response)
            except (ValueError, KeyError, TypeError, AttributeError, OSError, sqlite3.Error,
                    ArithmeticError, RecursionError) as exc:
                self._send(400, json.dumps({"error": str(exc)}))

        def log_message(self, *args):
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def launch(args):
    desk = Desk(args.out, args.db or args.out / "desk.sqlite")
    for path in args.inputs:
        desk.add(load(path.read_text(encoding="utf-8-sig")))
    if args.export:
        save(args.export, desk.page())
        print(args.export)
        return 2 if any(i["result"]["checks_failed"] for i in desk.items.values()) else 0
    with local_server(desk, args.port) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        print(f"Tuna Farm ETF  {url}   (Ctrl+C to stop)", flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0
