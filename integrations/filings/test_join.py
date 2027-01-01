"""Offline checks for US fiscal periods, identity and section boundaries."""

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]/"src"))
sys.path.insert(0, str(HERE))
import panel
import us_facts


class Statements(unittest.TestCase):
    ref = dict(issuer_id="0000000123", filed="2026-08-06", accession="0000000123-26-000012")
    raw = dict(report_date="2026-06-30", form="10-Q", taxonomy="us-gaap")

    def facts(self, concept="Assets", **overrides):
        record = dict(accn=self.ref["accession"], filed=self.ref["filed"], form="10-Q",
                      end=self.raw["report_date"], val=4000)
        record.update(overrides)
        doc = {"cik":123, "facts":{"us-gaap":{concept:{"units":{"USD":[record]}}}}}
        return list(us_facts.selected(doc,self.ref,self.raw,"f"*64))

    def test_balance_is_an_instant(self):
        row, = self.facts()
        self.assertEqual((row["period_kind"], row["period_start"]),("instant","2026-06-30"))
        with self.assertRaises(ValueError):
            self.facts(start="2026-01-01")

    def test_no_prior_period_or_cross_filing_join(self):
        self.assertEqual(self.facts(end="2025-06-30"),[])
        self.assertEqual(self.facts(accn="0000000123-26-000011"),[])
        with self.assertRaises(ValueError):
            self.facts(filed="2026-08-05")

    def test_cash_flow_sign_and_period(self):
        for start,kind in (("2026-01-01","six_month"), ("2026-04-01","quarter")):
            row, = self.facts("NetCashProvidedByUsedInOperatingActivities", start=start, val=-91)
            self.assertEqual((row["period_kind"],row["value"]),(kind,"-91"))


class Panel(unittest.TestCase):
    docs = {"A":{"symbol":"XYZ","form":"10-Q","source_url":"https://www.sec.gov/"}}
    line = ("A","XYZ","10-Q",4,"Discussion","Example")

    def test_keep_sequence(self):
        parts,bad = panel.merge(self.docs,[self.line,(*self.line[:3],6,"Discussion","Next")])
        self.assertFalse(bad)
        self.assertEqual(parts["A"],[{"title":"Discussion","text":"Example\nNext","blocks":[4,6]}])

    def test_withhold_on_conflict(self):
        for key,value in ((1,"OTHER"), (2,"10-Q/A"), (3,4)):
            row = list(self.line)
            row[3] = 6
            row[key] = value
            parts,bad = panel.merge(self.docs,[self.line,row])
            self.assertEqual(parts,{})
            self.assertIn("A",bad)

    def test_missing_document(self):
        self.assertEqual(panel.merge(self.docs,[]),({},{"A":"missing_text"}))
