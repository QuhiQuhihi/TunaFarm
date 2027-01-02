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
_RESEARCH_PORT = 7798
_RESEARCH_KEY = "TUNA_FARM_RESEARCH_READER_KEY"
_LEGACY_KEYS = {
    "history": "TUNA_FARM_OPENBB_KEY",
    "funds": "TUNA_FARM_FUNDS_KEY",
    "rebalance": "TUNA_FARM_REBALANCE_KEY",
    "desk": "TUNA_FARM_OPENBB_KEY",
}
_LEGACY_PORTS = {
    7789: "desk",
    7791: "desk",
    7793: "history",
    7794: "funds",
    7796: "rebalance",
}
_STAGES = ("forecast", "announcement", "implementation", "post", "monitor")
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


def _valid_id(value):
    return isinstance(value, str) and bool(value) and value.strip() == value


def _check_rebalance(result, query):
    if (
        not isinstance(result, dict)
        or result.get("fund_id") != query["fund_id"]
        or not _valid_id(result.get("run_id"))
    ):
        raise ValueError(
            "Unexpected fund or run from the Tuna Farm rebalance connector"
        )
    if "stage" in query:
        if (
            result.get("stage") != query["stage"]
            or result.get("data_kind") not in ("synthetic", "historical")
            or not _valid_id(result.get("case_id"))
            or not isinstance(result.get("result"), dict)
        ):
            raise ValueError("Unexpected rebalance stage or case")
    elif (
        result.get("data_kind") != "historical"
        or result.get("retrospective_only") is not True
        or result.get("strategy") not in ("passive", "active")
    ):
        raise ValueError("Unexpected ACE rebalance evidence")


