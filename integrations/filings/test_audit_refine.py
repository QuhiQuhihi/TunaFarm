"""Offline tests. Set TUNA_TEST_AUDIT_CACHE=1 to also check pinned local public panels."""

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import unittest

if __package__:
    from . import audit_refine, audit_sections
else:
    import audit_refine
    import audit_sections


def _opinion(body, **fields):
    return dict(dict(kind="audit", topic="감사의견", scope="CFS",
                     title="Item 8. Financial Statements · 원문 블록 42", text=body), **fields)


OPINION = ("We have audited the accompanying financial statements. "
           "In our opinion, the statements present fairly the situation described. ")
LAW = ("These financial statements are the responsibility of management. "
       "Our responsibility is to express an opinion based on our work. "
       "We conducted our audits in accordance with the standards of the PCAOB. "
       "We believe this work establishes a reasonable basis for our opinion. ")
DEFINITION = ("Critical audit matter The critical audit matter communicated below was difficult. "
              "Its disclosure does not alter the opinion on the accounts to which it relates. ")
CONCERN = ("Going concern The accompanying financial statements assume that the company will "
           "continue as a going concern. Management has described substantial doubt in Note 2. ")


class Refinement(unittest.TestCase):
    def check(self, item, topics):
        saved = deepcopy(item)
        rows = audit_refine.refine(item)
        self.assertEqual([row["topic"] for row in rows], topics)
        self.assertEqual(saved, item)
        self.assertEqual("".join(row["text"] for row in rows), item["text"])
        for row in rows:
            self.assertEqual(row["title"], item["title"])
            self.assertEqual(row["scope"], item["scope"])
            self.assertEqual(audit_refine.refine(row), [row])
        return rows

    def test_case_and_spacing_preserved(self):
        text = OPINION + "\n  BASIS FOR OPINION " + LAW + DEFINITION + "Inventory valuation was tested."
        sections = self.check(_opinion(text), ["감사의견", "감사인 책임", "핵심감사사항 정의", "핵심감사사항"])
        self.assertEqual([s["kind"] for s in sections], ["audit", "boilerplate", "boilerplate", "audit"])
        self.assertNotIn("Inventory", sections[2]["text"])
        self.assertIn("Inventory", sections[3]["text"])

    def test_cam_inside_existing_standard_block(self):
        text = "Basis for Opinion " + LAW + DEFINITION + "Valuation of contingent liabilities."
        rows = self.check(_opinion(text, topic="감사인 책임", kind="boilerplate"),
                          ["감사인 책임", "핵심감사사항 정의", "핵심감사사항"])
        self.assertEqual(rows[-1]["kind"], "audit")

    def test_modified_basis_is_never_deemed_boilerplate(self):
        for label in ("Qualified Opinion", "Adverse Opinion", "Disclaimer of Opinion"):
            with self.subTest(label=label):
                text = (OPINION + "Basis for " + label + " The inventories were misstated. " + LAW)
                rows = self.check(_opinion(text), ["감사의견", "의견변형사유", "감사인 책임"])
                self.assertIn("misstated", rows[1]["text"])
                self.assertEqual(rows[1]["kind"], "audit")
                self.assertNotIn("misstated", rows[2]["text"])

    def test_modified_and_separately_titled_standard_basis(self):
        text = (OPINION + "Basis for a qualified opinion Material adjustments were omitted. "
                "Basis for Opinion " + LAW)
        self.check(_opinion(text), ["감사의견", "의견변형사유", "감사인 책임"])

    def test_going_concern_is_not_a_qualification(self):
        text = OPINION + CONCERN + "Basis for opinion " + LAW
        rows = self.check(_opinion(text, topic="계속기업"), ["감사의견", "계속기업", "감사인 책임"])
        self.assertIn("substantial doubt", rows[1]["text"])

    def test_negative_finding_is_not_lost(self):
        text = (OPINION + "Basis for opinion " + LAW +
                "Critical audit matters Critical audit matters are reported to the audit committee. "
                "We determined that there are no critical audit matters.")
        rows = self.check(_opinion(text), ["감사의견", "감사인 책임", "핵심감사사항 정의", "핵심감사사항"])
        self.assertIn("no critical audit matters", rows[-1]["text"])

    def test_ambiguous_or_unrelated_passages_unchanged(self):
        for row in [
            _opinion("제8기 | 연결감사보고서 | 감사인 | 감사의견 | 적정의견"),
            _opinion(OPINION + "Basis for Opinion " + LAW, kind="notes", topic="Note 4"),
            _opinion(OPINION + "See Basis for Qualified Opinion in an earlier report."),
            _opinion(OPINION + "Basis for opinion " + LAW + "There is substantial doubt about the company."),
            _opinion(OPINION + "Basis for opinion " + LAW + "Basis for opinion " + LAW),
            _opinion(OPINION + "Basis for opinion The company restated its financial statements."),
            _opinion(OPINION + "Critical audit matters The following topic is unclear."),
            _opinion("See also the financial statements. Basis for opinion " + LAW),
            _opinion(OPINION + "Basis for opinion " + LAW + "Critical audit matters"),
        ]:
            with self.subTest(text=row["text"][:85]):
                self.assertEqual(audit_refine.refine(row), [row])


@unittest.skipUnless(os.environ.get("TUNA_TEST_AUDIT_CACHE") == "1", "Requires pinned local public panels")
class PublicPanels(unittest.TestCase):
    def test_real_aaon_and_qmco(self):
        root = Path(os.environ["LOCALAPPDATA"]) / "Tuna Farm/Filings/market"
        jobs = json.loads((root / "plan.json").read_bytes())["jobs"]
        for symbol, acc, concern in [
                ("AAON", "0000824142-26-000005", False), ("AAON", "0000824142-24-000030", False),
                ("QMCO", "0000709283-24-000014", True)]:
            with self.subTest(acc=acc):
                job = next(j for j in jobs if j["symbol"] == symbol and j["country"] == "us")
                digest = job["panel"]["sha"]
                path = root / "us" / (digest + ".parquet")
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)
                rows = audit_sections.read("us", symbol, job["issuer_id"], path, {acc})[acc]
                result = [piece for row in rows for piece in audit_refine.refine(row)]
                self.assertEqual("".join(s["text"] for s in result), "".join(s["text"] for s in rows))
                by_topic = {s["topic"]: s for s in result}
                self.assertEqual(by_topic["감사인 책임"]["kind"], "boilerplate")
                self.assertEqual(by_topic["핵심감사사항 정의"]["kind"], "boilerplate")
                self.assertEqual(by_topic["핵심감사사항"]["kind"], "audit")
                self.assertNotIn("basis for opinion", by_topic["감사의견"]["text"].lower())
                self.assertEqual("계속기업" in by_topic, concern)
                if acc == "0000824142-24-000030":
                    self.assertIn("no critical audit matters", by_topic["핵심감사사항"]["text"].lower())


if __name__ == "__main__":
    unittest.main()
