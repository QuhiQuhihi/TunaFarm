"""Read selected records from a Trading-R1 v0.1.3 local session, without the SDK.

The server supplies a trusted local sessions directory. Only the named file
is opened, read-only. No session discovery, credentials, logs or model calls.
"""

import json
import os
import re
import stat
from pathlib import Path
from typing import NamedTuple

from .adapters import NOTE_FORMAT, trading_r1_ref

_MAX_SESSION = 64 * 1024**2
_MAX_LINE = 3 * 1024**2  # Trading-R1 runtime/session/records.py LINE_MAX
_MAX_ARTIFACT = 8 * 1024**2
_SESSION = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
_TURN = re.compile(r"t[1-9][0-9]{0,15}")
_EVIDENCE = re.compile(r"e[1-9][0-9]{0,15}")


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate Trading-R1 field")
    return obj


def _object(text):
    if isinstance(text, str):
        try:
            value = json.loads(text, object_pairs_hook=_unique)
            if isinstance(value, dict):
                return value
        except (ValueError, RecursionError):
            pass
    raise ValueError("Expected a single Trading-R1 JSON object with unique keys")


def _events(sessions_dir, session_id):
    if (not isinstance(session_id, str) or not _SESSION.fullmatch(session_id)
            or session_id.split(".")[0] in {"con", "prn", "aux", "nul"}
            or re.fullmatch(r"(?:com|lpt)[0-9]", session_id.split(".")[0])):
        raise ValueError("Invalid Trading-R1 session ID")
    if (not isinstance(sessions_dir, (str, Path)) or not str(sessions_dir).strip()
            or str(sessions_dir).startswith(("//", "\\\\"))):
        raise ValueError("Configure a local Trading-R1 sessions directory")
    try:
        directory = Path(sessions_dir)
        if directory.is_symlink() or directory.is_junction():
            raise ValueError("Expected an unlinked Trading-R1 session directory")
        path = directory / f"{session_id}.jsonl"
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= _MAX_SESSION:
            raise ValueError("Expected a regular, nonempty session file up to 64 MiB")
        with path.open("rb") as stream:
            if not os.path.samestat(before, os.fstat(stream.fileno())):
                raise ValueError("Session changed while opening")
            seq = size = 0
            while raw := stream.readline(_MAX_LINE + 1):
                size += len(raw)
                if size > before.st_size or len(raw) > _MAX_LINE or not raw.endswith(b"\n"):
                    raise ValueError("Incomplete, oversized or changing session record")
                event = _object(raw.decode("utf-8"))
                if (type(event.get("seq")) is not int or event["seq"] != seq
                        or event.get("id") != f"e{seq}" or not isinstance(event.get("type"), str)):
                    raise ValueError("Invalid Trading-R1 session sequence")
                if seq == 0:
                    data = event.get("data")
                    client = data.get("client") if isinstance(data, dict) else None
                    if (event["type"] != "session.start" or not isinstance(client, dict)
                            or data.get("format") != "tauric.agent-session/1"
                            or client.get("name") != "trading-r1" or client.get("version") != "0.1.3"):
                        raise ValueError("Expected a Trading-R1 0.1.3 tauric.agent-session/1 log")
                elif event["type"] == "session.start":
                    raise ValueError("More than one Trading-R1 session")
                else:
                    yield event
                seq += 1
            if size != before.st_size or os.fstat(stream.fileno()).st_mtime_ns != before.st_mtime_ns:
                raise ValueError("Trading-R1 session changed during reading")
    except (OSError, UnicodeError):
        raise ValueError("Cannot read the selected local Trading-R1 session") from None


class _Key(NamedTuple):
    artifact_id: str
    turn: str
    run: str | None
    count: int


class _Artifact:
    """Collect exactly one selected, bounded, zero-based JSON artifact."""

    def __init__(self):
        self.parts = {}
        self.size = 0
        self.key = None

    def add(self, event):
        data = event["data"]
        index, count, content = data.get("part"), data.get("parts"), data.get("content")
        key = _Key(data.get("artifact_id"), event.get("turn"), event.get("run"), count)
        if (type(index) is not int or type(count) is not int or not 0 <= index < count <= 64
                or not isinstance(content, str) or index in self.parts
                or not isinstance(key.artifact_id, str) or not key.artifact_id
                or not isinstance(key.turn, str) or not _TURN.fullmatch(key.turn)
                or data.get("media_type") != "application/json"
                or (self.key is not None and self.key != key)):
            raise ValueError("Invalid, duplicate or conflicting Trading-R1 artifact parts")
        try:
            self.size += len(content.encode("utf-8"))
        except UnicodeError:
            raise ValueError("Invalid Trading-R1 artifact text") from None
        if self.size > _MAX_ARTIFACT:
            raise ValueError("Trading-R1 artifact exceeds 8 MiB")
        self.key = key
        self.parts[index] = content

    def read(self):
        if not self.key or len(self.parts) != self.key.count:
            raise ValueError("Missing or incomplete Trading-R1 artifact")
        return _object("".join(self.parts[i] for i in range(len(self.parts))))


