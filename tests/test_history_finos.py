"""Exercise the authenticated historical FINOS application using a tiny SQLite release."""
import json
import sqlite3
import unittest
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import quote

from history_fixture import END, create_snapshot

from tuna_farm.history import register
from tuna_farm.history_finos import APP, HistoryConnector, local_key
from tuna_farm.openbb import make_server

ORIGIN = "http://localhost:3000"
HTML = "/finos/history/"
JSON = "/tuna-farm/history/"
VIEWS = {"quality": "issue=adjustment", "market": "market=KR&filter=all", "security": "listing=1"}


class HistoryFinosTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.home = root / "reports"
        self.db = root / "sample-history.sqlite"
        create_snapshot(self.db)
        self.audit = register(self.db, self.home)
        self.key = local_key(self.home)
        self.connector = HistoryConnector(self.home)
        self.server = make_server(self.connector, 0, keys={"reader": self.key}, origin=ORIGIN)
        thread = Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, path, *, method="GET", status=200, auth=True, headers=None):
        actual = {"Origin": ORIGIN, **(headers or {})}
        if auth:
            actual["X-API-KEY"] = self.key
        with closing(HTTPConnection(*self.server.server_address, timeout=5)) as client:
            client.request(method, path, headers=actual)
            response = client.getresponse()
            raw = response.read().decode("utf-8")
            self.assertEqual(response.status, status, path)
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            if actual["Origin"] == ORIGIN:
                self.assertEqual(response.getheader("Access-Control-Allow-Origin"), ORIGIN)
                self.assertEqual(response.getheader("Access-Control-Allow-Methods"), "GET, OPTIONS")
            else:
                self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
            self.assertNotIn(self.key, raw)
            self.assertNotIn(self.db.name, raw)
            if status == 204:
                self.assertFalse(raw)
                return None
            if status == 200 and path.startswith(HTML):
                self.assertEqual(response.headers.get_content_type(), "text/html")
                self.assertNotIn("<script", raw.lower())
                return raw
            self.assertEqual(response.headers.get_content_type(), "application/json")
            return json.loads(raw)

    def test_discovery_has_only_three_historical_tabs(self):
        self.assertEqual(self.request("/"), {"name": APP, "finos": True, "data_kind": "historical", "demo": False})
        self.assertEqual(self.request("/agents.json"), {})
        app, = self.request("/apps.json")
        definitions = self.request("/widgets.json")
        self.assertEqual(app["name"], APP)
        titles = {"quality": "데이터 품질", "market": "ETF 거래량", "security": "종목 상세"}
        self.assertEqual(list(app["tabs"]), list(titles))
        self.assertEqual(len(definitions), len(VIEWS))
        for slug, tab in app["tabs"].items():
            layout, = tab["layout"]
            widget = definitions[layout["i"]]
            self.assertEqual(tab["name"], titles[slug])
            self.assertEqual(widget["name"], titles[slug])
            self.assertTrue(widget["description"].startswith("조회 전용 · "))
            self.assertEqual(widget["type"], "html")
            self.assertEqual("/" + widget["endpoint"], HTML + slug)
            self.assertTrue(widget["disableRetrievalForCopilot"])
            self.assertFalse(widget["exportable"])
            params = {p["paramName"] for p in widget["params"]}
            self.assertIn("audit_id", params)
            self.assertNotIn("fund_id", params)
            self.assertTrue(layout["state"]["params"].keys() <= params)
            if slug == "market":
                self.assertIn("직전 20거래일", widget["description"])
                fields = {p["paramName"]: p for p in widget["params"]}
                self.assertEqual(fields["filter"]["value"], "attention")
                self.assertEqual([o["value"] for o in fields["filter"]["options"]],
                                 ["attention", "zero", "high", "low", "unresolved", "review", "ok", "all"])
                self.assertIn("기준일을 포함한 20거래일", fields["filter"]["description"])

    def test_authenticated_json_matches_release_and_listing(self):
        views = {}
        for slug, args in VIEWS.items():
            data = self.request(f"{JSON}{slug}?{args}")
            self.assertEqual(data["audit_id"], self.audit["audit_id"])
            self.assertEqual(data["sha256"], self.audit["release"]["sha256"])
            self.assertEqual(data["data_kind"], "historical")
            self.assertTrue(data["retrospective_only"])
            views[slug] = data
        self.assertEqual(views["quality"]["daily_price_count"], 63)
        market, = views["market"]["rows"]
        security = views["security"]["item"]
        self.assertEqual(security["observations"][-1]["source_ref"], "prices/1/" + END)
        for field in ("listing_id", "identifier", "current_volume", "vs_prior_mean", "vs_prior_median"):
            self.assertEqual(market[field], security[field])
        self.assertEqual(market["current_volume"], 300)

    def test_each_widget_renders_the_pinned_audit(self):
        for slug, args in VIEWS.items():
            with self.subTest(slug=slug):
                audit_id = self.audit["audit_id"]
                page = self.request(f"{HTML}{slug}?{args}&audit_id={audit_id}&theme=light")
                self.assertIn(audit_id, page)
                self.assertIn(END, page)

    def test_security_chart_keeps_its_dates_visible_without_opening_prices(self):
        page = self.request(HTML + "security?listing=1")
        summary, detail = page.split('<details class="evidence">', 1)
        self.assertIn('class="quotes"', summary)
        self.assertIn('preserveAspectRatio="none"', summary)
        self.assertIn(f'<span>{END[5:]}</span>', summary)
        self.assertNotIn("prices/1/", summary)
        self.assertIn("prices/1/" + END, detail)
        self.assertIn('<th scope="col">거래일</th>', detail)
        self.assertIn('class="scroll" tabindex="0"', detail)

    def test_korean_listing_label_keeps_the_original_name_and_identifier_searchable(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript("""
                ALTER TABLE listings ADD COLUMN name TEXT;
                ALTER TABLE listings ADD COLUMN reference_name TEXT;
                UPDATE listings SET name='Example ETF', reference_name='한글 ETF' WHERE listing_id=1;
                UPDATE prices SET adjustment_factor=NULL WHERE listing_id=1 AND trade_date='2026-04-30';
            """)
        self.assertEqual(register(self.db, self.home)["status"], "review")
        for slug, args in VIEWS.items():
            with self.subTest(slug=slug):
                data = self.request(f"{JSON}{slug}?{args}")
                row = data["item"] if slug == "security" else next(r for r in data["rows"] if r["listing_id"] == 1)
                self.assertEqual(row["name"], "Example ETF")
                self.assertEqual(row["display_name"], "한글 ETF")
                page = self.request(f"{HTML}{slug}?{args}")
                self.assertLess(page.index("한글 ETF"), page.index("000001.XKRX"))
                self.assertIn("Example ETF", page)
        for term in ("한글", "example", "000001"):
            results = self.request(JSON + "market?filter=all&search=" + quote(term))
            self.assertEqual([r["listing_id"] for r in results["rows"]], [1])

    def test_listing_metadata_is_plain_text_in_html(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript("""
                ALTER TABLE listings ADD COLUMN name TEXT;
                UPDATE listings SET symbol='<ETF>', identifier='<ETF>.XKRX',
                    name='A<script>unsafe</script> & B' WHERE listing_id=1;
                UPDATE etf_master SET identifier='<ETF>.XKRX' WHERE listing_id=1;
                UPDATE prices SET adjustment_factor=NULL WHERE listing_id=1 AND trade_date='2026-04-30';
            """)
        self.assertEqual(register(self.db, self.home)["status"], "review")
        self.assertEqual(self.request(JSON + "security?listing=1")["item"]["name"], "A<script>unsafe</script> & B")
        for slug, args in VIEWS.items():
            with self.subTest(slug=slug):
                page = self.request(f"{HTML}{slug}?{args}")
                self.assertNotIn("<ETF>", page)
                self.assertIn("&lt;ETF&gt;", page)

    def test_authentication_origin_host_and_methods(self):
        with self.assertRaises(ValueError):
            make_server(self.connector, 0, keys={}, origin=ORIGIN)
        for path in ("/", "/apps.json", "/widgets.json", HTML + "quality", JSON + "market"):
            self.request(path, auth=False, status=401)
            self.request(path, auth=False, method="OPTIONS", status=204)
        self.request(JSON + "security", auth=False, headers={"X-API-KEY": "wrong"}, status=401)
        self.request(JSON + "quality", headers={"Host": "other.invalid:7792"}, status=403)
        self.request("/widgets.json", headers={"Origin": "https://elsewhere.invalid"}, status=403)
        self.request(JSON + "market?market=KR&market=US", status=400)
        for path in ("/tuna-farm/notes", "/finos/lab/ideas", JSON + "unknown"):
            self.request(path, status=404)
            self.request(path, auth=False, method="OPTIONS", status=404)
        for path in ("/tuna-farm/notes", JSON + "security", HTML + "quality"):
            self.request(path, method="POST", status=405)

    def test_private_key_reused_and_invalid_file_never_overwritten(self):
        self.assertGreaterEqual(len(self.key), 32)
        self.assertEqual(local_key(self.home), self.key)
        path = self.home / "finos-reader.key"
        path.write_text("invalid", encoding="ascii")
        with self.assertRaises(ValueError):
            local_key(self.home)
        self.assertEqual(path.read_text(encoding="ascii"), "invalid")

    def test_failed_refresh_retains_evidence_and_never_exposes_error_path(self):
        for slug, args in VIEWS.items():
            self.request(f"{HTML}{slug}?{args}")
        failed = register(self.db.parent / "confidential-name.sqlite", self.home)
        for slug, args in VIEWS.items():
            page = self.request(f"{HTML}{slug}?{args}")
            self.assertIn("최근 갱신 실패", page)
            self.assertIn(failed["audit_id"], page)
            self.assertNotIn("confidential-name", page)
            self.assertIn(self.audit["audit_id"], page)
        self.db.write_bytes(b"source changed")
        self.assertIn("조회 보류", self.request(HTML + "security?listing=1"))
        self.request(JSON + "security?listing=1", status=400)

    def test_missing_session_gap_and_reference_close_in_chart(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript("""
                UPDATE prices SET volume=0, flags=1 WHERE listing_id=1 AND trade_date='2026-04-30';
                DELETE FROM prices WHERE listing_id=1 AND trade_date='2026-04-14';
                UPDATE listings SET row_count=20 WHERE listing_id=1;
                UPDATE etf_master SET price_count=20 WHERE listing_id=1;
                UPDATE metadata SET value='62' WHERE key='daily_price_count';
                UPDATE metadata SET value='41' WHERE key='etf_price_count';
            """)
        self.assertEqual(register(self.db, self.home)["status"], "review")
        quality = self.request(HTML + "quality")
        self.assertIn("2026-04-14", quality)
        self.assertNotIn("지급 통화", quality)
        market = self.request(HTML + "market?filter=zero")
        self.assertIn("직전 거래량 19/20일 확인", market)
        self.assertIn("2026-04-14 · 누락", market)
        page = self.request(HTML + "security?listing=1&theme=light")
        self.assertIn('class="tf light"', page)
        self.assertEqual(page.count('<line class="price"'), 18)
        self.assertIn('2026-04-30 · 종가 101 · 거래량 0', page)
        self.assertIn('2026-04-14 · 종가 — · 거래량 —', page)
        self.assertIn("조회 보류", self.request(HTML + "security?listing=000001"))
        self.assertIn("조회 보류", self.request(HTML + "market?market=KR&date=2026-04-06"))
        self.assertIn("등록되지 않은 종목", self.request(HTML + "security?listing=NONE.XASE"))
