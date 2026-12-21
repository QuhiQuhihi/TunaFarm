"""Short-lived draft for the local Python client."""

from contextlib import contextmanager
from contextvars import ContextVar

_pending = ContextVar("tuna_farm_draft", default=None)


@contextmanager
def draft(*, fund_id: str, run_id: str, **fields):
    """Keep note text and Trading-R1 identifiers outside OpenBB command metadata."""
    allowed = {
        "source_refs",
        "finding",
        "hypothesis",
        "counterargument",
        "next_check",
        "session_id",
        "turn_id",
        "evidence_id",
    }
    if not fields or fields.keys() - allowed:
        raise ValueError("Supply a manual draft or a Trading-R1 session and turn")
    data = {"fund_id": fund_id, "run_id": run_id, "save_note": True, **fields}
    token = _pending.set(data)
    try:
        yield
    finally:
        _pending.reset(token)
        data.clear()
