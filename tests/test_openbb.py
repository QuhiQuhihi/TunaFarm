"""Exercise the actual Workspace discovery, form and journal routes on loopback."""
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from tuna_farm.journal import record, records
from tuna_farm.openbb import Connector, make_server, manager_keys
from tuna_farm.report import render_case
from tuna_farm.workspace import Desk, load

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
ORIGIN = "http://localhost:3000"
KEYS = {"pm1": "a" * 32, "pm2": "b" * 32}
JOURNAL = "/tuna-farm/journal?fund_id=KR-A100"
NOTE = {"run_id": "demo-active-v1", "source_refs": ["active-attribution-v1"],
        "finding": "잔차가 남았다.", "hypothesis": "비용 영향 가능성", "counterargument": "평가 시각 차이",
        "next_check": "비용과 종가 대사", "save_note": True}
R1 = {"run_id": "demo-active-v1", "session_id": "desk-review", "turn_id": "t1",
      "evidence_id": "e1", "save_note": True}


def fixture(name):
    return load((EXAMPLES / f"{name}.json").read_text(encoding="utf-8"))


class BackendTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.inbox = self.root / "sessions"
        (self.inbox / "pm1").mkdir(parents=True)
        copyfile(EXAMPLES / "trading-r1/desk-review.jsonl", self.inbox / "pm1/desk-review.jsonl")
        self.db = self.root / "desk.sqlite"
        self.desk = Desk(self.root, self.db)
        for name in ("passive", "active"):
            self.desk.add(fixture(name))
        self.connector = Connector(self.desk, self.inbox)
        self.server = make_server(self.connector, 0, keys=KEYS, origin=ORIGIN)
        thread = Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, route, *, data=None, status=200, user="pm1", headers=None, method=None):
        actual = {"Origin": ORIGIN, "Content-Type": "application/json", **(headers or {})}
        if user:
            actual["X-API-KEY"] = KEYS[user]
        if data is not None and not isinstance(data, bytes):
            data = json.dumps(data).encode()
        with closing(HTTPConnection(*self.server.server_address, timeout=5)) as client:
            client.request(method or ("POST" if data else "GET"), route, data, actual)
            response = client.getresponse()
            body = response.read()
            content = (body.decode() if response.headers.get_content_type() == "text/html"
                       else json.loads(body or b"null"))
            self.assertEqual(response.status, status, content)
            if status != 403:
                self.assertEqual(response.getheader("Access-Control-Allow-Origin"), ORIGIN)
            return content

    def test_workspace_discovery_and_every_route(self):
        definitions = self.request("/widgets.json")
        self.assertEqual(self.request("/agents.json"), {})
        app, = self.request("/apps.json")
        self.assertEqual(len(app["tabs"]), 4)
        self.assertEqual(len(definitions), 10)
        for widget in definitions.values():
            self.assertTrue(widget["disableRetrievalForCopilot"])
            for fund in ("KR-A100", "KR-P100"):
                table = self.request(f"/{widget['endpoint']}?fund_id={fund}")
                self.assertIsInstance(table, list)
        params = definitions["tuna_farm_journal"]["params"]
        form, = [param for param in params if param["type"] == "form"]
        fields = {param["paramName"]: param for param in form["inputParams"]}
        self.assertTrue(fields["source_refs"]["multiSelect"])
        self.assertEqual({s["value"] for s in fields["run_id"]["options"]},
                         {"demo-active-v1", "demo-passive-v1"})
        self.assertIsNone(fields["run_id"]["value"])
        self.assertTrue(self.request("/" + form["endpoint"], data=NOTE)["added"])
        note, = self.request(JOURNAL)
        self.assertEqual(set(note), {c["field"] for c in definitions["tuna_farm_journal"]["data"]["table"]["columnsDefs"]})
        self.assertEqual((note["owner"], note["review"], note["origin"]), ("pm1", "검토 대기", "매니저"))
        self.assertEqual(self.request("/tuna-farm/journal?fund_id=KR-P100"), [])

    def test_session_import_and_review(self):
        item = self.request("/tuna-farm/notes", data=R1)
        self.assertTrue(item["added"])
        self.assertFalse(self.request("/tuna-farm/notes", data=R1)["added"])
        self.request("/tuna-farm/notes", data=R1, user="pm2", status=400)
        self.request("/tuna-farm/notes", data={**R1, "evidence_id": ""}, status=400)
        note, = self.request(JOURNAL, user="pm2")
        self.assertEqual(note["trading_r1"], "desk-review / t1 / e1")
        self.assertEqual(note["origin"], "Trading-R1")
        record(self.db, {"kind": "review", "id": "check1", "target_id": item["id"],
                         "owner": "pm2", "comment": "확인 필요", "outcome": "unresolved"})
        self.assertIn("미해결 · pm2", self.request(JOURNAL)[0]["review"])
        rows = records(self.db, fund_id="KR-A100")
        self.assertNotIn("expression", json.dumps(rows))
        self.assertNotIn("user.message", json.dumps(rows))
        self.assertEqual(len(rows), 3)
        result = self.desk.items[R1["run_id"]]["result"]
        report = render_case(rows, [], {result["run_id"]: result})
        self.assertIn("Trading-R1 메모", report)
        self.assertIn("desk-review / t1", report)

    def test_finos_html_and_fund_bound_write(self):
        # Swap only the fixture's definitions, exactly as the CLI does in FINOS mode.
        backend = Connector(self.desk, self.inbox, finos=True)
        self.connector.definitions = backend.definitions
        self.connector.columns = backend.columns
        for widget in self.request("/widgets.json").values():
            self.assertEqual(widget["type"], "html")
            self.assertNotIn("data", widget)
            url = "/" + widget["endpoint"] + "?fund_id=KR-A100&theme=light"
            self.request(url, method="OPTIONS", user=None, status=204)
            html = self.request(url)
            self.assertIn("tuna-farm-finos light", html)
            self.assertNotIn("<script", html)
        form = backend.definitions["tuna_farm_journal"]["params"][-1]
        self.assertEqual(form["endpoint"], "tuna-farm/notes/{fund_id}")
        self.request("/tuna-farm/notes/KR-P100", data=R1, status=400)
        self.request("/tuna-farm/notes/KR-A100", data={**R1, "fund_id": "KR-P100"}, status=400)
        self.assertTrue(self.request("/tuna-farm/notes/KR-A100", data=R1)["added"])
        html = self.request("/finos/journal?fund_id=KR-A100")
        self.assertIn("desk-review / t1 / e1", html)
        self.assertNotIn("desk-review / t1", self.request("/finos/journal?fund_id=KR-P100"))

    def test_repeated_concurrent_submit_and_manager_filter(self):
        with ThreadPoolExecutor(max_workers=3) as pool:
            replies = list(pool.map(lambda _: self.request("/tuna-farm/notes", data=NOTE), range(3)))
        self.assertEqual(sum(reply["added"] for reply in replies), 1)
        self.request("/tuna-farm/notes", data=NOTE, user="pm2")
        self.assertEqual([n["owner"] for n in self.request(JOURNAL)], ["pm2", "pm1"])
        self.assertEqual(len(self.request(JOURNAL + "&owner=pm2")), 1)
        self.assertEqual(self.request(JOURNAL + "&owner=pm3"), [])

    def test_timeline_survives_restart_without_unrelated_data_kinds(self):
        self.request("/tuna-farm/notes", data=NOTE)
        for kind in ("synthetic", "historical", "live"):
            data = fixture("active")
            data.update(case_id="other-" + kind, run_id="run-" + kind)
            data["context"]["data_kind"] = kind
            separate = Desk(self.root, self.db)
            separate.add(data)
            backend = Connector(separate)
            backend.submit("pm2", {**NOTE, "run_id": data["run_id"]})
        another = Desk(self.root, self.db)
        another.add(fixture("active"))
        rows = Connector(another).get("/tuna-farm/journal", {"fund_id": "KR-A100"})
        self.assertEqual([r["run_id"] for r in rows], ["run-synthetic", NOTE["run_id"]])
        self.assertEqual(len(self.request(JOURNAL + "&run_id=run-synthetic")), 1)
        self.assertEqual(len(records(self.db, fund_id="KR-A100", kind="note", owner="pm2")), 3)
        self.desk.add(data)
        with self.assertRaises(ValueError):
            Connector(self.desk)

    def test_fail_closed_writes(self):
        for invalid in ({"owner": "pm2"}, {"fund_id": "KR-P100"}, {"run_id": "bad"},
                        {"source_refs": ["missing"]}, {"source_refs": []}, {"next_check": " "},
                        {"save_note": False}, {"finding": "x" * 4097}, {"kind": "review"}):
            self.request("/tuna-farm/notes", data={**NOTE, **invalid}, status=400)
        for invalid in ({"session_id": "../desk-review"}, {"run_id": "demo-passive-v1"},
                        {"turn_id": "t2"}, {"finding": "extra"}, {"source_refs": ["fake"]}):
            self.request("/tuna-farm/notes", data={**R1, **invalid}, status=400)
        self.request("/tuna-farm/notes", data=b'{"a":1,"a":2}', status=400)
        self.request("/tuna-farm/notes", data=NOTE, headers={"Content-Type": "text/plain"}, status=415)
        self.request("/tuna-farm/notes", data=R1, user=None, status=401)
        self.assertEqual(records(self.db, kind="note"), [])

    def test_reject_oversized_upload_with_or_without_body(self):
        route = "/tuna-farm/notes"
        limit = 128 * 1024
        self.request(route, method="POST", headers={"Content-Length": str(limit + 1)}, status=413)
        self.request(route, data=b"x" * 140000, status=413)
        self.assertEqual(records(self.db, kind="note"), [])

    def test_access_and_preflight(self):
        with self.assertRaises(OSError), make_server(
                self.connector, self.server.server_port, keys=KEYS, origin=ORIGIN):
            self.fail("A second connector took the same port")
        self.request("/tuna-farm/notes", user=None, method="OPTIONS", status=204)
        self.request("/tuna-farm/not-a-route", user=None, method="OPTIONS", status=404)
        for widget in self.connector.definitions.values():
            self.request("/" + widget["endpoint"], user=None, method="OPTIONS", status=204,
                         headers={"Host": f"host.docker.internal:{self.server.server_port}"})
        self.request("/apps.json", user=None, status=401)
        self.request("/widgets.json", user=None, headers={"X-API-KEY": "wrong"}, status=401)
        self.request(JOURNAL, headers={"Origin": "https://unrelated.example"}, status=403)
        self.request(JOURNAL, headers={"Host": "unrelated.example"}, status=403)
        self.request(JOURNAL + "&fund_id=KR-P100", status=400)
        self.request("/tuna-farm/journal?fund_id=unloaded", status=400)
        self.request("/tuna-farm/holdings?fund_id=KR-A100&run_id=demo-passive-v1", status=400)
        self.request("/tuna-farm/unknown", status=404)
        with self.assertRaises(ValueError):
            make_server(self.connector, 0, keys={}, origin=ORIGIN)
        for value in ("{}", "[]", '{"a":"short"}', json.dumps({"a": "x" * 32, "b": "x" * 32})):
            with patch.dict("os.environ", {"TUNA_FARM_OPENBB_KEYS": value}), self.assertRaises(ValueError):
                manager_keys()
        with patch.dict("os.environ", {"TUNA_FARM_OPENBB_KEYS": json.dumps(KEYS)}):
            self.assertEqual(manager_keys(), KEYS)
