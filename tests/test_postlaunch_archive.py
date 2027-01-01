import json
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from tuna_farm.ace_disclosure import _FUNDS
from tuna_farm.postlaunch_archive import read


def identity(ticker, day):
    _, isin, strategy, *_ = _FUNDS[ticker]
    return {"fund_id": ticker, "isin": isin, "strategy": strategy, "listing_date": day}


class LaunchArchiveTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.fund = identity("469150", "2023-10-17")
        self.path = self.home / "launch11" / "forecasts" / "469150.json"
        self.record = {
            **self.fund,
            "currency": "KRW",
            "source_ref": "비공개 검토 문서",
            "thesis": "집중도 개선 가설",
            "reject": "위험 증가 시 기각",
            "decided_at": "2023-10-16T23:00:00+09:00",
            "available_at": "2023-10-16T14:59:59Z",
            "aum_basis": "listing_month_plus_n_month_end_krw",
            "return_basis": "first_krw_adjusted_close_to_anniversary_pct",
            "horizons": {
                "3": {"aum": 0},
                "6": {"return_pct": -100.0},
                "12": {"aum": 3_500_000_000, "return_pct": 8.5},
            },
        }

    def write(self, **overrides):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        raw = json.dumps({**self.record, **overrides}, ensure_ascii=False).encode()
        self.path.write_bytes(raw)
        return raw

    def assert_unavailable(self, status="invalid"):
        result = read(self.home, self.fund)
        self.assertEqual(set(result), {"status", "digest", "reason", "horizons"})
        self.assertEqual(result["status"], status)
        self.assertIsNone(result["digest"])
        self.assertEqual(result["horizons"], {})
        self.assertTrue(result["reason"])
        self.assertNotIn("비공개", result["reason"])

    def test_missing_and_valid_passive_are_read_only(self):
        self.assert_unavailable("missing")
        self.assertFalse(self.path.parent.exists())
        raw = self.write()
        result = read(str(self.home), self.fund)
        self.assertEqual(
            result,
            {
                **self.record,
                "status": "valid",
                "reason": "",
                "digest": sha256(raw).hexdigest(),
            },
        )
        self.assertEqual(self.path.read_bytes(), raw)

    def test_active_single_metric_is_not_filled_in(self):
        self.fund = identity("483340", "2024-06-11")
        self.path = self.path.with_name("483340.json")
        forecast = {"3": {"return_pct": 0}}
        self.write(**self.fund, horizons=forecast)
        result = read(self.home, self.fund)
        self.assertEqual(result["horizons"], forecast)
        self.assertEqual(result["strategy"], "active")

    def test_no_cross_fund_or_ambiguous_basis(self):
        for key, value in [
            ("fund_id", "483340"),
            ("isin", _FUNDS["483340"][1]),
            ("listing_date", "2023-10-18"),
            ("strategy", "active"),
            ("currency", "USD"),
            ("return_basis", "NAV"),
            ("aum_basis", "flow"),
            ("thesis", ""),
            ("reject", None),
            ("source_ref", "  "),
            ("source_ref", "a" * 4001),
            ("extra", "비공개"),
        ]:
            with self.subTest(key=key):
                self.write(**{key: value})
                self.assert_unavailable()
        self.write()
        self.fund["fund_id"] = "../469150"
        self.assert_unavailable()

    def test_rejects_late_or_reversed_timestamps(self):
        for stamp in (
            "2023-10-16T15:00:00Z",
            "2023-10-17T00:00:00+09:00",
            "2023-10-16T13:00:00Z",
            "2023-10-16T23:59",
            "2023-10-16T14:10:20-00:00",
            "2023-10-16T23:30:00+08:99",
            0,
            None,
        ):
            with self.subTest(stamp=stamp):
                self.write(available_at=stamp)
                self.assert_unavailable()

    def test_invalid_metrics_withhold_every_period(self):
        for row in (
            {},
            None,
            {"flow": 1},
            {"return_pct": -100.01},
            {"return_pct": True},
            {"return_pct": float("nan")},
            {"return_pct": float("inf")},
            {"aum": -1},
            {"aum": 1.5},
            {"aum": False},
            {"aum": "3"},
            {"aum": 2**53},
        ):
            with self.subTest(row=row):
                self.write(horizons={"3": {"aum": 1}, "6": row})
                self.assert_unavailable()
        for horizons in ({}, {"03": {"aum": 0}}, {"9": {"aum": 1}}, []):
            self.write(horizons=horizons)
            self.assert_unavailable()

    def test_duplicate_nested_fields_and_invalid_or_oversized_files(self):
        valid = self.write()
        for raw in (
            valid.replace(b'"aum": 0', b'"aum": 0, "aum": 2'),
            valid.replace(b'"3":', b'"3": {"aum": 42}, "3":'),
            valid.replace(b'"currency":', b'"currency": "USD", "currency":'),
            valid.replace(b'"reject":', b'"missing":'),
            b"",
            b"\xff",
            b"[]",
            b"[" * 5000,
            valid + b" " * 65536,
        ):
            self.path.write_bytes(raw)
            self.assert_unavailable()
