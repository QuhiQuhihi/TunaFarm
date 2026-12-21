import json
import unittest

from tuna_farm.adapters import NOTE_FORMAT, openbb_note, trading_r1_ref


class TradingR1Tests(unittest.TestCase):
    def setUp(self):
        self.record = {
            "id": "e10", "inputs": ["e2", "e9"], "run": "r4", "tool": "quote",
            "recorded_at": "2026-09-11T14:05:10+00:00",
        }

    def test_session_scoped_reference_only(self):
        source = dict(self.record, payload={"raw": 9}, output="full", args={"ticker": "ZZZ"},
                      provenance={"account": "private"})
        ref = trading_r1_ref("market-1", source)
        self.assertEqual(ref, dict(self.record, session_id="market-1"))
        self.assertIsNot(ref["inputs"], source["inputs"])
        self.assertNotEqual(ref, trading_r1_ref("market-2", source))

    def test_reject_invalid_identity_timestamp_and_lineage(self):
        for session in ("", "../escape", "A", "a" * 65):
            with self.subTest(session=session), self.assertRaises(ValueError):
                trading_r1_ref(session, self.record)
        for fields in (
            {"id": "e0"}, {"id": "e02"}, {"id": "e1.text"}, {"id": 1},
            {"inputs": ["e10"]}, {"inputs": ["e11"]}, {"inputs": ["other:e2"]},
            {"inputs": "e1"}, {"tool": ""}, {"run": 1},
            {"recorded_at": "2026-09-11T10:10:10"}, {"recorded_at": "yesterday"},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                trading_r1_ref("session", self.record | fields)


class OpenBBTests(unittest.TestCase):
    def setUp(self):
        self.note = {
            "finding": "스프레드 확대", "hypothesis": "수급 집중 가능성",
            "counterargument": "장 전체 변동성 증가", "next_check": "유사 종목 비교",
            "source_refs": ["market-1"],
        }
        self.metadata = {"model": "demo-model", "prompt_version": "v1", "turn_id": "t1"}
        self.request = {"messages": [{"role": "ai", "content": "history"},
                                     {"role": "human", "content": "private question"}]}
        self.part = {"type": "output_text", "text": json.dumps(self.note)}
        self.message = {"type": "message", "role": "assistant", "status": "completed",
                        "phase": "final_answer", "content": [self.part]}
        self.response = {
            "status": "completed", "id": "resp_demo", "model": "demo-model",
            "instructions": "private", "output": [
                {"type": "reasoning", "summary": ["private"]},
                {"type": "function_call", "arguments": "private", "status": "completed"},
                self.message,
            ],
        }

    def test_schema_and_metadata_only(self):
        self.assertEqual(NOTE_FORMAT["type"], "json_schema")
        self.assertTrue(NOTE_FORMAT["strict"])
        schema = NOTE_FORMAT["schema"]
        self.assertEqual(set(schema["properties"]), set(self.note))
        self.assertEqual(set(schema["required"]), set(self.note))
        self.assertFalse(schema["additionalProperties"])
        actual = openbb_note(self.request, response=self.response, **self.metadata)
        expected = dict(self.note, **self.metadata, origin="openbb", response_id="resp_demo")
        self.assertEqual(actual, expected)

    def test_reject_missing_human_turn(self):
        for messages in (None, [], [{"role": "user", "content": "Hi"}],
                         [{"role": "human", "content": " "}], self.request["messages"][::-1]):
            with self.subTest(messages=messages), self.assertRaises(ValueError):
                openbb_note({"messages": messages}, response=self.response, **self.metadata)

    def test_reject_unfinished_refused_or_ambiguous_response(self):
        refusal = {"type": "refusal", "refusal": "declined"}
        for fields in (
            {"status": "incomplete"}, {"status": "failed"}, {"error": {"code": 1}},
            {"incomplete_details": {"reason": "max_output_tokens"}}, {"id": ""},
            {"model": "other"}, {"output": []}, {"output": [self.message, self.message]},
            {"output": [dict(self.message, status="incomplete")]},
            {"output": [dict(self.message, phase="commentary")]},
            {"output": [dict(self.message, content=[refusal])]},
            {"output": [dict(self.message, content=[self.part, refusal])]},
            {"output": [dict(self.message, content=[self.part, self.part])]},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                openbb_note(self.request, response=self.response | fields, **self.metadata)

    def test_reject_structured_output_drift(self):
        for raw in (
            "invalid", "[]", "{}", '{"finding":"dup",' + json.dumps(self.note)[1:],
            json.dumps(dict(self.note, prompt="private")),
            json.dumps(dict(self.note, finding=1)),
            json.dumps(dict(self.note, hypothesis=" ")),
            json.dumps(dict(self.note, source_refs=[])),
            json.dumps(dict(self.note, source_refs="market-1")),
            json.dumps(dict(self.note, source_refs=["x", None])),
        ):
            self.part["text"] = raw
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                openbb_note(self.request, response=self.response, **self.metadata)
