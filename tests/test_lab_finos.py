"""Real FINOS discovery, forms, isolation and journal paths on an ephemeral loopback port."""
import json
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from tuna_farm import lab_demo
from tuna_farm.lab import execute, research
from tuna_farm.lab_log import history
from tuna_farm.lab_widgets import SLUGS
from tuna_farm.openbb import Connector, make_server
from tuna_farm.workspace import Desk, load

ORIGIN = "http://localhost:3000"
KIND = "synthetic"
OWNER = "demo-manager"
WELCOME = {"confirm": True, "experiment_id": "size1", "idea_id": "family", "signal": "quality",
           "title": "<script>not code</script>", "aum": "1,000,000,000", "hypothesis": "test",
           "counterargument": "다른 설명", "next_check": "검토"}
MID = "quality-6-equal-c30-b0-r1-a0"


class FinosLabTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.db = Path(tmp) / "local.sqlite"
        self.desk = Desk(Path(tmp), self.db)
        case = Path(__file__).parents[1] / "examples/active.json"
        self.desk.add(load(case.read_text(encoding="utf-8")))
        self.backend = Connector(self.desk, demo=True, finos=True)
        self.start(self.backend, {})

    def start(self, connector, keys):
        self.server = self.enterContext(make_server(connector, 0, keys=keys, origin=ORIGIN))
        thread = Thread(target=self.server.serve_forever, args=(.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def request(self, path, data=None, code=200, key=None):
        with closing(HTTPConnection(*self.server.server_address, timeout=6)) as conn:
            headers = {"Origin": ORIGIN, "Content-Type": "application/json"}
            if key:
                headers["X-API-KEY"] = key
            conn.request("POST" if data else "GET", path, json.dumps(data).encode() if data else None, headers)
            response = conn.getresponse()
            body = response.read().decode()
            self.assertEqual(response.status, code, body[:200])
            if response.headers.get_content_type() == "text/html":
                self.assertNotIn("<script", body)
                return body
            return json.loads(body)

    def test_forms_and_all_views(self):
        widgets = self.request("/widgets.json")
        app, = self.request("/apps.json")
        self.assertEqual(app["name"], "Tuna Farm ETF")
        self.assertEqual(self.request("/"), {"name": app["name"], "demo": True, "finos": True})
        self.assertEqual(len(widgets), 16)
        for widget in widgets.values():
            self.assertEqual(widget["category"], app["name"])
            self.assertEqual(widget["source"], ["Tuna Farm"])
        self.assertEqual(len(app["tabs"]), 7)
        for slug in SLUGS:
            self.assertNotIn("tuna_farm_lab_"+slug, app["groups"][0]["widgetIds"])
            self.assertIn("일치하는 실험이 없습니다", self.request("/finos/lab/"+slug))
        idea = "/tuna-farm/research/ideas"
        self.request(idea, WELCOME | {"owner": "someone"}, 400)
        reply = self.request(idea, WELCOME)
        self.assertEqual((reply["methods"], reply["rejected"], reply["failed"]), (27, 3, 1))
        self.assertIn("&lt;script&gt;", self.request("/finos/lab/ideas"))
        self.assertIn("최소 관측 수", self.request("/finos/lab/robustness?status=failed"))
        self.assertIn("완전투자 불가", self.request("/finos/lab/trials?status=failed"))
        self.assertNotIn("완전투자 불가", self.request("/finos/lab/trials?status=rejected"))
        self.request("/finos/lab/trials?status=wrong", code=400)
        self.request("/tuna-farm/research/trials", {"experiment_id": "size1", "confirm": True, "reason": "x"}, 400)
        form = {"experiment_id": "size1", "confirm": True}
        decision = {**form, "action": "freeze", "method_id": MID, "reason": "검증 가설 고정"}
        self.request("/tuna-farm/research/methods", decision)
        for action in ("oos", "forward", "assess"):
            self.request("/tuna-farm/research/forward", {**form, "action": action, "count": "35"})
        for slug, content in (("methods", "유동성 한계 규모"), ("robustness", "고정 당시"),
                              ("trials", "출시 검토"), ("launch", "시점 보류"), ("forward", "모의 운용 − 학습")):
            self.assertIn(content, self.request("/finos/lab/" + slug))
        self.request("/tuna-farm/research/methods", decision | {"action": "retire", "reason": "근거 약화"})
        self.assertIn("검증 중단", self.request("/finos/lab/trials?status=rejected"))
        self.assertIn("후보가 없습니다", self.request("/finos/lab/launch"))
        self.assertIn("미사용", self.request("/finos/lab/forward"))
        self.assertIn("검증 중단", self.request("/finos/lab/forward"))
        self.assertEqual(research(self.db, KIND)["size1"]["metrics"]["unique_scored"], 26)

    def test_authorized_inputs_and_independent_review(self):
        path = self.db.parent / "approved.json"
        data = lab_demo.study("source", "x", "quality")
        path.write_text(json.dumps(data), encoding="utf-8")
        c = Connector(self.desk, finos=True, lab_sources=[path])
        self.start(c, {"alice": "a"*32, "bob": "b"*32})
        idea = "/tuna-farm/research/ideas"
        self.request(idea, WELCOME, 401)
        self.request(idea, WELCOME | {"source": "../unknown"}, 400, "a"*32)
        self.request(idea, WELCOME | {"source": "approved"}, 200, "a"*32)
        self.request("/tuna-farm/research/forward", {"confirm": True}, 400, "a"*32)
        form = {"experiment_id": "size1", "confirm": True, "reason": "기준 확인", "limits_ref": "other"}
        self.request("/tuna-farm/research/trials", form, 400, "b"*32)
        form["limits_ref"] = data["idea"]["limits_ref"]
        self.request("/tuna-farm/research/trials", form, 200, "b"*32)
        self.assertEqual(history(self.db, KIND)[-1]["actor"], "bob")
        self.assertEqual(history(self.db, "live"), [])

    def test_reused_holdout_and_numeric_parameter_identity(self):
        def run(request):
            return execute(self.db, KIND, OWNER, request)

        for index, aum in enumerate((10**9, 2e9)):
            exp = f"test{index}"
            run(lab_demo.study(exp, "quality", "quality", aum, idea_id="q"))
            if index == 1:
                with self.assertRaises(ValueError):
                    run({"action": "freeze", "experiment_id": exp, "method_id": MID, "reason": "over max days"})
            run({"action": "freeze", "experiment_id": exp, "method_id": "quality-9-equal-c30-b0-r1-a0",
                 "reason": "test"})
            run(lab_demo.sample_step(exp, "oos", lab_demo.TRAIN, lab_demo.OOS))
        run({"action": "recalculate", "experiment_id": exp, "reason": "새 비교군"})
        one, two = research(self.db, KIND).values()
        self.assertEqual(two["oos"]["reused"], ["test0"])
        self.assertEqual(one["freeze"]["metrics"]["n_trials"], 26)
        self.assertEqual(two["recalculated"]["metrics"]["n_trials"], 28)
        self.assertEqual(two["metrics"]["attempted"], 54)
        self.assertEqual(two["metrics"]["failed"], 3)
        self.assertTrue(one["methods"][MID]["alternatives"])
        self.assertAlmostEqual(one["methods"][MID]["capacity_aum"], two["methods"][MID]["capacity_aum"])
        self.assertIn("기존 검증 기간과 중복", self.request("/finos/lab/forward"))
