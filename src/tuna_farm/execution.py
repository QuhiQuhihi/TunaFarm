"""Post-trade review of a frozen order list and time-stamped fills."""

from datetime import datetime
from fractions import Fraction
from math import isfinite


def _text(row: dict, key: str) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"{key} must be a non-empty, trimmed string")
    return value


def _amount(row: dict, key: str, *, allow_zero: bool = False) -> Fraction:
    # Keep decimal quantities and cash exact through aggregation, including overfill checks.
    value = row.get(key)
    if type(value) not in (float, int) or (isinstance(value, float) and not isfinite(value)):
        raise ValueError(f"{key} must be a finite number")
    if value < 0 or (not allow_zero and value == 0):
        raise ValueError(f"invalid {key}")
    return Fraction(str(value))


def _timestamp(row: dict, key: str) -> datetime:
    stamp = _text(row, key)
    if "T" not in stamp:
        raise ValueError(f"{key} requires an ISO 8601 timestamp")
    value = datetime.fromisoformat(stamp)
    if value.utcoffset() is None:
        raise ValueError(f"{key} requires a time zone")
    return value


def _records(data: dict, key: str):
    records = data.get(key)
    if not isinstance(records, list):
        raise ValueError(f"{key} must be a list")
    for row in records:
        if not isinstance(row, dict):
            raise ValueError(f"invalid row in {key}")
        yield row


def _read_orders(data: dict, currency: str) -> dict:
    orders = {}
    for order in _records(data, "orders"):
        order_id = _text(order, "order_id")
        if order_id in orders:
            raise ValueError(f"duplicate order_id: {order_id}")
        if order.get("currency", currency) != currency:
            raise ValueError("inconsistent order currency")
        side = _text(order, "side")
        if side not in ("buy", "sell"):
            raise ValueError("side must be buy or sell")
        quantity = _amount(order, "quantity")
        reference = _amount(order, "reference_price")
        estimate = _amount(order, "estimated_cost_bps", allow_zero=True)
        orders[order_id] = {
            "order_id": order_id, "security_id": _text(order, "security_id"),
            "side": side, "quantity": quantity, "reference_price": reference,
            "estimated_cost_bps": estimate, "reference_notional": quantity * reference,
            "estimated_cost": quantity * reference * estimate / 10_000,
            "filled_quantity": 0, "filled_reference_notional": 0,
            "matched_estimated_cost": 0, "slippage": 0, "fees": 0, "realized_cost": 0,
        }
    return orders


def _apply_fills(data: dict, orders: dict, currency: str, as_of: datetime) -> int:
    seen = set()
    excluded = 0
    frozen = _timestamp(data, "estimate_frozen_at")
    if frozen > as_of or _timestamp(data, "reference_available_at") > as_of:
        raise ValueError("estimates, order references or NAV not available at cutoff")
    for fill in _records(data, "fills"):
        available = _timestamp(fill, "available_at")
        if available > as_of:
            excluded += 1
            continue
        executed = _timestamp(fill, "executed_at")
        if frozen >= executed:
            raise ValueError("cost rates must be frozen before the first fill")
        if available < executed:
            raise ValueError("fill available before execution")
        fill_id = _text(fill, "fill_id")
        if fill_id in seen:
            raise ValueError(f"duplicate fill_id: {fill_id}")
        seen.add(fill_id)
        order = orders.get(_text(fill, "order_id"))
        if order is None:
            raise ValueError("fill has no matching order")
        if fill.get("currency", currency) != currency:
            raise ValueError("inconsistent fill currency")
        if fill.get("security_id", order["security_id"]) != order["security_id"]:
            raise ValueError("fill security_id differs from order")
        if fill.get("side", order["side"]) != order["side"]:
            raise ValueError("fill side differs from order")
        quantity = _amount(fill, "quantity")
        price = _amount(fill, "price")
        fees = _amount(fill, "fees", allow_zero=True)
        order["filled_quantity"] += quantity
        if order["filled_quantity"] > order["quantity"]:
            raise ValueError(f"overfilled order: {order['order_id']}")

        sign = 1 if order["side"] == "buy" else -1
        reference = order["reference_price"]
        notional = quantity * reference
        order["filled_reference_notional"] += notional
        order["matched_estimated_cost"] += notional * order["estimated_cost_bps"] / 10_000
        order["slippage"] += sign * quantity * (price - reference)
        order["fees"] += fees
        # Reconcile the change in net cash consumed against slippage and explicit fees.
        order["realized_cost"] += (sign * quantity * price + fees) - sign * notional
    return excluded


