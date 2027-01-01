"""Pinned date and provenance checks independent of the public endpoint."""

import json
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from tuna_farm import index_baskets as source


def response(url, _):
    day = parse_qs(urlsplit(url).query)["std_dt"][0]
    return json.dumps({
        "std_DT": day, "page": {"page": 1, "totalElements": 1},
        "pdfList": [{"std_DT": day, "jm_KSC_CD": "ITEM", "sec_NM": "예시",
                     "cu_ITEM_CNT": "10", "val_AM": 12000, "wg": 83.7}],
    }).encode()


class IndexBasketTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.fetch = self.enterContext(patch.object(source, "_fetch_ace", side_effect=response))
        self.enterContext(patch.object(source.time, "sleep"))
        clock = self.enterContext(patch.object(source, "datetime"))
        clock.now.return_value.isoformat.return_value = "2026-12-26T00:00:00+00:00"
        self.ticker = "0279G0"
        self.folder = self.home / "ace9" / self.ticker

    def test_exact_dates_and_no_network_on_replay(self):
        records = source.capture(self.home, self.ticker)
        self.assertEqual(list(records), ["2026-12-01", "2026-12-04", "2026-12-11", "2026-12-18"])
        self.assertEqual(records["2026-12-01"]["basket"][0]["weight"], .837)
        self.assertEqual(records, source.capture(self.home, self.ticker))
        self.assertEqual(self.fetch.call_count, 4)
        self.assertEqual(source.DATES["0252V0"][0], "2026-10-20")
        self.assertEqual(source.DATES["0221Z0"][0], "2026-07-21")
        self.assertEqual(sum(map(len, source.DATES.values())), 72)

    def test_later_file_substitution_rejected_even_with_recomputed_digest(self):
        source.capture(self.home, self.ticker)
        replacement = (self.folder / "2026-12-18.json").read_bytes()
        (self.folder / "2026-12-01.json").write_bytes(replacement)
        path = self.folder / "manifest.json"
        manifest = json.loads(path.read_text(encoding="utf8"))
        manifest["files"]["2026-12-01"]["digest"] = sha256(replacement).hexdigest()
        path.write_text(json.dumps(manifest), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "date mismatch"):
            source.load(self.home, self.ticker)

    def test_corrupt_or_incomplete_manifest_is_not_repaired_by_fetch(self):
        source.capture(self.home, self.ticker)
        path = self.folder / "manifest.json"
        original = path.read_text(encoding="utf8")
        for key, value in (("fundCd", "other"), ("isin", "other"), ("files", {}),
                           ("digest", "unknown"), ("captured", "2026-10-01T00:00:00Z"),
                           ("url", "https://example.org/file")):
            manifest = json.loads(original)
            target = manifest if key in manifest else manifest["files"]["2026-12-01"]
            target[key] = value
            path.write_text(json.dumps(manifest), encoding="utf8")
            with self.subTest(field=key), self.assertRaises(ValueError):
                source.capture(self.home, self.ticker)
        self.assertEqual(self.fetch.call_count, 4)

    def test_only_complete_pilot_series_can_be_installed(self):
        with self.assertRaises(ValueError):
            source.capture(self.home, "../unknown")
        self.fetch.assert_not_called()
        self.fetch.side_effect = [response(source._url(self.ticker, "2026-12-01"), None), b"{}"]
        with self.assertRaises(ValueError):
            source.capture(self.home, self.ticker)
        self.assertFalse(self.folder.exists())

    def test_signed_krw_balance_is_preserved_only_for_the_issuer_cash_line(self):
        day = "2026-12-01"
        url = source._url(self.ticker, day)
        obj = json.loads(response(url, None))
        row = obj["pdfList"][0]
        row.update(jm_KSC_CD="010010", sec_NM="원화현금", wg=-.47, cu_ITEM_CNT="-6230666", val_AM=-6230666)

        def verify(**changes):
            raw = json.dumps({**obj, "pdfList": [{**row, **changes}]}).encode()
            info = {"url": url, "digest": sha256(raw).hexdigest(), "captured": "2026-12-26T00:00:00Z"}
            return source._verified(self.ticker, day, info, raw)["basket"][0]

        cash = verify()
        self.assertEqual((cash["weight"], cash["quantity"], cash["value"]), (-.0047, -6230666, -6230666))
        for change in ({"jm_KSC_CD": "other"}, {"sec_NM": "stock"}, {"val_AM": -1}, {"wg": -101}):
            with self.subTest(field=change), self.assertRaises(ValueError):
                verify(**change)
