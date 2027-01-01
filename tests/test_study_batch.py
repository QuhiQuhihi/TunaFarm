"""Exercise offline inspection and a temporary, loopback-only team desk."""
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from threading import Thread
from unittest.mock import MagicMock, patch

from tuna_farm import index_engine, lab_demo, lab_log, product_ideas, study_batch
from tuna_farm.development_workspace import study_form
from tuna_farm.openbb import make_server
from tuna_farm.workflow_workspace import WorkflowDesk


class StudyBatchTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.team = Path(root.name) / "private"
        self.folder = self.team / "study_inputs"
        self.folder.mkdir(parents=True)
        self.enterContext(patch.dict(os.environ))
        for key in ("TUNA_FARM_RESEARCH_MANAGER_KEY", "TUNA_FARM_OPENBB_KEY", "TUNA_FARM_RESEARCH_READER_KEY"):
            os.environ.pop(key, None)
        self.key = "temporary-manager-key-" * 2
        self.keyfile = self.team / "workspace-manager.key"
        self.sample = lab_demo.study("base", "합성 가설", "quality")
        self.sample["periods"] = self.sample["periods"][:6]
        self.sample["idea"]["as_of"] = lab_demo.close(6)
        self.sample["identity"] = {
            "peer_issuer": "가상 운용사", "benchmark_provider": "가상 지수사",
            "universe_provider": "가상 거래소", "universe_id": "stocks", "universe_kind": "equity"}
        rules = index_engine.generate(self.sample["idea"])
        self.sample["methods"] = [rules[9], rules[7]]
        self.job = {"idea_id": "idea-test", "version": 1, "experiment_id": "trial-01",
                    "source": self.write(self.sample)}

    def write(self, data):
        raw = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
        source = "study-" + hashlib.sha256(raw).hexdigest()
        (self.folder / (source + ".json")).write_bytes(raw)
        return source

    def test_preview_is_local_and_does_not_consume_credentials_or_write_records(self):
        historic = self.write({**self.sample, "idea": {**self.sample["idea"], "data_kind": "historical"}})
        with patch.object(study_batch, "HTTPConnection") as http, patch.object(study_batch, "_key") as key:
            report = study_batch.batch(self.team, [self.job, {**self.job, "experiment_id": "trial-02",
                                                              "source": historic}])
        http.assert_not_called()
        key.assert_not_called()
        self.assertEqual(report["status"], "ready")
        self.assertEqual([r["data_kind"] for r in report["results"]], ["synthetic", "historical"])
        self.assertEqual(list(self.team.iterdir()), [self.folder])

    def test_invalid_jobs_and_duplicates_never_connect(self):
        with patch.object(study_batch, "HTTPConnection") as http:
            for data in (None, [], {}, [None], [self.job, self.job.copy()]):
                result = study_batch.batch(self.team, data, save=True)
                self.assertEqual(result["status"], "blocked")
                self.assertTrue(all(r["status"] == "withheld" for r in result["results"]))
            for change in ({"version": 0}, {"version": True}, {"version": "1"}, {"version": 10**9},
                           {"idea_id": "bad/id"}, {"experiment_id": []}, {"experiment_id": "a" * 97},
                           {"source": "../file"}, {"source": "study-" + "A" * 64}, {"source": "study-" + "0" * 64},
                           {"source": None}, {"owner": "analyst"}, {"action": "freeze"}, {"save_record": True}):
                with self.subTest(change=change):
                    self.assertEqual(study_batch.batch(self.team, [{**self.job, **change}], save=True)["status"],
                                     "blocked")
            for flag in (1, "true", [True]):
                self.assertEqual(study_batch.batch(self.team, [self.job], save=flag)["status"], "blocked")
        http.assert_not_called()

    def test_rejects_changed_bytes_unsafe_paths_and_non_study_sources(self):
        for bad in (b"\x81", b'{"action":"freeze","action":"study","idea":{"data_kind":"synthetic"}}',
                    {**self.sample, "action": "forward"}, {**self.sample, "action": "freeze"},
                    {**self.sample, "identity": []}, {**self.sample, "periods": []},
                    {**self.sample, "periods": [{"stocks": {}}]}, {**self.sample, "operation": "freeze"},
                    {**self.sample, "idea": {"data_kind": "live"}}):
            with self.assertRaises(ValueError):
                study_batch.read_prepared(self.team, self.write(bad))
        source = self.job["source"]
        file = self.folder / (source + ".json")
        with patch.object(Path, "is_junction", lambda p: p == self.team), self.assertRaises(ValueError):
            study_batch.read_prepared(self.team, source)
        with patch.object(Path, "is_symlink", lambda p: p == file), self.assertRaises(ValueError):
            study_batch.read_prepared(self.team, source)
        git = self.team / ".git"
        git.mkdir()
        with self.assertRaises(ValueError):
            study_batch.read_prepared(self.team, source)
        git.rmdir()
        hardlink = self.team / "copy.json"
        hardlink.hardlink_to(file)
        with self.assertRaises(ValueError):
            study_batch.read_prepared(self.team, source)
        hardlink.unlink()
        file.write_bytes(file.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            study_batch.read_prepared(self.team, source)

    def server(self):
        desk = WorkflowDesk(None, self.team.parent / "pilot", self.team, history=self.team.parent / "empty")
        idea = product_ideas.submit(desk.idea_path, "proposer", {
            "title": "합성 전략", "investor_value": "분산", "reference": "타사 상품", "rule": "품질 상위",
            "counterargument": "거래 비용", "next_check": "가설 검증", "save_record": True})
        self.job["idea_id"] = idea["idea_id"]
        server = self.enterContext(make_server(desk, 0, keys={"analyst": self.key}, origin="http://localhost:3000"))
        worker = Thread(target=server.serve_forever, args=(.01,), daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        return server.server_port

    def test_study_form_registers_independent_trials_failures_and_exact_replays(self):
        port = self.server()
        self.keyfile.write_text(self.key + "\n", encoding="ascii")
        bad = {**self.job, "version": 2, "experiment_id": "bad-version"}
        failed = self.write({**self.sample, "methods": self.sample["methods"][1:]})
        design = self.write({**self.sample, "methods": []})
        jobs = [bad, self.job, {**self.job, "experiment_id": "design", "source": design},
                {**self.job, "experiment_id": "failed", "source": failed}]
        result = study_batch.batch(self.team, jobs, save=True, port=port)
        self.assertEqual(result["status"], "partial", result)
        self.assertEqual(result["summary"], {"registered": 3, "withheld": 1, "failed_studies": 2,
                                              "methods": {"scored": 1, "rejected": 0, "failed": 2}})
        self.assertEqual([r["status"] for r in result["results"]],
                         ["withheld", "completed", "design_failed", "failed"])
        self.assertEqual(result["results"][1]["methods"], 2)
        self.assertEqual(result["results"][1]["failed"], 1)
        self.assertEqual(result["results"][3]["scored"], 0)
        db = self.team / "development_lab.sqlite"
        before = lab_log.history(db, "synthetic")
        self.assertEqual({r["actor"] for r in before}, {"analyst"})
        self.assertNotIn("bad-version", {r["experiment_id"] for r in before})
        self.assertIn("idea-version-1", before[0]["idea"]["resource_refs"])
        self.assertIn("source-" + self.job["source"], before[0]["idea"]["resource_refs"])
        retry = study_batch.batch(self.team, jobs[1:], save=True, port=port)
        self.assertEqual(retry["status"], "completed")
        self.assertEqual(lab_log.history(db, "synthetic"), before)
        self.assertNotIn(self.key, json.dumps(result))
        self.assertFalse((self.team / "decisions.sqlite").exists())

    def test_duplicate_experiment_group_is_withheld_before_independent_job_is_registered(self):
        port = self.server()
        os.environ["TUNA_FARM_RESEARCH_MANAGER_KEY"] = self.key
        jobs = [self.job, {**self.job, "experiment_id": "other"}, {**self.job, "version": 2}]
        result = study_batch.batch(self.team, jobs, save=True, port=port)
        self.assertEqual([r["status"] for r in result["results"]], ["withheld", "completed", "withheld"])
        records = lab_log.history(self.team / "development_lab.sqlite", "synthetic")
        self.assertEqual({r["experiment_id"] for r in records}, {"other"})

    def test_invalid_explicit_credentials_do_not_fall_back(self):
        port = self.server()
        self.keyfile.write_text(self.key, encoding="ascii")
        os.environ["TUNA_FARM_RESEARCH_READER_KEY"] = "reader" * 8
        for key in ("", "other" * 8, "reader" * 8, self.key + "\n"):
            os.environ["TUNA_FARM_RESEARCH_MANAGER_KEY"] = key
            result = study_batch.batch(self.team, [self.job], save=True, port=port)
            self.assertEqual(result["status"], "blocked")
            if key:
                self.assertNotIn(key, json.dumps(result))
        self.assertFalse((self.team / "development_lab.sqlite").exists())

    def test_other_keys_ports_and_unrelated_servers_are_blocked_before_authentication(self):
        self.keyfile.write_text(self.key, encoding="ascii")
        with patch.object(study_batch, "HTTPConnection") as http:
            for port in (0, -1, True, 65536, "7798"):
                self.assertEqual(study_batch.batch(self.team, [self.job], save=True, port=port)["status"], "blocked")
            for other in ("TUNA_FARM_RESEARCH_READER_KEY", "TUNA_FARM_OPENBB_KEY"):
                with patch.dict(os.environ, {other: self.key}):
                    self.assertEqual(study_batch.batch(self.team, [self.job], save=True)["status"], "blocked")
            http.assert_not_called()
            http.return_value.getresponse.return_value.status = 307
            self.assertEqual(study_batch.batch(self.team, [self.job], save=True)["status"], "blocked")
            http.return_value.request.assert_called_once_with("OPTIONS", "/" + study_form()["endpoint"])

    def test_scope_required_and_only_explicit_study_fields_sent_to_loopback(self):
        os.environ["TUNA_FARM_RESEARCH_MANAGER_KEY"] = self.key
        with patch.object(study_batch, "HTTPConnection") as http:
            conn = http.return_value
            preflight = MagicMock(status=204)
            preflight.getheader.return_value = "workflow"
            scope = MagicMock(status=200)
            scope.getheader.return_value = "application/json"
            scope.read.return_value = b'{"scope":"public"}'
            conn.getresponse.side_effect = [preflight, scope]
            self.assertEqual(study_batch.batch(self.team, [self.job], save=True)["status"], "blocked")
            self.assertEqual(conn.request.call_count, 2)
            self.assertEqual(conn.request.call_args_list[0].args, ("OPTIONS", "/" + study_form()["endpoint"]))
            scope.read.return_value = b'{"scope":"workspace"}'
            response = MagicMock(status=200)
            response.getheader.return_value = "application/json"
            for reply in ({"experiment_id": "other", "status": "completed"},
                          {"experiment_id": "trial-01", "status": "freeze"},
                          {"experiment_id": "trial-01", "status": "completed", "scored": -1}):
                conn.getresponse.side_effect = [preflight, scope, response]
                response.read.return_value = json.dumps({**reply, "message": self.key}).encode()
                result = study_batch.batch(self.team, [self.job], save=True)
                self.assertEqual(result["status"], "blocked")
                self.assertNotIn(self.key, json.dumps(result))
            self.assertTrue(all(c.args == ("127.0.0.1", 7798) for c in http.call_args_list))
            self.assertEqual(conn.request.call_args.args, ("POST", "/" + study_form()["endpoint"]))
            self.assertEqual(json.loads(conn.request.call_args.kwargs["body"]),
                             {**self.job, "version": "1", "save_record": True})