def _headers(port, service):
    if port == _RESEARCH_PORT:
        if service not in {"history", "funds", "rebalance"}:
            raise ValueError("Research accepts only history, fund and rebalance reads")
        credential = _RESEARCH_KEY
    else:
        if _LEGACY_PORTS.get(port, service) != service:
            raise ValueError("Wrong connector port for the selected service")
        credential = _LEGACY_KEYS[service]

    headers = {"Accept": "application/json"}
    key = os.environ.get(credential)
    if not key:
        if service != "desk":
            raise ValueError(f"Set {credential} for this connector")
        return headers
    if not key.isascii() or not key.isprintable() or key != key.strip():
        raise ValueError(f"Invalid {credential}")
    if key == os.environ.get(_RESEARCH_KEY) and any(
        key == os.environ.get(name) for name in _LEGACY_KEYS.values()
    ):
        raise ValueError("Use a separate Research reader key")
    headers["X-API-KEY"] = key
    return headers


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
    # The desk's "rebalance" table is distinct from "rebalance/stage".
    service = route.split("/", 1)[0] if "/" in route else "desk"
    historical = service == "history"
    funds = service == "funds"
    rebalance = service == "rebalance"
    if service != "desk" and note is not None:
        raise ValueError("Research connectors are read-only")
    if (funds or rebalance) and any(
        not _valid_id(value)
        for key, value in query.items()
        if key != "run_id" or value is not None
    ):
        raise ValueError("Invalid fund or run identifier")
    headers = _headers(port, service)
    params = {k: v for k, v in (query or {}).items() if v is not None}
    if params:
        path += "?" + urlencode(params)
    body = None
    if note is not None:
        body = json.dumps(note, ensure_ascii=False, allow_nan=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    # HTTPConnection neither uses proxy environment variables nor follows redirects.
    conn = HTTPConnection("127.0.0.1", port, timeout=30 if historical else 10)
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
    if historical and (
        not isinstance(result, dict)
        or result.get("data_kind") != "historical"
        or not result.get("snapshot_id")
        or not result.get("audit_id")
        or (query and query.get("audit_id") and result["audit_id"] != query["audit_id"])
    ):
        raise ValueError("Unexpected historical release from the Tuna Farm connector")
    if funds and (
        not isinstance(result, dict)
        or result.get("data_kind") != "historical"
        or not result.get("run_id")
        or (query.get("run_id") and result["run_id"] != query["run_id"])
        or (route == "funds/summary" and not isinstance(result.get("funds"), list))
        or ("fund_id" in query and result.get("fund_id") != query["fund_id"])
    ):
        raise ValueError("Unexpected fund or run from the Tuna Farm monitor")
    if rebalance:
        _check_rebalance(result, query)
    return OBBject(results=result)


@router.command
def rebalance_evidence(
    cc: CommandContext,
    fund_id: str,
    port: int = _RESEARCH_PORT,
) -> OBBject[dict]:
    """Read retrospective evidence from the ACE run attached to a rebalance."""
    return _request(cc, port, "rebalance/evidence", query={"fund_id": fund_id})


@router.command
def rebalance_stage(
    cc: CommandContext,
    fund_id: str,
    stage: str = "forecast",
    port: int = _RESEARCH_PORT,
) -> OBBject[dict]:
    """Read a forecast, announcement, implementation, post or monitor stage."""
    if stage not in _STAGES:
        raise ValueError("Unknown rebalance stage")
    return _request(
        cc, port, "rebalance/stage", query={"fund_id": fund_id, "stage": stage}
    )


@router.command
def fund_summary(
    cc: CommandContext,
    run_id: str | None = None,
    port: int = _RESEARCH_PORT,
) -> OBBject[dict]:
    """Read the available funds and status of a local fund-monitor run."""
    return _request(cc, port, "funds/summary", query={"run_id": run_id})


@router.command
def fund_positions(
    cc: CommandContext,
    fund_id: str,
    run_id: str | None = None,
    port: int = _RESEARCH_PORT,
) -> OBBject[dict]:
    """Read dated position evidence and unresolved checks for a fund."""
    return _request(
        cc, port, "funds/positions", query={"fund_id": fund_id, "run_id": run_id}
    )


@router.command
def fund_nav(
    cc: CommandContext,
    fund_id: str,
    run_id: str | None = None,
    port: int = _RESEARCH_PORT,
) -> OBBject[dict]:
    """Read NAV history and available benchmark comparisons for a fund."""
    return _request(cc, port, "funds/nav", query={"fund_id": fund_id, "run_id": run_id})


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


@router.command
def history_quality(
    cc: CommandContext,
    issue: str = "gap",
    page: int = 1,
    audit_id: str | None = None,
    port: int = _RESEARCH_PORT,
) -> OBBject[dict]:
    """Read historical release coverage and one page of quality exceptions."""
    return _request(
        cc,
        port,
        "history/quality",
        query={"issue": issue, "page": page, "audit_id": audit_id},
    )


@router.command
def history_market(
    cc: CommandContext,
    market: str = "KR",
    date: str | None = None,
    filter: str = "attention",
    search: str | None = None,
    page: int = 1,
    audit_id: str | None = None,
    port: int = _RESEARCH_PORT,
) -> OBBject[dict]:
    """Read the ETF volume screen for a KR or US exchange session."""
    return _request(
        cc,
        port,
        "history/market",
        query={
            "market": market,
            "date": date,
            "filter": filter,
            "search": search,
            "page": page,
            "audit_id": audit_id,
        },
    )


@router.command
def history_security(
    cc: CommandContext,
    listing: str = "3011",
    date: str | None = None,
    audit_id: str | None = None,
    port: int = _RESEARCH_PORT,
) -> OBBject[dict]:
    """Inspect an ETF or stock by listing ID or exact SYMBOL.MIC identifier."""
    return _request(
        cc,
        port,
        "history/security",
        query={"listing": listing, "date": date, "audit_id": audit_id},
    )


@router.command(methods=["POST"])
def submit(cc: CommandContext, port: int = 7789) -> OBBject[dict]:
    """Append the current openbb_tuna_farm.draft to the selected local journal."""
    note = _pending.get()
    if not note:
        raise ValueError("Call submit inside an openbb_tuna_farm.draft context")
    return _request(cc, port, "notes", note=note)