def read_evidence(sessions_dir: Path | str, session_id: str, evidence_id: str, *,
                  turn_id: str | None = None) -> dict:
    """Return only the six allowed evidence fields. Event IDs are separate."""
    if not isinstance(evidence_id, str) or not _EVIDENCE.fullmatch(evidence_id):
        raise ValueError("Invalid Trading-R1 evidence ID")
    if turn_id is not None and (not isinstance(turn_id, str) or not _TURN.fullmatch(turn_id)):
        raise ValueError("Invalid Trading-R1 turn ID")
    artifact = _Artifact()
    for event in _events(sessions_dir, session_id):
        _collect_evidence(artifact, event, evidence_id, turn_id)
    return _evidence_ref(session_id, artifact, evidence_id)


def _collect_evidence(artifact, event, evidence_id, turn_id):
    data = event.get("data")
    if (event["type"] == "artifact" and isinstance(data, dict)
            and data.get("kind") == "evidence" and data.get("artifact_id") == evidence_id):
        if turn_id is not None and event.get("turn") != turn_id:
            raise ValueError("Trading-R1 evidence belongs to another turn")
        artifact.add(event)


def _evidence_ref(session_id, artifact, evidence_id):
    record = artifact.read()
    try:
        ref = trading_r1_ref(session_id, record)
    except ValueError:
        raise ValueError("Invalid Trading-R1 evidence metadata") from None
    if (ref["id"] != evidence_id or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", ref["tool"])
            or not re.fullmatch(r"[a-zA-Z0-9_.-]{0,128}", ref["run"])
            or artifact.key.run not in (None, ref["run"]) or len(ref["recorded_at"]) > 40
            or len(ref["inputs"]) > 1024 or any(not _EVIDENCE.fullmatch(i) for i in ref["inputs"])):
        raise ValueError("Invalid or inconsistent Trading-R1 evidence reference")
    return ref


def _note(data):
    # snapshot.py takes trajectory.text, the final report after post-processing.
    trajectory = data.get("trajectory")
    if (data.get("status") != "completed" or data.get("termination") not in ("answer", "budget_report")
            or not isinstance(trajectory, dict) or trajectory.get("error")
            or trajectory.get("termination", data["termination"]) != data["termination"]):
        raise ValueError("Expected a completed Trading-R1 turn")
    note = _object(trajectory.get("text"))
    fields = {"fund_id", "run_id", *NOTE_FORMAT["schema"]["required"]}
    if note.keys() != fields:
        raise ValueError("Unexpected Trading-R1 ETF note fields")
    refs = note["source_refs"]
    if not isinstance(refs, list) or not 1 <= len(refs) <= 128:
        raise ValueError("Expected 1–128 Trading-R1 note references")
    for value in [note[key] for key in fields - {"source_refs"}] + refs:
        if (not isinstance(value, str) or not value.strip() or len(value) > 4096 or "\0" in value
                or re.search(r"[\ud800-\udfff]", value)):
            raise ValueError("Expected nonempty Trading-R1 note text up to 4096 characters")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", note["run_id"]):
        raise ValueError("Invalid Tuna Farm run ID in Trading-R1 note")
    return note


def read_note(sessions_dir: Path | str, session_id: str, turn_id: str, *, evidence_id=None) -> dict:
    """Select one completed turn's structured draft, never the transcript.

    The caller must bind the manager and verify fund_id, run_id and source_refs
    against the selected Tuna Farm record. This reader has no journal access.
    """
    if not isinstance(turn_id, str) or not _TURN.fullmatch(turn_id):
        raise ValueError("Invalid Trading-R1 turn ID")
    if evidence_id is not None and (not isinstance(evidence_id, str) or not _EVIDENCE.fullmatch(evidence_id)):
        raise ValueError("Invalid Trading-R1 evidence ID")
    result = None
    spill = _Artifact()
    evidence = _Artifact()
    for event in _events(sessions_dir, session_id):
        if evidence_id:
            _collect_evidence(evidence, event, evidence_id, turn_id)
        if event.get("turn") != turn_id:
            continue
        data = event.get("data")
        if event["type"] == "artifact" and isinstance(data, dict) and data.get("kind") == "spill":
            # Trading-R1 writes spill parts immediately before their referring event.
            spill.add(event)
            continue
        if event["type"] == "turn.end":
            if result is not None or not isinstance(data, dict):
                raise ValueError("Invalid or ambiguous Trading-R1 turn")
            if data.get("spilled") is True:
                if (not spill.key or spill.key.artifact_id != data.get("artifact")
                        or spill.key.run != event.get("run")):
                    raise ValueError("Missing Trading-R1 turn spill")
                data = spill.read()
            result = _note(data)
        spill = _Artifact()
    if result is None:
        raise ValueError("Missing Trading-R1 turn")
    if evidence_id:
        result["trading_r1"] = _evidence_ref(session_id, evidence, evidence_id)
    return result
