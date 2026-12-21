"""Native OpenBB commands for the local Tuna Farm connector."""

import json
import os
from http.client import HTTPConnection, HTTPException
from urllib.parse import urlencode

from openbb_core.app.model.command_context import CommandContext
from openbb_core.app.model.obbject import OBBject
from openbb_core.app.router import Router

from . import _pending

router = Router(description="Tuna Farm ETF research on this computer.")
_VIEWS = {
    "summary",
    "holdings",
    "sectors",
    "performance",
    "attribution",
    "etf",
    "rebalance",
    "market",
    "execution",
}


def _request(cc, port, route, *, query=None, note=None):
    settings = cc.system_settings
    if (
        settings.logging_sub_app != "python"
        or not settings.logging_suppress
        or settings.allow_on_command_output
    ):
        raise ValueError(
            "Use an isolated OpenBB Python session with logging and callbacks disabled"
        )
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid connector port")
    path = "/tuna-farm/" + route
    headers = {"Accept": "application/json"}
    if key := os.environ.get("TUNA_FARM_OPENBB_KEY"):
        if not key.isascii() or not key.isprintable() or key != key.strip():
            raise ValueError("Invalid TUNA_FARM_OPENBB_KEY")
        headers["X-API-KEY"] = key
    if query:
        path += "?" + urlencode({k: v for k, v in query.items() if v is not None})
    body = None
    if note is not None:
        body = json.dumps(note, ensure_ascii=False, allow_nan=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    # HTTPConnection neither uses proxy environment variables nor follows redirects.
    conn = HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(
            "POST" if note is not None else "GET", path, body=body, headers=headers
        )
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError(
                f"Tuna Farm HTTP {response.status}. Check the selected run, fields and key"
            )
        result = json.loads(response.read())
    except (OSError, HTTPException, json.JSONDecodeError, UnicodeError):
        raise ValueError("Check the local Tuna Farm connector and port") from None
    finally:
        conn.close()
    return OBBject(results=result)


@router.command
def table(
    cc: CommandContext,
    fund_id: str,
    view: str = "summary",
    run_id: str | None = None,
    port: int = 7789,
) -> OBBject[list[dict]]:
    """Read a selected ETF table from the local Tuna Farm connector."""
    if view not in _VIEWS:
        raise ValueError("Unknown Tuna Farm table")
    return _request(cc, port, view, query={"fund_id": fund_id, "run_id": run_id})


@router.command
def journal(
    cc: CommandContext,
    fund_id: str,
    owner: str | None = None,
    run_id: str | None = None,
    port: int = 7789,
) -> OBBject[list[dict]]:
    """Read an ETF journal with optional manager and run filters."""
    return _request(
        cc,
        port,
        "journal",
        query={"fund_id": fund_id, "owner": owner, "run_id": run_id},
    )


@router.command(methods=["POST"])
def submit(cc: CommandContext, port: int = 7789) -> OBBject[dict]:
    """Append the current openbb_tuna_farm.draft to the selected local journal."""
    note = _pending.get()
    if not note:
        raise ValueError("Call submit inside an openbb_tuna_farm.draft context")
    return _request(cc, port, "notes", note=note)
