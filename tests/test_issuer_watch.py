"""Offline regressions. Public excerpts only. No accounts, external requests or workspace writes."""

import json
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tuna_farm import issuer_metrics as m
from tuna_farm import issuer_search as s
from tuna_farm import issuer_watch as w
from tuna_farm import issuer_watch_view as view
from tuna_farm.theme_universe import archive, save

_REPORT = "https://ir.uipath.com/news/detail/485/uipath-reports-third-quarter-fiscal-2027-financial-results"
_MAP = ("<loc>" + _REPORT + "</loc>").encode()
_PHRASE = "Dollar based net retention rate of 108 percent"
_TEXT = (
    "UiPath Reports Third Quarter Fiscal 2027 Financial Results December 03, 2026 "
    "third quarter fiscal 2027 ended October 31, 2026. " + _PHRASE + "."
).encode()
_ACCESSION = "0001734722-26-000053"
_FILE = "path-20261031xex991.htm"


def response(**changes):
    source = {
        "ciks": ["0001734722"],
        "form": "8-K",
        "file_date": "2026-12-03",
        "file_type": "EX-99.1",
        "adsh": _ACCESSION,
        **changes,
    }
    return {"hits": {"hits": [{"_id": _ACCESSION + ":" + _FILE, "_source": source}]}}


class Metrics(TestCase):
    def test_sales_reconcile_before_share(self):
        # Modine, 2026-11-03. Internal sales and six-month columns are excluded.
        t = (
            "Net sales: Data Centers $ 439.7 Organic sales and organic sales growth (unaudited) "
            "(In millions) Three months ended September 30, 2026 2025 External Sales "
            "Net sales: Data Centers $ 437.3 $ 2.1 Commercial HVAC 269.4 1.1 "
            "Performance Technologies 287.7 (0.2) Net Sales $ 994.4 $ 3.0 "
        )
        self.assertEqual("43.98", m.extract("MOD", t, "2026-09-30")["value"])
        self.assertIsNone(m.extract("MOD", t, "2026-06-30"))
        self.assertIsNone(
            m.extract("MOD", t.replace("Three months", "Six months"), "2026-09-30")
        )
        with self.assertRaises(ValueError):
            m.extract("MOD", t.replace("437.3", "439.7"), "2026-09-30")

    def test_backlog_scope_and_restatement(self):
        table = (
            "Backlog September 30, 2026 June 30, 2026 September 30, 2025 (in thousands) "
            "AAON-branded products $ 499,341 $ 540,465 $ 423,316 BASX-branded products "
            "1,355,152 1,419,822 896,824 $ 1,854,493 $ 1,960,287 $ 1,320,140 "
            "Total backlog increased 40.5% year-over-year to $1.9 billion"
        )
        self.assertEqual("1854493", m.extract("AAON", table, "2026-09-30")["value"])
        self.assertEqual(
            "1960287", m.amended_backlog(table, "2026-06-30", "2026-09-30")["value"]
        )
        self.assertIsNone(m.amended_backlog(table, "2026-03-31", "2026-09-30"))
        with self.assertRaises(ValueError):
            m.extract("AAON", table.replace("499,341", "540,465"), "2026-09-30")
        self.assertIsNone(
            m.extract("VRT", "Organic orders growth over 100%", "2026-09-30")
        )

    def test_scope(self):
        end = "2026-10-31"
        self.assertIsNone(m.extract("NOW", "Our renewal rate was 98%", end))
        self.assertIsNone(
            m.extract(
                "CRM", "Agentforce and Data 360 ARR reached nearly $3.9 billion", end
            )
        )
        res = m.extract("CRM", "Agentforce ARR exceeded $1.5 billion", end)
        self.assertEqual("15억 달러 초과", view._val(res))
        self.assertIsNone(m.extract("NICE", "AI ARR increased 46%", end))
        self.assertEqual("108", m.extract("PATH", _PHRASE, end)["value"])
        with self.assertRaises(ValueError):
            m.extract("PATH", _PHRASE + " " + _PHRASE.replace("108", "109"), end)

    def test_issuer_and_date(self):
        t = m.plain(_TEXT)
        self.assertEqual(
            ("2026-10-31", "2026-12-03"), m.dates("PATH", t, date(2026, 12, 3))
        )
        with self.assertRaises(ValueError):
            m.dates("PATH", t, date(2026, 12, 2))
        with self.assertRaises(ValueError):
            m.dates("SNOW", t, date(2026, 12, 3))

    def test_cloud_scope(self):
        page = "Q3 2026 Cloud Growth $392M 46% 16% 106% LTM Q3/2026 Cloud NRR AI ARR = CX AI and Self-Service ARR."
        self.assertEqual("106", m.cloud_slide(page, "2026-09-30", "392")["value"])
        for end, amount in [("2026-06-30", "392"), ("2026-09-30", "362")]:
            with self.assertRaises(ValueError):
                m.cloud_slide(page, end, amount)

    def test_cutoff_missing_and_conflicts(self):
        before = {
            "filed": "2026-10-12",
            "end": "2026-06-30",
            "status": "ok",
            "measure": {"value": "109", "unit": "%", "op": "="},
        }
        after = {"filed": "2026-10-13", "end": "2026-09-30", "status": "missing"}
        item = {"rows": [after, before]}
        self.assertIs(w.picked(item, before=True), before)
        self.assertIs(w.picked(item), after)
        item["latest_failed"] = True
        self.assertIsNone(w.picked(item))
        item["rows"] = [
            dict(before, measure={"value": v, "unit": "%", "op": "="})
            for v in ("108", "109")
        ]
        self.assertEqual(w.picked(item, before=True)["status"], "conflict")


