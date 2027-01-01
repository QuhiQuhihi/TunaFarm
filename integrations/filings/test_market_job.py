"""Offline checks for the full market universe, local progress and filtering."""
from hashlib import sha256
from pathlib import Path
import os
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run
import us


class MarketJobTests(TestCase):
    def test_missing_and_related_listings_survive_aggregation(self):
        def row(symbol,key,reason="candidate"):
            return dict(country="KR",symbol=symbol,job=key,reason=reason)
        rows=[row("000010","j"),dict(row("000015","j"),issuer_link="preferred_cik"),
              row("000020","k"),row("000030","l"),row("000040","m"),row("000050","n"),
              row("000060",None,"no_verified_identifier"),row("000070",None,"no_public_archive"),
              row("000080","pending")]
        plan=dict(start="2022-01-03",end="2026-12-24",rev="r",market="m",listings=rows)
        counts={"j":dict(joint=2,text=3,filings=4),"k":dict(joint=0,text=2,filings=2),
                "l":dict(joint=0,text=0,filings=1)}
        report=run.coverage(plan,counts,{"m":"mismatch"},{"n":"failed"})
        self.assertEqual(sum(report["by_listing"]["KR"].values()),len(rows))
        self.assertEqual([r["status"] for r in report["listings"]],
                         ["joint","joint","text_only","facts_only","held","download_failed",
                          "no_verified_identifier","no_public_archive","waiting"])
        self.assertIsNone(report["listings"][-1]["filings"])
        self.assertEqual(report["listings"][1]["issuer_link"],"preferred_cik")

    def test_hash_covers_window_and_content(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ,LOCALAPPDATA=tmp):
            import market_job
            job=dict(country="kr",symbol="000010")
            window=dict(start="2022-01-03",end="2026-12-24")
            base=market_job.fingerprint(job,"v",window)
            self.assertEqual(base,market_job.fingerprint(job,"v",window))
            self.assertNotEqual(base,market_job.fingerprint(job,"v",dict(window,end="2026-12-28")))
            self.assertNotEqual(base,market_job.fingerprint(job,"w",window))
            self.assertNotEqual(base,market_job.fingerprint(dict(job,issuer_id="00001001"),"v",window))

    def test_changed_bytes_never_reach_reader(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ,LOCALAPPDATA=tmp):
            import market_job
            import market_source
            spec=dict(sha=sha256(b"old").hexdigest(),path="dart/panel/000010.parquet",size=3)
            with patch.object(market_source,"ROOT",Path(tmp)):
                file=market_source.target("kr",spec)
                file.parent.mkdir()
                file.write_bytes(b"new")
                with self.assertRaisesRegex(ValueError,"unverified_file"):
                    market_job.load_docs({},dict(country="kr",finance=None,panel=spec))
                with self.assertRaises(ValueError):
                    market_source.target("../kr",spec)
                with self.assertRaises(ValueError):
                    market_source.target("kr",dict(spec,sha="bad"))

    def test_transfer_does_not_follow_untrusted_paths(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ,LOCALAPPDATA=tmp):
            import market_source
            with patch.object(market_source,"ROOT",Path(tmp)):
                fetch=market_source.Fetch(us.REV)
                for name in ("dart/../bad.parquet","https://example.com/unsafe.parquet"):
                    with self.assertRaises(ValueError):
                        fetch.retrieve("kr",dict(path=name,size=3,sha="1"*64))
