"""Project completed research outputs into small, local draft records.

No SDK, network or storage access. The caller supplies trusted turn metadata,
checks each citation against permitted evidence and decides what may be saved.
"""

import json
import re
from datetime import datetime

_FIELDS = ("finding", "hypothesis", "counterargument", "next_check")
NOTE_FORMAT = {
    "type": "json_schema",
    "name": "rebalance_note",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            **{key: {"type": "string"} for key in _FIELDS},
            "source_refs": {"type": "array", "items": {"type": "string"}},
        },
        "required": [*_FIELDS, "source_refs"],
        "additionalProperties": False,
    },
}


def _text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} requires nonempty text")
    return value


def _evidence_number(value: object) -> int:
    if not isinstance(value, str) or not re.fullmatch(r"e[1-9][0-9]*", value):
        raise ValueError("Invalid Trading-R1 evidence ID")
    return int(value[1:])


def trading_r1_ref(session_id: str, record: dict) -> dict:
    """Project a Trading-R1 v0.1.3 EvidenceRecord.to_dict(), scoped to its session.

    Use the inner evidence ID, not the JSONL event ID. recorded_at is the tool
    recording time. The source's observation and availability need separate proof.
    """
    if not isinstance(session_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", session_id):
        raise ValueError("Invalid Trading-R1 session ID")
    if not isinstance(record, dict):
        raise ValueError("Expected a Trading-R1 evidence record")
    number = _evidence_number(record.get("id"))
    inputs = record.get("inputs", [])
    if not isinstance(inputs, (list, tuple)) or any(_evidence_number(i) >= number for i in inputs):
        raise ValueError("Expected links to earlier evidence IDs")
    recorded_at = _text(record.get("recorded_at"), "recorded_at")
    if datetime.fromisoformat(recorded_at).utcoffset() is None:
        raise ValueError("recorded_at requires a time zone")
    run = record.get("run", "")
    if not isinstance(run, str):
        raise ValueError("Expected a Trading-R1 run string")
    return {
        "session_id": session_id,
        "id": record["id"],
        "tool": _text(record.get("tool"), "tool"),
        "inputs": list(inputs),
        "run": run,
        "recorded_at": recorded_at,
    }


def _unique_object(pairs: list[tuple]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON fields in model output")
    return obj


def _final_text(response: dict) -> str:
    if (not isinstance(response, dict) or response.get("status") != "completed"
            or response.get("error") is not None or response.get("incomplete_details") is not None):
        raise ValueError("Expected a completed OpenAI response")
    output = response.get("output")
    if not isinstance(output, list):
        raise ValueError("Expected an OpenAI response output list")
    messages = []
    for item in output:
        if (not isinstance(item, dict) or item.get("status") not in (None, "completed")
                or item.get("type") in (None, "refusal", "error")):
            raise ValueError("Unusable response item")
        if item["type"] == "message":
            messages.append(item)
    if len(messages) != 1 or messages[0].get("role") != "assistant":
        raise ValueError("Expected one assistant message")
    message = messages[0]
    content = message.get("content")
    if (message.get("phase") not in (None, "final_answer")
            or not isinstance(content, list) or len(content) != 1
            or not isinstance(content[0], dict) or content[0].get("type") != "output_text"):
        raise ValueError("Expected one final output_text part")
    return _text(content[0].get("text"), "output_text")


def openbb_note(request: dict, *, response: dict, model: str, prompt_version: str, turn_id: str) -> dict:
    """Accept serialized OpenBB QueryRequest and final OpenAI Responses API result.

    Set text={"format": NOTE_FORMAT} when generating the response. Pass the
    resolved model ID, rather than a request alias if the two differ.
    """
    messages = request.get("messages") if isinstance(request, dict) else None
    if (not isinstance(messages, list) or not messages or not isinstance(messages[-1], dict)
            or messages[-1].get("role") != "human"):
        raise ValueError("Expected an OpenBB request ending in a human message")
    _text(messages[-1].get("content"), "human message")
    result = json.loads(_final_text(response), object_pairs_hook=_unique_object)
    if response.get("model", model) != model:
        raise ValueError("Model ID does not match the response")
    if not isinstance(result, dict) or set(result) != {*_FIELDS, "source_refs"}:
        raise ValueError("Unexpected note fields")
    refs = result["source_refs"]
    if not isinstance(refs, list) or not refs:
        raise ValueError("Expected a nonempty list of source references")
    return {
        "origin": "openbb",
        "model": _text(model, "model"),
        "prompt_version": _text(prompt_version, "prompt_version"),
        "turn_id": _text(turn_id, "turn_id"),
        "response_id": _text(response.get("id"), "response_id"),
        **{key: _text(result[key], key) for key in _FIELDS},
        "source_refs": [_text(ref, "source reference") for ref in refs],
    }
