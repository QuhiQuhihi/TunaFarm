"""The optional Windows console uses the same evidence rules as FINOS."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import search


class Console(TestCase):
    def test_default_and_scoped_query(self):
        with patch("builtins.input",side_effect=["AAON",""]):
            self.assertEqual(search.options("cooling")["metric"],"operating_income")
        with redirect_stdout(StringIO()),patch("builtins.input",side_effect=[
                "005930","1","4","10","","2","2026-12-27",""]):
            opts=search.options("재고")
        with patch.object(search.subprocess,"run") as run:
            run.return_value.stdout=b'{}'
            search.search(opts)
        args=run.call_args.args[0]
        for flag in ("--point-in-time","--metric=any","--scope=notes","--through=2026-12-27"):
            self.assertIn(flag,args)
        self.assertFalse(any(arg.startswith("--period") for arg in args))

    def test_missing_cutoff(self):
        with redirect_stdout(StringIO()),patch("builtins.input",side_effect=[
                "005930","1","3","10","","2",""]), self.assertRaises(ValueError):
            search.options("감사의견")

    def test_text_only_and_withheld_reasons(self):
        hit=dict(facts=[dict(issuer_id="00000001",symbol="000010",issuer_name="회사",amount=None,
                            filed="2026-01-02",accession="20260102000001",form="감사보고서")],
                 title="주석",excerpt="이전 연도",url="example",amendment=True,
                 previous="20250102000001",previous_filed="2025-01-02",
                 accounting=dict(scope="OFS",kind="notes",topic="법인세",change="비교 보류"))
        output=StringIO()
        with redirect_stdout(output):
            search.show(dict(matches=[hit],basis="사후"),1)
            search.show(dict(matches=[],basis="시점 확인 불가",withheld=True),1)
        value=output.getvalue()
        self.assertIn("직전 후보",value)
        self.assertIn("법인세",value)
        self.assertIn("시점 확인 불가",value)
        self.assertNotIn("충족한 공시가 없습니다",value)
