"""Synthetic local ACE responses. No requests or captured portfolio rows."""

import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlsplit

from tuna_farm.ace_disclosure import capture_ace, read_ace

_CUTOFF = "2026-04-08T20:00:00+09:00"
_SAMPLE = {
    "P": ("P01", "KRTEST000001", "passive", "PASSIVE-KRW", "Sample price benchmark KRW"),
    "A": ("A01", "KRTEST000002", "active", "ACTIVE-KRW", "Sample reference KRW"),
}


def _rows(key, rows):
    return {key: rows, "page": {"page": 1, "totalElements": len(rows), "totalPages": 1}}


class AceDisclosureTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("tuna_farm.ace_disclosure._FUNDS", _SAMPLE))
        self.prepare("A")

    def prepare(self, ticker):
        code, isin, strategy, _, name = _SAMPLE[ticker]
        active = strategy == "active"
        self.main = {"ticker": ticker, "fundCd": code}
        self.extra = {}
        self.product = {"set_UNIT": 1000, "baseIndexName": name, "listingDate": "20260407",
                        "isExistDIVIDENDHistory": active}
        self.overview = {"stockCd": isin, "fundCd": code, "fundNm": "Synthetic test fund",
                         "fundTypeNm": "주식", "isSynthetic": False, "stdDt": 20260408, "stpr": 102,
                         "badge": {"stockCode": ticker, "themeTypeNames": ["액티브"] if active else []},
                         "summaryContent": "Synthetic mandate"}
        self.nav = _rows("priceList", [
            {"std_DT": "20260408", "fundPrice": 102, "marketPrice": 104, "fundTxsaPrice": 98},
            {"std_DT": "20260407", "fundPrice": 100, "marketPrice": None},
        ])
        self.dividends = _rows("dividendList", [
            {"fund_CD": code, "dividend_PRI": 3, "std_DT": "20260407", "dividend_DT": "20260408"}
        ] if active else [])
        self.basket = _rows("pdfList", [
            {"jm_KSC_CD": "001 HK", "sec_NM": "First", "wg": 50.01, "cu_ITEM_CNT": "1.25",
             "rank": 1, "val_AM": 500, "std_DT": "2026-04-08"},
            {"jm_KSC_CD": "002 HK", "sec_NM": "Second", "wg": 50.01, "cu_ITEM_CNT": "2",
             "rank": 1, "val_AM": 500, "std_DT": "2026-04-08"},
        ])
        self.basket.update(std_DT="2026-04-08", last_STD_DT="20260409", pdfPaymentType="현금")
        for filename, url in (
            ("overview", ""), ("product", "/product"), ("nav", "/performance?page=1&size=2000"),
            ("dividends", "/dividend?page=1"), ("basket", "/pdf?page=1&size=1000&std_dt=20260408"),
        ):
            manifest = self.extra if filename == "basket" else self.main
            manifest[filename + ".json"] = {"url": f"https://papi.aceetf.co.kr/api/funds/{code}{url}",
                                             "retrieved_at": "2026-04-08T10:00:00Z"}

    def read(self, cutoff=_CUTOFF):
        for filename in ("overview", "product", "nav", "dividends", "basket"):
            body = json.dumps(getattr(self, filename)).encode()
            path = self.folder / (filename + ".json")
            path.write_bytes(body)
            manifest = self.extra if filename == "basket" else self.main
            manifest[path.name]["sha256"] = hashlib.sha256(body).hexdigest()
        for filename, data in (("source.json", self.main), ("supplement.json", self.extra)):
            (self.folder / filename).write_bytes(json.dumps(data).encode())
        return read_ace(self.folder, cutoff)

    def test_cash_outside_security_count_is_preserved_only_for_identified_krw(self):
        cash = dict(self.basket["pdfList"][0], jm_KSC_CD="010010", sec_NM="원화현금", wg=3.1)
        self.basket["pdfList"].append(cash)
        report = self.read()
        self.assertEqual(report["basket"][-1]["security_id"], "010010")
        self.assertAlmostEqual(report["basket_weight_total"], 1.0312)
        for code, name in (("010010", "Other"), ("X", "원화현금")):
            cash.update(jm_KSC_CD=code, sec_NM=name)
            with self.assertRaisesRegex(ValueError, "incomplete ACE pdfList"):
                self.read()
        cash.update(jm_KSC_CD="010010", sec_NM="원화현금")
        self.basket["page"]["totalElements"] = 1
        with self.assertRaisesRegex(ValueError, "incomplete ACE pdfList"):
            self.read()

    def test_distinct_issuer_fields_and_raw_basket_totals(self):
        result = self.read()
        self.assertEqual(result["strategy"], "active")
        self.assertEqual(result["nav"], [
            {"date": "2026-04-07", "nav": 100, "market_price": None},
            {"date": "2026-04-08", "nav": 102, "market_price": 104},
        ])
        self.assertEqual(result["distributions"], [{"date": "2026-04-07", "amount": 3}])
        self.assertEqual(result["distribution_date_basis"], "record_date")
        self.assertEqual(result["basket_weight_total"], 1.0002)
        self.assertEqual(result["basket"][0], {"security_id": "001 HK", "name": "First", "quantity": 1.25,
                                              "value": 500, "weight": .5001})
        self.assertEqual(result["creation_unit"], 1000)
        self.assertEqual(result["creation_payment_type"], "현금")
        self.assertEqual(result["snapshot_date"], "2026-04-08")
        self.assertTrue({"cash", "holdings", "constituents"}.isdisjoint(result))
        self.assertEqual({r["role"] for r in result["sources"]}, {"overview", "product", "nav", "distributions", "basket"})

    def test_passive_product_and_no_reported_distributions(self):
        self.prepare("P")
        result = self.read()
        self.assertEqual(result["strategy"], "passive")
        self.assertEqual(result["benchmark_id"], "PASSIVE-KRW")
        self.assertEqual(result["distributions"], [])
        self.assertEqual(result["hedge_policy"], "unconfirmed")

    def test_null_middle_nav_leaves_explicit_gap(self):
        self.product["listingDate"] = "20260406"
        self.nav["priceList"].append({"std_DT": "20260406", "fundPrice": 100, "marketPrice": 99})
        self.nav["priceList"][1]["fundPrice"] = None
        self.nav["page"]["totalElements"] = 3
        data = self.read()
        self.assertEqual(data["missing_nav_dates"], ["2026-04-07"])
        self.assertEqual([r["date"] for r in data["nav"]], ["2026-04-06", "2026-04-08"])

    def capture_data(self):
        self.dividends["page"] = {"page": 1, "totalElements": 2, "totalPages": 2, "size": 1}
        more = {"dividendList": [{"fund_CD": "A01", "dividend_PRI": 4, "std_DT": "20260408"}],
                "page": {**self.dividends["page"], "page": 2}}
        return {
            "": self.overview, "/product": self.product,
            "/performance?page=1&size=2000": self.nav, "/dividend?page=1": self.dividends,
            "/dividend?page=2": more, "/pdf?page=1&size=1000&std_dt=20260408": self.basket,
            "/performance/graph?baseIndexCodes=B&fromDate=20260407&toDate=20260408": {
                "dateLabel": ["2026-04-07", "2026-04-08"],
                "graphPrices": [{"indexLabel": "기준가격(NAV)", "rateTick": [-1.1, .4]},
                                {"indexLabel": "기초지수", "rateTick": [-1, .5]}],
            },
        }

    def fake_download(self, responses):
        def get(url, referer):
            self.assertEqual(urlsplit(url).netloc, "papi.aceetf.co.kr")
            self.assertEqual(referer, "https://www.aceetf.co.kr/fund/A01")
            route = url.removeprefix("https://papi.aceetf.co.kr/api/funds/A01")
            return json.dumps(responses[route]).encode()
        return patch("tuna_farm.ace_disclosure._fetch_ace", side_effect=get)

    def test_capture_and_replay_all_pages_without_overwriting(self):
        with self.fake_download(self.capture_data()) as fetch:
            capture_ace("A", self.folder)
            self.assertEqual(fetch.call_count, 7)
            with self.assertRaisesRegex(ValueError, "empty folder"):
                capture_ace("A", self.folder)
            with self.assertRaisesRegex(ValueError, "unsupported"):
                capture_ace("https://elsewhere.invalid", self.folder)
            self.assertEqual(fetch.call_count, 7)
        data = read_ace(self.folder, "2999-01-01T01:00:00Z")
        self.assertEqual([r["amount"] for r in data["distributions"]], [3, 4])
        self.assertIn("distributions-2", {r["role"] for r in data["sources"]})
        meta = json.loads((self.folder / "supplement.json").read_bytes())
        self.assertEqual(meta["graph.json"]["sha256"], hashlib.sha256((self.folder / "graph.json").read_bytes()).hexdigest())
        (self.folder / "dividends-2.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "digest"):
            read_ace(self.folder, "2999-01-01T01:00:00Z")

    def test_capture_refuses_page_drift_or_incomplete_curves(self):
        responses = self.capture_data()
        responses["/dividend?page=2"]["page"]["totalElements"] = 3
        with self.fake_download(responses), self.assertRaisesRegex(ValueError, "pages"):
            capture_ace("A", self.folder)
        responses = self.capture_data()
        graph = next(v for v in responses.values() if "dateLabel" in v)
        graph["graphPrices"][1]["rateTick"] = [-1]
        with self.fake_download(responses), self.assertRaisesRegex(ValueError, "chart"):
            capture_ace("A", self.folder)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_file_digest_retrieval_and_origin(self):
        self.read()
        (self.folder / "basket.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "digest"):
            read_ace(self.folder, _CUTOFF)
        with self.assertRaisesRegex(ValueError, "not available"):
            self.read("2026-04-08T09:59:59Z")
        with self.assertRaises(ValueError):
            self.read("2026-04-08T20:00:00")
        self.extra["basket.json"]["retrieved_at"] = "2026-04-07T10:00:00Z"
        with self.assertRaisesRegex(ValueError, "before observation"):
            self.read()
        self.prepare("A")
        self.main["nav.json"]["url"] = self.main["nav.json"]["url"].replace("A01", "P01")
        with self.assertRaisesRegex(ValueError, "source mismatch"):
            self.read()

    def test_wrong_fund_variant_dates_and_pagination(self):
        for record, key, bad in (
            ("overview", "stockCd", "wrong"), ("overview", "stpr", 98), ("overview", "stdDt", 20260409),
            ("product", "baseIndexName", "total return"), ("product", "set_UNIT", 0),
            ("product", "isExistDIVIDENDHistory", False), ("main", "fundCd", "wrong"),
            ("basket", "std_DT", "2026-04-07"), ("nav", "page", {"page": 1, "totalElements": 3}),
            ("dividends", "page", {"page": 1, "totalElements": 2}),
            ("basket", "page", {"page": 1, "totalElements": 3}),
        ):
            with self.subTest(record=record, key=key):
                self.prepare("A")
                getattr(self, record)[key] = bad
                with self.assertRaises(ValueError):
                    self.read()

    def test_duplicate_or_unusable_record(self):
        for record, key, bad in (
            ("nav", "std_DT", "20260407"), ("nav", "fundPrice", None), ("nav", "marketPrice", -2),
            ("basket", "jm_KSC_CD", "002 hk"), ("basket", "std_DT", "2026-04-07"),
            ("basket", "cu_ITEM_CNT", "-1"), ("basket", "val_AM", float("inf")),
            ("basket", "wg", True), ("basket", "wg", -1), ("basket", "wg", 101),
            ("dividends", "fund_CD", "wrong"), ("dividends", "std_DT", "20260409"),
        ):
            with self.subTest(record=record, key=key):
                self.prepare("A")
                field = {"nav": "priceList", "basket": "pdfList", "dividends": "dividendList"}[record]
                getattr(self, record)[field][0][key] = bad
                with self.assertRaises(ValueError):
                    self.read()
