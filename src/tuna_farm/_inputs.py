"""Validate decoded JSON at the engine boundary, without coercing values."""

from collections.abc import Iterator
from typing import TypeVar

_T = TypeVar("_T")


class InputShapeError(ValueError):
    """A decoded document violates the schema, distinct from a Python calling error."""


def json_object(value: object, message: str = "expected object") -> dict:
    if not isinstance(value, dict):
        raise InputShapeError(message)
    return value


def json_field(record: dict, key: str, kind: type[_T], message: str, *, default: _T | None = None) -> _T:
    """Apply a default only for an absent field. An explicit null still fails."""
    value = record.get(key, default)
    if not isinstance(value, kind):
        raise InputShapeError(message)
    return value


def object_rows(record: dict, key: str, *, row_error: str | None = None) -> Iterator[dict]:
    """Validate one row at a time so a later malformed row cannot mask an earlier error."""
    rows = json_field(record, key, list, f"{key} must be a list")
    message = row_error or f"invalid row in {key}"
    for row in rows:
        yield json_object(row, message)
