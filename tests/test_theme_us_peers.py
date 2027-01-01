import io
import json
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tuna_farm import theme_us_peers as peers


def fixture(ticker="IGV"):
    accession, day = peers._INDEXED[ticker]
    t = {"holding_id": 1, "issuer_name": "Example", "issuer_title": "Common", "asset_cat": "EC",
         "percentage": 98, "currency_value": 980, "currency_code": "KRW", "balance": 20, "unit": "NS",
         "issuer_cusip": "N/A", "isins": ["KS0000000000"], "symbols": None, "payoff_profile": "Long",
         "derivative_cat": None}
    rows = [t, dict(t, holding_id=2, asset_cat="STIV", currency_value=50, percentage=5, isins=None),
            dict(t, holding_id=3, asset_cat="DE", currency_value=-2, percentage=-0.2, unit="NC", isins=None)]
    info = {"accession": accession, "as_of": day, "form": "NPORT-P", "net_assets_usd": "1000",
            "filed_on": "2026-10-01", "positions": rows}
    official = {"accessionNumber": accession, "reportDate": day, "filingDate": "2026-10-01",
                "acceptanceDateTime": "2026-10-01T20:00:00Z", "form": "NPORT-P", "submissions_url": "fixture"}
    return info, official


class USPeerTests(unittest.TestCase):
    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name)

    def test_sec_reported_weights_distinct_from_equity_and_contract_exposure(self):
        result = peers._snapshot("IGV", *fixture())
        self.assertEqual(result["kind"], "holdings")
        self.assertEqual(result["weight_sum_pct"], 102.8)
        self.assertEqual(result["equity_weight_pct"], 98)
        self.assertIsNone(result["published_at"])
        equity, _, contract = result["rows"]
        self.assertIsNone(equity["ticker"])
        self.assertEqual((equity["security_currency"], equity["market_value_usd"]), ("KRW", 980))
        self.assertIsNone(contract["shares"])
        self.assertEqual(contract["weight_pct"], -0.2)

    def test_unverified_source_duplicate_and_weight_mismatch_are_withheld(self):
        info, official = fixture()
        for mod in ({"reportDate": "2026-09-29"}, {"form": "NPORT-P/A"}, {"accessionNumber": "other"}):
            with self.assertRaises(ValueError):
                peers._snapshot("IGV", info, dict(official, **mod))
        for mod in ({"holding_id": 2}, {"currency_value": 100}, {"percentage": float("nan")},
                    {"isins": ["first", "other"]}):
            info, official = fixture()
            info["positions"][0].update(mod)
            with self.assertRaises(ValueError):
                peers._snapshot("IGV", info, official)
        info, official = fixture()
        info["positions"][0]["isins"] = None
        self.assertEqual(peers._snapshot("IGV", info, official)["missing_equity_isin_pct"], 98)

    def test_index_only_never_creates_holdings_and_versions_preserve_original_receipt(self):
        info, official = fixture()
        peers._record_index(self.root, "IGV", official)
        self.assertEqual(len(peers.missing_versions(self.root)), 1)
        self.assertFalse(list(peers.snapshots(self.root)))
        snapshot = peers._snapshot("IGV", info, official)
        self.assertTrue(peers._save(self.root, snapshot, {})[1])
        first = next(peers.snapshots(self.root))
        self.assertFalse(peers._save(self.root, snapshot, {"other": 1})[1])
        self.assertEqual(first, next(peers.snapshots(self.root)))
        self.assertFalse(peers.missing_versions(self.root))
        info.update(accession="0000000001-26-000005", form="NPORT-P/A")
        official.update(accessionNumber=info["accession"], form=info["form"],
                        acceptanceDateTime="2026-10-01T20:01:00Z")
        self.assertTrue(peers._save(self.root, peers._snapshot("IGV", info, official), {})[1])
        versions = list(peers.snapshots(self.root))
        self.assertEqual([x["form"] for x in versions], ["NPORT-P", "NPORT-P/A"])
        self.assertNotEqual(versions[0]["sha256"], versions[1]["sha256"])
        path = next(self.root.rglob("snapshot.json"))
        data = json.loads(path.read_text(encoding="utf-8"))
        data["snapshot"]["rows"][0]["weight_pct"] = 0
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(ValueError):
            list(peers.snapshots(self.root))

    def test_archive_hash_is_checked_before_publication_and_on_reuse(self):
        source = b"fixture"
        spec = {"size": len(source), "sha256": sha256(source).hexdigest(), "url": "fixture"}
        with patch.object(peers, "_get", return_value=io.BytesIO(b"changed")), self.assertRaises(ValueError):
            peers._download(self.root, spec)
        self.assertFalse(list(self.root.rglob("*.parquet")))
        with patch.object(peers, "_get", return_value=io.BytesIO(source)):
            path = peers._download(self.root, spec)
        path.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            peers._download(self.root, spec)

    def test_partial_view_or_wrong_series_never_resolves_the_filing_gap(self):
        info, official = fixture("DTCR")
        peers._record_index(self.root, "DTCR", official)
        facts = {
            "series": peers._FUNDS["DTCR"][1], "name": peers._FUNDS["DTCR"][2], "day": info["as_of"],
            "assets": "1010", "liabilities": "10", "net": "1000", "count": 1, "item_counts": [1] * 5,
            "line_count": 120, "lines_read": 120,
            "rows": [[42, "Example", "Example", "N/A", "KS0000000000", None, "20", "Number of shares",
                      "Korea (South) Won", "980", "98", "Long", "Equity-common", None, None]],
        }
        for mod in ({"lines_read": 119}, {"series": peers._FUNDS["IGV"][1]}, {"count": 2}, {"net": "1100"},
                    {"item_counts": [1, 0, 1, 1, 1]}):
            with self.assertRaises(ValueError):
                peers._store_view(self.root, "DTCR", dict(facts, **mod))
            self.assertEqual(len(peers.missing_versions(self.root)), 1)
        self.assertTrue(peers._store_view(self.root, "DTCR", facts)[1])
        self.assertFalse(peers._store_view(self.root, "DTCR", facts)[1])
        record = next(peers.snapshots(self.root))
        self.assertFalse(peers.missing_versions(self.root))
        self.assertIn("xslFormNPORT-P", record["url"])
        self.assertEqual(record["rows"][0]["security_currency"], "KRW")
        digest = record["files"]["part_c_facts"]["sha256"]
        self.assertEqual(peers._file_digest(self.root / "archives" / (digest + ".json")), digest)

    def test_new_year_and_corrected_quarter_detection_and_license(self):
        files = [{"rfilename": f"{table}/year={year}/quarter={q}/data.parquet",
                  "size": 1, "lfs": {"sha256": "e" * 64}}
                 for table in peers._TABLES for year, q in ((2026, 4), (2027, 1))]
        data = {"id": "trader298/sec-nport", "cardData": {"license": "cc0-1.0"}, "sha": "c" * 40,
                "siblings": files}
        with patch.object(peers, "_json", return_value=data):
            releases = peers._catalog()
            self.assertEqual(sorted(releases), ["2026q4", "2027q1"])
            before = peers._receipt(self.root, "2026q4", releases["2026q4"])
            files[0]["lfs"]["sha256"] = "b" * 64
            self.assertNotEqual(before, peers._receipt(self.root, "2026q4", peers._catalog()["2026q4"]))
            data["cardData"]["license"] = "unknown"
            with self.assertRaises(ValueError):
                peers._catalog()

    def test_failed_refresh_keeps_history_and_does_not_emit_private_paths(self):
        peers._save(self.root, peers._snapshot("DTCR", *fixture("DTCR")), {})
        with patch.object(peers, "_catalog", side_effect=OSError("private machine path")):
            status = peers.refresh(self.root)
        self.assertEqual(status["counts"], {"DTCR": 1})
        self.assertTrue(status["errors"])
        self.assertNotIn("private machine", str(status))
