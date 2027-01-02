"""Run with the extension installed in its own virtual environment."""

import json
import os
import secrets
import socket
import sys
import unittest
from functools import cached_property
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]


class ExtensionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path(cls.enterClassContext(TemporaryDirectory()))
        cls.enterClassContext(
            patch.dict(
                os.environ,
                {
                    "HOME": str(folder),
                    "USERPROFILE": str(folder),
                    "OPENBB_CONFIG": "",
                    "OPENBB_ENV_FILE": "",
                    "TUNA_FARM_RESEARCH_READER_KEY": "",
                    "TUNA_FARM_OPENBB_KEY": "",
                    "TUNA_FARM_FUNDS_KEY": "",
                    "TUNA_FARM_REBALANCE_KEY": "",
                    "PYTHON_DOTENV_DISABLED": "1",
                    "PATH": str(Path(sys.executable).parent)
                    + os.pathsep
                    + os.environ["PATH"],
                },
            )
        )
        original = socket.socket.connect

        def loopback(sock, address):
            if address[0] != "127.0.0.1":
                raise AssertionError("Unexpected external network request")
            return original(sock, address)

        cls.enterClassContext(patch.object(socket.socket, "connect", loopback))
        sys.path.insert(0, str(ROOT / "src"))
        cls.addClassCleanup(sys.path.remove, str(ROOT / "src"))
        from openbb import obb

        from tuna_farm.openbb import Connector
        from tuna_farm.workspace import Desk, load

        cls.obb = obb
        obb.user.preferences.metadata = False
        output = folder / "reports"
        desk = Desk(output, output / "journal.sqlite")
        for stem in ("active", "passive"):
            desk.add(
                load((ROOT / "examples" / f"{stem}.json").read_text(encoding="utf-8"))
            )
        demo = Connector(desk, ROOT / "examples" / "trading-r1", demo=True)

        def history_view(route, params):
            return {
                "audit_id": "test-audit",
                "snapshot_id": "test-snapshot",
                "data_kind": "historical",
                "route": route,
                "params": params,
                "warnings": ["coverage incomplete"],
                "rows": [{"ratio": None}],
            }

        def fund_view(route, params):
            result = {
                "data_kind": "historical",
                "run_id": "test-run",
                "route": route,
                "params": params,
            }
            if route == "/tuna-farm/funds/summary":
                result["funds"] = [{"fund_id": "0155M0"}, {"fund_id": "0087F0"}]
            elif route == "/tuna-farm/funds/positions":
                result.update(fund_id="0087F0", positions=None)
            elif route == "/tuna-farm/funds/nav":
                result.update(
                    fund_id="0155M0", nav=[{"date": "2026-04-30", "nav": 101}]
                )
            else:
                raise LookupError
            return result

        cls.history_view = SimpleNamespace(demo=False, columns={}, get=history_view)
        cls.funds_view = SimpleNamespace(demo=False, columns={}, get=fund_view)
        cls.key = secrets.token_hex(24)
        cls.fund_key = secrets.token_hex(24)
        cls.reader_key = secrets.token_hex(24)
        cls.demo_connector = demo
        cls.private_connector = Connector(desk)

    def _serve(self, connector, key=None, *, reader_key=None):
        from tuna_farm.openbb import make_server

        keys = {"analyst": key} if key else {}
        server = self.enterContext(
            make_server(
                connector,
                0,
                keys=keys,
                origin="http://127.0.0.1",
                reader_key=reader_key,
            )
        )
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return server.server_port

    @cached_property
    def demo(self):
        return self._serve(self.demo_connector)

    @cached_property
    def private(self):
        return self._serve(self.private_connector, self.key)

    @cached_property
    def history(self):
        return self._serve(self.history_view, self.key)

    @cached_property
    def funds(self):
        return self._serve(self.funds_view, self.fund_key)

    def test_research_reads_all_eight_views_on_one_local_server(self):
        from tuna_farm.history import register
        from tuna_farm.research_desk import ResearchDesk

        with patch.object(sys, "path", [str(ROOT / "tests"), *sys.path]):
            from history_fixture import create_snapshot
            from test_research_sources import ResearchFixture

        fixture = ResearchFixture()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        root = fixture.home.parent
        market = root / "market-release"
        create_snapshot(root / "prices.sqlite")
        register(root / "prices.sqlite", market)
        desk = ResearchDesk(fixture.sources, fixture.path.parent, history=market)
        port = self._serve(desk, self.key, reader_key=self.reader_key)
        ticker = fixture.sources.tickers[0]

        def connect(host, requested_port, *, timeout):
            self.assertEqual((host, requested_port), ("127.0.0.1", 7798))
            return HTTPConnection(host, port, timeout=timeout)

        client = self.obb.tuna_farm
        with (
            patch.dict(os.environ, {"TUNA_FARM_RESEARCH_READER_KEY": self.reader_key}),
            patch(
                "openbb_tuna_farm.router.HTTPConnection", side_effect=connect
            ) as conn,
            patch.object(desk, "get", wraps=desk.get) as get,
        ):
            quality = client.history_quality()
            audit = quality.results["audit_id"]
            summary = client.fund_summary()
            run = summary.results["run_id"]
            reads = {
                "history/quality": quality,
                "history/market": client.history_market(audit_id=audit),
                "history/security": client.history_security("1", audit_id=audit),
                "funds/summary": summary,
                "funds/positions": client.fund_positions(ticker, run_id=run),
                "funds/nav": client.fund_nav(ticker, run_id=run),
                "rebalance/evidence": client.rebalance_evidence(ticker),
                "rebalance/stage": client.rebalance_stage(ticker),
            }
        self.assertEqual(conn.call_count, len(reads))
        self.assertCountEqual(
            [call.args[0] for call in get.call_args_list],
            ["/tuna-farm/" + route for route in reads],
        )
        for answer in reads.values():
            self.assertNotIn(self.reader_key, answer.model_dump_json())
        self.assertEqual(reads["rebalance/stage"].results["stage"], "forecast")
        self.assertEqual(reads["rebalance/stage"].results["data_kind"], "synthetic")
        self.assertEqual(reads["rebalance/evidence"].results, fixture.public[ticker])
        self.assertEqual(reads["funds/nav"].results["run_id"], run)
        self.assertEqual(reads["history/market"].results["audit_id"], audit)

    def test_research_and_legacy_credentials_do_not_cross(self):
        from openbb_tuna_farm import draft

        client = self.obb.tuna_farm
        legacy = {
            "TUNA_FARM_OPENBB_KEY": self.key,
            "TUNA_FARM_FUNDS_KEY": self.fund_key,
            "TUNA_FARM_REBALANCE_KEY": secrets.token_hex(24),
        }
        with patch("openbb_tuna_farm.router.HTTPConnection") as conn:
            with patch.dict(os.environ, legacy):
                for command, args in (
                    (client.history_quality, ()),
                    (client.fund_summary, ()),
                    (client.rebalance_evidence, ("0155M0",)),
                ):
                    with self.assertRaisesRegex(
                        Exception, "TUNA_FARM_RESEARCH_READER_KEY"
                    ):
                        command(*args)
                with (
                    patch.dict(os.environ, {"TUNA_FARM_RESEARCH_READER_KEY": self.key}),
                    self.assertRaisesRegex(Exception, "separate Research reader key"),
                ):
                    client.fund_summary()
            with patch.dict(
                os.environ, {"TUNA_FARM_RESEARCH_READER_KEY": self.reader_key}
            ):
                for command, args, port, expected in (
                    (client.history_quality, (), 7793, "TUNA_FARM_OPENBB_KEY"),
                    (client.fund_summary, (), 7794, "TUNA_FARM_FUNDS_KEY"),
                    (
                        client.rebalance_stage,
                        ("0155M0",),
                        7796,
                        "TUNA_FARM_REBALANCE_KEY",
                    ),
                    (client.fund_summary, (), 7793, "Wrong connector port"),
                    (client.history_market, (), 7789, "Wrong connector port"),
                    (
                        client.table,
                        ("KR-A100", "rebalance"),
                        7798,
                        "Research accepts only",
                    ),
                    (client.journal, ("KR-A100",), 7798, "Research accepts only"),
                ):
                    with self.assertRaisesRegex(Exception, expected):
                        command(*args, port=port)
                with (
                    draft(fund_id="KR-A100", run_id="demo-active-v1", finding="local"),
                    self.assertRaisesRegex(Exception, "Research accepts only"),
                ):
                    client.submit(port=7798)
            conn.assert_not_called()

    def test_research_authentication_error_never_retries_another_connector(self):
        with (
            patch.dict(
                os.environ,
                {
                    "TUNA_FARM_RESEARCH_READER_KEY": self.reader_key,
                    "TUNA_FARM_FUNDS_KEY": self.fund_key,
                },
            ),
            patch("openbb_tuna_farm.router.HTTPConnection") as conn,
        ):
            conn.return_value.getresponse.return_value.status = 401
            with self.assertRaisesRegex(Exception, "401") as error:
                self.obb.tuna_farm.fund_summary()
            self.assertNotIn(self.reader_key, str(error.exception))
            conn.assert_called_once_with("127.0.0.1", 7798, timeout=10)
            request = conn.return_value.request
            request.assert_called_once_with(
                "GET",
                "/tuna-farm/funds/summary",
                body=None,
                headers={"Accept": "application/json", "X-API-KEY": self.reader_key},
            )
            conn.return_value.close.assert_called_once()

    def test_explicit_legacy_ports_keep_their_own_keys(self):
        ports = {7789: self.private, 7793: self.history, 7794: self.funds}

        def connect(host, requested_port, *, timeout):
            self.assertEqual(host, "127.0.0.1")
            return HTTPConnection(host, ports[requested_port], timeout=timeout)

        client = self.obb.tuna_farm
        with (
            patch.dict(
                os.environ,
                {
                    "TUNA_FARM_RESEARCH_READER_KEY": self.reader_key,
                    "TUNA_FARM_OPENBB_KEY": self.key,
                    "TUNA_FARM_FUNDS_KEY": self.fund_key,
                },
            ),
            patch("openbb_tuna_farm.router.HTTPConnection", side_effect=connect),
        ):
            self.assertTrue(client.table("KR-P100").results)
            self.assertEqual(
                client.history_quality(port=7793).results["audit_id"], "test-audit"
            )
            self.assertEqual(
                client.fund_summary(port=7794).results["run_id"], "test-run"
            )

    def test_native_tables_and_filters(self):
        self.assertTrue(self.obb.system.logging_suppress)
        self.assertFalse(self.obb.system.allow_on_command_output)
        for view in (
            "summary",
            "holdings",
            "sectors",
            "performance",
            "attribution",
            "etf",
            "rebalance",
            "market",
            "execution",
        ):
            with self.subTest(view=view):
                result = self.obb.tuna_farm.table("KR-P100", view=view, port=self.demo)
                self.assertTrue(result.results)
        self.assertEqual(
            self.obb.tuna_farm.journal(
                "KR-A100", owner="unknown", port=self.demo
            ).results,
            [],
        )

    def test_draft_context_and_key(self):
        from openbb_tuna_farm import draft

        with self.assertRaisesRegex(Exception, "401"):
            self.obb.tuna_farm.table("KR-A100", port=self.private)
        marker = "가상 분석 " + secrets.token_hex(12)
        with patch.dict(os.environ, {"TUNA_FARM_OPENBB_KEY": self.key}):
            with draft(
                fund_id="KR-A100",
                run_id="demo-active-v1",
                source_refs=["active-attribution-v1"],
                finding=marker,
                hypothesis="가설",
                counterargument="반론",
                next_check="추가 점검",
            ):
                receipt = self.obb.tuna_farm.submit(port=self.private)
                self.assertTrue(receipt.results["added"])
                self.assertFalse(
                    self.obb.tuna_farm.submit(port=self.private).results["added"]
                )
            with self.assertRaisesRegex(Exception, "draft"):
                self.obb.tuna_farm.submit(port=self.private)
            output = json.dumps(receipt.model_dump(), ensure_ascii=False, default=str)
            self.assertNotIn(marker, output)
            self.assertNotIn(self.key, output)
            notes = self.obb.tuna_farm.journal(
                "KR-A100", owner="analyst", port=self.private
            ).results
            self.assertEqual([n["finding"] for n in notes], [marker])

    def test_historical_views_and_pinned_release(self):
        client = self.obb.tuna_farm
        with patch.dict(os.environ, {"TUNA_FARM_OPENBB_KEY": self.key}):
            quality = client.history_quality(
                issue="stock_cash", page=2, port=self.history
            )
            audit_id = quality.results["audit_id"]
            self.assertEqual(quality.results["route"], "/tuna-farm/history/quality")
            self.assertEqual(
                quality.results["params"], {"issue": "stock_cash", "page": "2"}
            )
            market = client.history_market(
                market="US",
                date="2026-04-30",
                filter="high",
                search="A&B 한글",
                page=3,
                audit_id=audit_id,
                port=self.history,
            )
            self.assertEqual(market.results["route"], "/tuna-farm/history/market")
            self.assertEqual(
                market.results["params"],
                {
                    "market": "US",
                    "date": "2026-04-30",
                    "filter": "high",
                    "search": "A&B 한글",
                    "page": "3",
                    "audit_id": audit_id,
                },
            )
            security = client.history_security(
                "000001.XKRX", date="2026-04-30", audit_id=audit_id, port=self.history
            )
            self.assertEqual(security.results["route"], "/tuna-farm/history/security")
            self.assertEqual(
                security.results["params"],
                {"listing": "000001.XKRX", "date": "2026-04-30", "audit_id": audit_id},
            )
            for response in (quality, market, security):
                self.assertEqual(response.results["snapshot_id"], "test-snapshot")
                self.assertIsNone(response.results["rows"][0]["ratio"])
                self.assertEqual(response.results["warnings"], ["coverage incomplete"])
                self.assertNotIn(self.key, response.model_dump_json())

    def test_history_authentication_and_release_mismatch(self):
        quality = self.obb.tuna_farm.history_quality
        with self.assertRaisesRegex(Exception, "TUNA_FARM_OPENBB_KEY"):
            quality(port=self.history)
        with (
            patch.dict(os.environ, {"TUNA_FARM_OPENBB_KEY": secrets.token_hex(24)}),
            self.assertRaisesRegex(Exception, "401"),
        ):
            quality(port=self.history)
        with (
            patch.dict(os.environ, {"TUNA_FARM_OPENBB_KEY": self.key}),
            self.assertRaisesRegex(Exception, "Unexpected historical release"),
        ):
            quality(audit_id="another-audit", port=self.history)

    def test_fund_monitor_views_and_pinned_run(self):
        client = self.obb.tuna_farm
        with patch.dict(
            os.environ,
            {"TUNA_FARM_FUNDS_KEY": self.fund_key, "TUNA_FARM_OPENBB_KEY": self.key},
        ):
            summary = client.fund_summary(port=self.funds)
            self.assertEqual(summary.results["params"], {})
            self.assertEqual(len(summary.results["funds"]), 2)
            run = summary.results["run_id"]
            self.assertEqual(
                client.fund_summary(port=self.funds, run_id=run).results["params"],
                {"run_id": run},
            )
            positions = client.fund_positions("0087F0", run_id=run, port=self.funds)
            self.assertIsNone(positions.results["positions"])
            nav = client.fund_nav("0155M0", run_id=run, port=self.funds)
            self.assertEqual(nav.results["nav"][0]["nav"], 101)
            for response in (positions, nav):
                self.assertEqual(
                    response.results["params"],
                    {"fund_id": response.results["fund_id"], "run_id": run},
                )
                self.assertNotIn(self.key, response.model_dump_json())
                self.assertNotIn(self.fund_key, response.model_dump_json())
            self.assertTrue(client.history_quality(port=self.history).results)

    def test_fund_key_isolation_and_response_mismatch(self):
        client = self.obb.tuna_farm
        with (
            patch.dict(os.environ, {"TUNA_FARM_OPENBB_KEY": self.fund_key}),
            self.assertRaisesRegex(Exception, "TUNA_FARM_FUNDS_KEY"),
        ):
            client.fund_summary(port=self.funds)
        with (
            patch.dict(os.environ, {"TUNA_FARM_FUNDS_KEY": self.key}),
            self.assertRaisesRegex(Exception, "401"),
        ):
            client.fund_summary(port=self.funds)
        with patch.dict(os.environ, {"TUNA_FARM_FUNDS_KEY": self.fund_key}):
            with self.assertRaisesRegex(Exception, "TUNA_FARM_OPENBB_KEY"):
                client.history_quality(port=self.history)
            with self.assertRaisesRegex(Exception, "Unexpected fund or run"):
                client.fund_summary(run_id="wrong-run", port=self.funds)
            with self.assertRaisesRegex(Exception, "Unexpected fund or run"):
                client.fund_positions("0155M0", port=self.funds)
            with self.assertRaisesRegex(Exception, "Invalid fund or run"):
                client.fund_nav(" ", port=self.funds)

    def test_rebalance_reads_only_with_separate_key(self):
        client = self.obb.tuna_farm
        key = secrets.token_hex(24)
        with (
            patch.dict(
                os.environ,
                {
                    "TUNA_FARM_OPENBB_KEY": self.key,
                    "TUNA_FARM_FUNDS_KEY": self.fund_key,
                    "TUNA_FARM_REBALANCE_KEY": key,
                    "TUNA_FARM_RESEARCH_READER_KEY": self.reader_key,
                },
            ),
            patch("openbb_tuna_farm.router.HTTPConnection") as connection,
        ):
            conn = connection.return_value
            response = conn.getresponse.return_value
            response.status = 200
            evidence = {
                "fund_id": "0155M0",
                "run_id": "ace-snapshot",
                "data_kind": "historical",
                "strategy": "passive",
                "retrospective_only": True,
                "sources": [{"role": "issuer"}],
            }
            response.read.return_value = json.dumps(evidence).encode()
            view = client.rebalance_evidence("0155M0", port=7796)
            self.assertEqual(view.results, evidence)
            connection.assert_called_once_with("127.0.0.1", 7796, timeout=10)
            headers = {"Accept": "application/json", "X-API-KEY": key}
            conn.request.assert_called_once_with(
                "GET",
                "/tuna-farm/rebalance/evidence?fund_id=0155M0",
                body=None,
                headers=headers,
            )
            self.assertNotIn(key, view.model_dump_json())
            stages = ("forecast", "announcement", "implementation", "post", "monitor")
            for stage in stages:
                payload = {
                    "fund_id": "0087F0",
                    "run_id": "run-" + stage,
                    "stage": stage,
                    "case_id": "test-case",
                    "data_kind": "historical" if stage == "monitor" else "synthetic",
                    "result": {"target_turnover": None},
                }
                response.read.return_value = json.dumps(payload).encode()
                if stage == "forecast":
                    item = client.rebalance_stage("0087F0", port=7796)
                else:
                    item = client.rebalance_stage("0087F0", stage=stage, port=17796)
                    connection.assert_called_with("127.0.0.1", 17796, timeout=10)
                self.assertEqual(item.results, payload)
                self.assertNotIn(key, item.model_dump_json())
                conn.request.assert_called_with(
                    "GET",
                    "/tuna-farm/rebalance/stage?fund_id=0087F0&stage=" + stage,
                    body=None,
                    headers=headers,
                )
            self.assertEqual(conn.close.call_count, len(stages) + 1)

    def test_rebalance_rejects_bad_request_before_transport(self):
        client = self.obb.tuna_farm
        with (
            patch.dict(
                os.environ,
                {
                    "TUNA_FARM_OPENBB_KEY": self.key,
                    "TUNA_FARM_FUNDS_KEY": self.fund_key,
                },
            ),
            patch("openbb_tuna_farm.router.HTTPConnection") as connection,
        ):
            for read in (client.rebalance_stage, client.rebalance_evidence):
                with self.assertRaisesRegex(Exception, "TUNA_FARM_REBALANCE_KEY"):
                    read("0087F0", port=7796)
                with self.assertRaisesRegex(Exception, "Invalid fund or run"):
                    read(" ")
            with self.assertRaisesRegex(Exception, "Unknown rebalance stage"):
                client.rebalance_stage("0087F0", stage="rebalance")
            connection.assert_not_called()

    def test_rebalance_rejects_mismatched_responses(self):
        client = self.obb.tuna_farm
        base = {"fund_id": "435040", "run_id": "run-test", "data_kind": "historical"}
        evidence = dict(base, strategy="passive", retrospective_only=True)
        stage = dict(base, case_id="case-test", stage="forecast", result={})
        with (
            patch.dict(os.environ, {"TUNA_FARM_RESEARCH_READER_KEY": self.reader_key}),
            patch("openbb_tuna_farm.router.HTTPConnection") as connection,
        ):
            response = connection.return_value.getresponse.return_value
            response.status = 200
            for payload, read, mutations in (
                (
                    evidence,
                    client.rebalance_evidence,
                    [
                        {"data_kind": "synthetic"},
                        {"retrospective_only": False},
                        {"strategy": None},
                    ],
                ),
                (
                    stage,
                    client.rebalance_stage,
                    [
                        {"stage": "post"},
                        {"case_id": ""},
                        {"data_kind": "live"},
                        {"result": None},
                    ],
                ),
            ):
                for change in [*mutations, {"fund_id": "0155M0"}, {"run_id": " "}]:
                    response.read.return_value = json.dumps(payload | change).encode()
                    with (
                        self.subTest(change=change),
                        self.assertRaisesRegex(Exception, "Unexpected"),
                    ):
                        read("435040")

    def test_no_requests_from_web_or_logging_sessions(self):
        from openbb_tuna_farm.router import table

        with patch("openbb_tuna_farm.router.HTTPConnection") as connection:
            for mode, suppressed, callback in (
                ("api", True, False),
                ("python", False, False),
                ("python", True, True),
            ):
                settings = SimpleNamespace(
                    logging_sub_app=mode,
                    logging_suppress=suppressed,
                    allow_on_command_output=callback,
                )
                with self.assertRaises(ValueError):
                    table(
                        SimpleNamespace(system_settings=settings),
                        "KR-A100",
                        port=self.demo,
                    )
            connection.assert_not_called()

    def test_trading_r1(self):
        from openbb_tuna_farm import draft

        with draft(
            fund_id="KR-A100",
            run_id="demo-active-v1",
            session_id="desk-review",
            turn_id="t1",
            evidence_id="e1",
        ):
            self.assertTrue(self.obb.tuna_farm.submit(port=self.demo).results["added"])
        journal = self.obb.tuna_farm.journal(
            "KR-A100", run_id="demo-active-v1", owner="demo-manager", port=self.demo
        ).results
        self.assertEqual(journal[0]["origin"], "Trading-R1")


if __name__ == "__main__":
    unittest.main()
