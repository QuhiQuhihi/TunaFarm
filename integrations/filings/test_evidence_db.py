"""Exercise version chains, ledger cutoffs and accounting comparisons without a server."""
from datetime import date, datetime, timezone
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


def require(cond, message):
    if not cond:
        raise ValueError(message)


def module(name):
    spec=spec_from_file_location(name,Path(__file__).with_name(name+".py"))
    obj=module_from_spec(spec)
    shim=SimpleNamespace(INDEX={},api=Mock(),encode=str,require=require,sha=Mock())
    with patch.dict(sys.modules,engine=shim):
        spec.loader.exec_module(obj)
    return obj


e=module("evidence_db")
market=module("market_db")
today=date(2025,5,2)
origin=date(2025,3,7)
filing=dict(filed=today,accession="C",release_id="v",issuer_id="A",form="사업보고서")
original=dict(filed=origin,accession="A",amendment=False,original_filed=None)
middle=dict(filed=date(2025,4,1),accession="B",amendment=True,original_filed=origin)


class Amendments(unittest.TestCase):
    def link(self,prior,first=origin):
        return e.link_revision(filing,{"original_filed":first},prior)

    def test_full_chain_and_candidate(self):
        linked=self.link([middle,original])
        self.assertEqual((linked["original"],linked["previous"]),("A","B"))
        candidate=self.link([original],None)
        self.assertEqual(candidate["previous"],"A")
        self.assertNotIn("original",candidate)
        self.assertIn("후보",candidate["version_note"])

    def test_ambiguous_and_conflicting_chains_are_withheld(self):
        for prior in ([],[middle],[dict(original,filed=today)],[middle,middle,original],
                      [dict(middle,original_filed=None),original],
                      [dict(middle,amendment=False),original],
                      [dict(middle,filed=origin),original]):
            with self.subTest(prior=prior):
                self.assertNotIn("previous",self.link(prior))
        self.assertNotIn("previous",self.link([dict(middle,amendment=False),original],None))

    def test_current_alias_and_publication_cutoff(self):
        cutoff=datetime(2025,5,2,tzinfo=timezone.utc)
        sql,values=e.visibility(None,dict(_cutoff=cutoff,through="2025-05-02"),True,None)
        self.assertIn("recorded_at<",sql)
        self.assertNotIn("market_active",sql)
        self.assertIn("exclusion IS NULL",sql)
        self.assertEqual(values,["2025-05-02",False,cutoff])
        sql,values=market.criteria(dict(metric="revenue",unit="USD",_cutoff=cutoff))
        self.assertIn("v.available_at<",sql)
        self.assertIn("v.current_period",sql)
        self.assertIn(cutoff,values)

    def test_prefer_known_amendment_over_pilot_summary_and_hold_conflicts(self):
        con=Mock()
        con.execute.return_value.fetchone.return_value={"t":"market_active"}
        def results(first):
            pilot=dict(facts=[filing],insight={"method":"Codex"},amendment=first)
            new=dict(facts=[filing],insight=None,amendment=True,previous="B")
            with patch.object(market,"search_one",side_effect=([pilot],[new])):
                return market.search(con,"pilot",{"limit":10})
        self.assertEqual(results(None)[0]["previous"],"B")
        self.assertEqual(results(False),[])

    def test_archive_gap_and_time_boundary(self):
        con=Mock()
        self.assertTrue(e.validate_window(con,dict(point_in_time=True)))
        for first,now,expected in ((None,3,False),(1,1,False),(2,3,False),(1,2,True)):
            con.execute.return_value.fetchone.return_value=dict(cutoff=2,ts=now,first_seen=first)
            opts=dict(point_in_time=True,through="2025-05-02")
            self.assertEqual(e.validate_window(con,opts) is None,expected)
            self.assertEqual("_cutoff" in opts,expected)


class Accounting(unittest.TestCase):
    section=dict(kind="audit",topic="감사의견",scope="CFS",topic_key="감사의견",digest="new",
                 preview="제56기(당기) | 연결감사보고서 | 법인 | 감사의견 | 적정의견")
    prev=dict(digest="x",preview="제55기(당기) | 연결감사보고서 | 다른 법인 | 감사의견 | 적정",
              filed=date(2024,3,5),accession="B",period_end=date(2023,12,31),amendment=False,url="example")
    current=dict(prev,filed=today,accession="C",period_end=date(2024,12,31))

    def compare(self,rows,section=None,pit=False):
        con=Mock()
        con.execute.return_value.fetchall.return_value=[self.current,*rows]
        return e.compare(con,"batch","C",section or self.section,filing,pit)

    def test_meaning_and_text_are_separate(self):
        self.assertIn("표기 동일",self.compare([self.prev])["change"])
        row=dict(self.prev,preview=self.prev["preview"]+"의견")
        row["preview"]=row["preview"].replace("적정의견","부적정의견")
        self.assertIn("부적정 → 적정",self.compare([row])["change"])
        row["preview"]+="\n다른 행"
        self.assertIn("미판정",self.compare([row])["change"])
        self.assertIsNone(e.opinion_label(self.prev["preview"].replace("당기","전기")))

    def test_absent_or_ambiguous_topic_blocks_comparison(self):
        missing=dict(self.prev,digest=None,filed=date(2024,6,3),amendment=True,accession="B2")
        self.assertNotIn("previous",self.compare([missing,self.prev]))
        self.assertNotIn("previous",self.compare([self.prev,self.prev]))
        self.assertNotIn("previous",self.compare([self.prev],pit=True))
        for key in (dict(topic="비교연도 · 감사의견"),dict(scope="unknown"),dict(topic_key="")):
            self.assertNotIn("previous",self.compare([self.prev],dict(self.section,**key)))

    def test_latest_fiscal_period_wins_over_late_older_correction(self):
        delayed=dict(self.prev,accession="A",filed=origin,amendment=True,period_end=date(2022,12,31))
        self.assertEqual(self.compare([delayed,self.prev])["previous"],"B")

    def test_number_alone_not_a_topic(self):
        self.assertEqual(e.topic_key("Note 4"),"")
        self.assertEqual(e.topic_key("Note 10 · INCOME TAXES"),"income taxes")
        self.assertEqual(e.topic_key("주석"),"")

    def test_index_chunks_and_missing_ordinal(self):
        def result(ordinals):
            return {"aggregations":{"docs":{"sum_other_doc_count":0,"buckets":[
                {"key":"x","doc_count":sum(ordinals.values()),"sections":{"sum_other_doc_count":0,
                 "buckets":[{"key":key,"doc_count":n} for key,n in ordinals.items()]}}]}}}
        with patch.object(e,"api",return_value=result({1:2,2:1})):
            e.verify_index({"x":2})
        with patch.object(e,"api",return_value=result({1:2,3:1})),self.assertRaises(ValueError):
            e.verify_index({"x":2})