class Search(TestCase):
    def test_discovery_blocks_foreign_hosts_and_script_content(self):
        for u in [
            _REPORT.replace("uipath.com", "uipath.com.example.org"),
            _REPORT.replace("https:", "http:"),
            _REPORT + "?q=ignored",
            "file:///bad",
            "https://localhost/news/detail/../private",
        ]:
            self.assertFalse(s.secure_link("PATH", u))
            self.assertEqual(
                s.discover("PATH", _MAP + f"<loc>{u}</loc>".encode()), [_REPORT]
            )
        self.assertNotIn("106", m.plain(b"<script>106</script>"))
        self.assertFalse(
            s.secure_link(
                "NOW",
                "https://www.sec.gov/Archives/edgar/data/1734722/000173472226000053/path-20261031xex991.htm",
            )
        )

    def test_edgar_requires_date_issuer_form_and_accession(self):
        def hits(**kwargs):
            return s.matches(response(**kwargs), "PATH", "2026-12-03")

        self.assertEqual(len(hits()), 1)
        for wrong in [
            {"form": "6-K"},
            {"file_date": "2026-12-04"},
            {"ciks": ["0001003935"]},
            {"file_type": "10-Q"},
            {"adsh": "0001734722-26-000058"},
        ]:
            self.assertEqual(hits(**wrong), [])

    def test_without_db_and_withheld(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "web-evidence"
            web = s.Web(root)

            def fetch(url, edgar):
                if edgar:
                    self.assertIn("ciks=0001734722", url)
                    self.assertIn("108", url)
                    return json.dumps(response()).encode()
                return {s.index_url("PATH"): _MAP, _REPORT: _TEXT}[url]

            with patch.object(web, "_fetch", side_effect=fetch):
                result = w._investigate(web, "PATH")
            row = w.picked(result)
            self.assertEqual(result["local"], "absent")
            self.assertEqual(row["filing"]["accession"], _ACCESSION)
            with (
                patch.object(web, "search", return_value=({}, [])),
                patch.object(web, "_fetch", side_effect=fetch),
            ):
                pending = w._release(web, "PATH", _REPORT, [])
            self.assertNotIn("measure", pending)
            self.assertEqual(pending["status"], "unconfirmed")
            self.assertNotIn("108%", view._proof("PATH", pending))
            (root / "raw" / row["source"]["sha256"]).write_bytes(b"")
            with self.assertRaises(ValueError):
                s.original(root, row["source"]["sha256"])

    def test_agent_can_recover_an_unavailable_listing_but_not_roll_forward(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "web-evidence"
            web = s.Web(root)
            w.public_candidate(root, "PATH", _REPORT)

            def fetch(url, edgar):
                if edgar:
                    return json.dumps(response()).encode()
                if url == _REPORT:
                    return _TEXT
                raise OSError("issuer listing unavailable")

            with (
                patch.object(web, "_fetch", side_effect=fetch),
                patch.object(
                    w,
                    "_local",
                    return_value=[
                        {
                            "end": "2026-10-31",
                            "metric": "revenue",
                            "filed": "2026-12-08",
                        }
                    ],
                ),
            ):
                result = w._investigate(web, "PATH")
            self.assertTrue(result["issues"])
            self.assertEqual(w.picked(result)["measure"]["value"], "108")
            result["expected"] = "2027-01-31"
            self.assertIsNone(w.picked(result))

    def test_agent_url_is_reconciled_to_exact_period(self):
        web = s.Web(Path("."))
        recent = {
            "accessionNumber": [_ACCESSION],
            "reportDate": ["2026-10-31"],
            "form": ["10-Q"],
            "primaryDocument": ["path-20261031.htm"],
            "filingDate": ["2026-12-08"],
        }
        url = "https://www.sec.gov/Archives/edgar/data/1734722/000173472226000053/path-20261031.htm"
        data = json.dumps({"cik": "1734722", "filings": {"recent": recent}}).encode()
        with (
            patch.object(web, "get", return_value=({}, data)),
            patch.object(web, "search", return_value=({}, [])),
        ):
            self.assertFalse(
                web.filing("PATH", url, "2026-10-31", "net revenue retention")["found"]
            )
            self.assertIsNone(
                web.filing("PATH", url, "2026-07-31", "net revenue retention")
            )
            self.assertIsNone(
                web.filing(
                    "PATH",
                    url.replace("1031.htm", "0731.htm"),
                    "2026-10-31",
                    "net revenue retention",
                )
            )

    def test_view_fails_closed(self):
        with TemporaryDirectory() as tmp:
            desk = SimpleNamespace(personal=False, team_home=Path(tmp))
            root = Path(tmp) / "feeds" / "web-evidence"
            key = archive(
                root / "versions", {"items": {}, "updated": s.now(), "cutoff": w.CUTOFF}
            )
            save(root / "published.json", {"version": key})
            save(root / "run.json", {"version": key})
            (root / "versions" / (key + ".json")).write_text("{}", encoding="utf8")
            self.assertIn("보류", view.render(desk, {}))
            self.assertEqual(view.render(desk, {}, {"code": "T03"}), "")
            desk.personal = True
            self.assertEqual(view.render(desk, {}), "")
