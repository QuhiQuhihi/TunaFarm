"""Offline controls for KRX form matching and preservation of issuer filings."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import duckdb

if __package__:
    from .notice_check import audit, controls
    from .notice_filter import exclusion_reason
else:
    from notice_check import audit, controls
    from notice_filter import exclusion_reason


class Notices(unittest.TestCase):
    def test_kind_controls(self):
        examples = controls()
        self.assertEqual(len(examples), 13)
        for item in examples:
            code, title = item["form"], item["title"]
            with self.subTest(form=code):
                self.assertTrue(item["url"].endswith("/" + code + ".htm"))
                self.assertEqual(exclusion_reason("", code), item["reason"])
                self.assertEqual(exclusion_reason(code + "_" + title), item["reason"])
                self.assertIsNone(exclusion_reason("[기재정정]" + title, code))
                self.assertIsNone(exclusion_reason("파생상품거래손실발생", code))
                if code in ("70873", "70874"):
                    self.assertIsNone(exclusion_reason(title))
                else:
                    self.assertEqual(exclusion_reason(title), item["reason"])

    def test_market_titles(self):
        for title, result in [
            ("코스닥시장 매도 사이드카 발동 해제", "sidecar"),
            ("유가증권시장 매수 사이드카（Ｓｉｄｅ　ｃａｒ） 발동", "sidecar"),
            ("프로그램 매수호가 일시 효력정지 (사이드카 발동)", "sidecar"),
            ("프로그램매매호가 효력정지(사이드카) 해제", "sidecar"),
            ("주식선물ㆍ옵션 2단계 가격제한폭 확대요건 도달(하락)", "futures_price_limit"),
            ("코스피200선물 가격제한폭 확대 공지", "futures_price_limit"),
            ("주식선물 거래한도 조정 안내", "futures_trading_limit"),
            ("선물 거래한도 변경", "futures_trading_limit"),
            ("파생상품시장 주식선물·옵션 호가한도수량 조정", "futures_trading_limit"),
            ("코스닥150선물 미결제약정수량 제한 변경", "futures_open_interest"),
            ("주식선물 미결제약정수량 조정", "futures_open_interest"),
        ]:
            with self.subTest(title=title):
                self.assertEqual(exclusion_reason(title), result)
                self.assertEqual(exclusion_reason("", title), result)

    def test_keep_issuer_disclosures_notes_and_conflicting_forms(self):
        for title, form in [
            ("파생상품거래손실발생", ""), ("[기재정정]파생상품거래손실발생", ""),
            ("파생상품거래손실발생(자회사의 주요경영사항)", ""),
            ("회계처리기준위반행위로인한증권선물위원회의검찰고발등", ""),
            ("유가증권시장 매수 사이드카 발동 관련 투자유의 안내", ""),
            ("주식선물 거래한도 변경에 따른 손실 위험", ""),
            ("주식선물 투자 결정", ""), ("선물거래 위험회피 회계 주석", ""),
            ("주석 - 미결제약정수량 조정", ""), ("파생상품 미결제약정", ""),
            ("거래한도 변경", ""), ("선물", ""), ("가격제한폭 확대", ""),
            ("[정정]주식선물 미결제약정수량 조정", ""),
            ("주식선물 미결제약정수량 조정", "사업보고서"),
            ("주식선물 거래한도 변경", "11011"),
            ("사이드카 해제", "74029"), ("사이드카 해제", "정정신고"),
            ("주식선물 투자유의 안내", "70873"), ("투자유의 안내", "70874"),
            ("", "11013"), ("", ""), (None, None),
        ]:
            with self.subTest(title=title, form=form):
                self.assertIsNone(exclusion_reason(title, form))

    def test_catalog_boundaries_and_duplicate_receipts(self):
        with TemporaryDirectory() as folder, duckdb.connect() as db:
            path = Path(folder) / "list.parquet"
            db.execute("CREATE TABLE t(date VARCHAR, reportName VARCHAR, rceptNo VARCHAR, deleted BOOL)")
            db.executemany("INSERT INTO t VALUES (?,?,?,?)", [
                ("20220102", "사이드카 발동", "before", False),
                ("20220103", "사이드카 발동", "start", False),
                ("20220104", "사이드카 발동", "deleted", True),
                ("20220105", "파생상품거래손실발생", "loss", False),
                ("20220106", "파생상품거래손실발생 ", "loss2", False),
                ("20261224", "[기재정정]파생상품거래손실발생", "end", False),
                ("20261225", "주식선물 거래한도 변경", "after", False),
            ])
            db.table("t").write_parquet(str(path))
            stats = audit(path, "2022-01-03", "2026-12-24")
            self.assertEqual(stats["by_reason"], {"sidecar": 1})
            self.assertEqual(stats["retained"], 3)
            self.assertEqual(stats["distinct_titles"], 4)
            self.assertEqual(stats["distinct_trimmed_titles"], 3)
            self.assertEqual(stats["title_mentions"]["derivative_losses"], 3)
            self.assertEqual(stats["title_mentions"]["amended_losses"], 1)
            db.execute("INSERT INTO t SELECT * FROM t WHERE rceptNo = 'start'")
            db.table("t").write_parquet(str(path))
            with self.assertRaises(ValueError):
                audit(path, "2022-01-03", "2026-12-24")
