"""Malformed JSON must fail at the same boundary without suppressing other results."""
import json
import unittest
from datetime import datetime
from pathlib import Path

from tuna_farm.adapters import openbb_note, trading_r1_ref
from tuna_farm.analysis import analyze
from tuna_farm.attribution import attribute
from tuna_farm.etf import analyze_etf
from tuna_farm.execution import evaluate_execution
from tuna_farm.market import compare_market
from tuna_farm.portfolio import analyze_portfolio


class EngineInputTests(unittest.TestCase):
    def setUp(self):
        sample = Path(__file__).resolve().parents[1] / "examples" / "passive.json"
        self.data = json.loads(sample.read_text(encoding="utf-8"))
        self.cutoff = datetime.fromisoformat(self.data["context"]["as_of"])

    def test_bad_case_fails_but_bad_sections_are_isolated(self):
        for case in ([], {}, {"context": []}):
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, "^expected a case with context$"):
                analyze(case)
        valid = analyze(self.data)
        broken = analyze({**self.data, "etf": None, "portfolio": []})
        self.assertEqual(broken["checks_failed"], {"etf": "expected object", "portfolio": "expected object"})
        self.assertNotIn("portfolio", broken)
        self.assertNotIn("etf", broken)
        for key in ("tracking", "attribution", "index", "market", "execution"):
            self.assertEqual(broken[key], valid[key])

    def test_bad_inputs_preserve_public_errors_and_strict_booleans(self):
        for fn, field, changes, message in (
            (analyze_etf, "etf", None, "etf must be an object"),
            (analyze_etf, "etf", {"snapshots": {}}, "snapshots must be a list"),
            (analyze_etf, "etf", {"snapshots": [None]}, "expected an ETF snapshot object"),
            (compare_market, "market", None, "market must be an object"),
            (compare_market, "market", {"basket": {}}, "basket must be a list"),
            (compare_market, "market", {"observations": [None]}, "invalid security_id in observations"),
            (evaluate_execution, "execution", {"fills_complete": 1}, "fills_complete must be a boolean"),
            (evaluate_execution, "execution", {"orders": {}}, "orders must be a list"),
            (evaluate_execution, "execution", {"fills": [False]}, "invalid row in fills"),
            (attribute, "attribution", {"rows": [None]}, "Invalid security row"),
        ):
            payload = None if changes is None else self.data[field] | changes
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, f"^{message}$"):
                fn(payload, self.cutoff)
        row = self.data["portfolio"]["rows"][0]
        for changes, message in (({"is_cash": 0}, "explicit is_cash boolean required"),
                                 ({"rationale": False}, "rationale must be text")):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, f"^{row['security_id']}: {message}$"):
                analyze_portfolio(self.data["portfolio"] | {"rows": [row | changes]}, self.cutoff, "passive")

    def test_rows_fail_in_source_order(self):
        payload = self.data["execution"] | {"orders": [{"order_id": ""}, None]}
        with self.assertRaisesRegex(ValueError, "^order_id must be a non-empty, trimmed string$"):
            evaluate_execution(payload, self.cutoff)

    def test_optional_field_default_distinguishes_omission_from_null(self):
        evidence = {"id": "e1", "tool": "quote", "recorded_at": self.cutoff.isoformat()}
        self.assertEqual(trading_r1_ref("session", evidence)["run"], "")
        self.assertNotIn("run", evidence)
        with self.assertRaisesRegex(ValueError, "^Expected a Trading-R1 run string$"):
            trading_r1_ref("session", evidence | {"run": None})

    def test_malformed_adapter_data_never_includes_payload_in_errors(self):
        with self.assertRaisesRegex(ValueError, "^Expected a Trading-R1 evidence record$"):
            trading_r1_ref("session", ["private"])
        with self.assertRaisesRegex(ValueError, "^Expected a Trading-R1 run string$"):
            trading_r1_ref("session", {"id": "e1", "recorded_at": self.cutoff.isoformat(), "run": ["private"]})
        with self.assertRaisesRegex(ValueError, "^Expected an OpenAI response output list$"):
            openbb_note({"messages": [{"role": "human", "content": "question"}]},
                        response={"status": "completed", "output": {"private": True}},
                        model="sample", prompt_version="v1", turn_id="t1")