def _report(row: dict, nav: Fraction, complete: bool) -> dict:
    filled = row["filled_reference_notional"]
    total = row["reference_notional"]
    if "quantity" in row:
        row["unfilled_quantity"] = row["quantity"] - row["filled_quantity"] if complete else None
        if not filled and not complete:
            row["filled_quantity"] = None
    row["coverage_pct"] = 100 * filled / total if total and (complete or filled) else None
    if not filled:
        if not complete:
            row["filled_reference_notional"] = None
        for key in ("matched_estimated_cost", "slippage", "fees", "realized_cost"):
            row[key] = None
    row["cost_variance"] = row["realized_cost"] - row["matched_estimated_cost"] if filled else None
    row["reconciliation_residual"] = (
        row["realized_cost"] - row["slippage"] - row["fees"] if filled else None
    )
    if row["reconciliation_residual"]:
        raise ValueError("execution costs do not reconcile")
    for key in ("estimated_cost", "matched_estimated_cost", "realized_cost", "cost_variance"):
        row[key + "_nav_bps"] = 10_000 * row[key] / nav if row[key] is not None else None
    for key, value in row.items():
        if isinstance(value, Fraction):
            try:
                number = float(value)
            except OverflowError as exc:
                raise ValueError(f"{key} exceeds numeric range") from exc
            if number == 0 and value:
                raise ValueError(f"{key} below numeric range")
            row[key] = number
    return row


def evaluate_execution(data: dict, as_of: datetime) -> dict:
    """Use common-currency spot prices and quantities. Positive costs are adverse.

    The all-in estimate is applied to reference notional. Only observed fills
    enter matched costs. A partial feed cannot establish the outstanding balance.
    The caller supplies the frozen orders, reference marks and NAV known at cutoff.
    """
    if not isinstance(data, dict) or not isinstance(as_of, datetime) or as_of.utcoffset() is None:
        raise ValueError("execution needs an object and a time-zone-aware cutoff")
    currency = _text(data, "currency")
    if not (len(currency) == 3 and currency.isascii() and currency.isalpha() and currency.isupper()):
        raise ValueError("currency must be three uppercase letters")
    nav = _amount(data, "nav")
    benchmark = _text(data, "benchmark")
    if not isinstance(data.get("fills_complete"), bool):
        raise ValueError("fills_complete must be a boolean")

    orders = _read_orders(data, currency)
    excluded = _apply_fills(data, orders, currency, as_of)
    complete = data["fills_complete"] and not excluded
    totals = {
        key: sum(order[key] for order in orders.values())
        for key in ("reference_notional", "filled_reference_notional", "estimated_cost",
                    "matched_estimated_cost", "slippage", "fees", "realized_cost")
    }
    if not orders:
        status = "no_orders"
    elif not complete:
        status = "unverified"
    elif totals["filled_reference_notional"] != totals["reference_notional"]:
        status = "partial"
    else:
        status = "complete"
    return {
        "currency": currency, "nav": data["nav"], "benchmark": benchmark,
        "estimate_frozen_at": data["estimate_frozen_at"],
        "reference_available_at": data["reference_available_at"],
        "status": status, "fills_complete": complete, "excluded_fills": excluded,
        "orders": [_report(order, nav, complete) for order in orders.values()],
        "totals": _report(totals, nav, complete),
    }
