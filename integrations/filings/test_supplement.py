"""A standalone audit receipt cannot carry a periodic report's financial facts."""
from collections import Counter
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import supplement


class Supplement(unittest.TestCase):
    doc=dict(issuer_id="00123456",symbol="000010",name="공개 기업",
             accession="20260309000123",filed="2026-03-10",raw="raw",
             source_path="dart/allFilings/20260310.parquet",sha256="0"*64,
             source_url="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260309000123",
             form="[기재정정]연결감사보고서 (2025.12)",facts=[{"amount":"other"}])

    def test_boundaries(self):
        for title,kind in (
                ("감사보고서 (2025.12)","감사보고서"),
                ("[기재정정]연결감사보고서 (2025.12)","연결감사보고서"),
                ("감사보고서제출    (2024사업연도)","감사보고서제출"),
                ("기타경영사항(자율공시)  (감사보고서 제출 지연)","감사보고서 제출 지연"),
                ("기타경영사항(자율공시) (감사보고서 제출 연기에 대한 안내)","감사보고서 제출 지연"),
                ("기타경영사항(자율공시) (감사보고서 단순 언급)",None),
                ("주식선물 2단계 가격제한폭 확대요건 도달(하락)",None)):
            self.assertEqual(supplement.classify(title),kind)

    def test_no_borrowing_or_timestamp_inference(self):
        extractor=SimpleNamespace(extract=lambda _:[],period=lambda _:dict(period_end="2025-12-31"))
        counts=Counter()
        item,=supplement.records("kr-00123456",[self.doc],extractor,counts)
        self.assertNotIn("facts",item)
        self.assertNotIn("raw",item)
        self.assertNotIn("original_filed",item)
        self.assertTrue(item["amendment"])
        self.assertEqual(item["filed"],"2026-03-10")
        self.assertEqual(counts["no_passage"],1)
        with self.assertRaises(ValueError):
            supplement.records("kr-00123455",[self.doc],extractor,counts)

    def test_subsidiary_and_unknown_dates(self):
        records=[dict(self.doc,form="감사보고서제출(자회사의 주요경영사항)")]
        extractor=Mock()
        self.assertEqual(supplement.records("kr-00123456",records,extractor,Counter()),[])
        extractor.extract.assert_not_called()
        extractor.period.return_value={"derived_filing":"2026-03-09"}
        with self.assertRaises(ValueError):
            supplement.records("kr-00123456",[self.doc],extractor,Counter())

    def test_market_notice_removed_before_summary(self):
        docs=[{"form":"사이드카 발동"},{"form":"파생상품거래손실발생"},
              {"form":"[기재정정]파생상품거래손실발생"}]
        job=dict(symbol="000010",issuer_id="00123456",country="kr",finance=None,panel=None)
        import market_job
        with patch("market_kr.read",return_value=docs),patch("insights.analyze") as summarize:
            self.assertEqual(market_job.load_docs(dict(start="2025-01-01",end="2025-12-31"),job),docs[1:])
            summarize.assert_called_once_with(docs[1:])
