"""Read an optional private launch record. A digest identifies bytes, not approval."""

import re
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from stat import S_ISREG

from .ace_disclosure import _FUNDS, _KST
from .analysis import instant, number
from .history_source import exchange_date
from .workspace import load

_MAX_BYTES = 64 * 1024
_IDENTITY = {"fund_id", "isin", "listing_date", "strategy"}
_BASIS = {
    "currency": "KRW",
    "aum_basis": "listing_month_plus_n_month_end_krw",
    "return_basis": "first_krw_adjusted_close_to_anniversary_pct",
}
_FIELDS = (
    _IDENTITY
    | _BASIS.keys()
    | {
        "source_ref",
        "decided_at",
        "available_at",
        "thesis",
        "reject",
        "horizons",
    }
)
_STAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]{1,6})?)?"
    r"(Z|[+-][0-9]{2}:[0-5][0-9])"
)


def _unavailable(status, reason):
    return {"status": status, "reason": reason, "digest": None, "horizons": {}}


def _read_bytes(home, ticker):
    path = Path(home)
    for name in ("launch11", "forecasts", f"{ticker}.json"):
        path = path / name
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError("linked archive")
    info = path.stat()
    if not S_ISREG(info.st_mode) or not 0 < info.st_size <= _MAX_BYTES:
        raise ValueError("invalid file")
    with path.open("rb") as stream:
        raw = stream.read(_MAX_BYTES + 1)
    if len(raw) != info.st_size:
        raise ValueError("file size changed")
    return raw


def _timestamp(value):
    if (
        not isinstance(value, str)
        or not _STAMP.fullmatch(value)
        or value.endswith("-00:00")
    ):
        raise ValueError("expected a timestamp with a known UTC offset")
    return instant(value)


def _check_targets(values):
    if not isinstance(values, dict) or not values or values.keys() - {"3", "6", "12"}:
        raise ValueError("invalid horizons")
    for row in values.values():
        if not isinstance(row, dict) or not row or row.keys() - {"aum", "return_pct"}:
            raise ValueError("invalid metrics")
        # Keep KRW integers exactly representable by the desktop JSON client.
        if "aum" in row and (
            type(row["aum"]) is not int or not 0 <= row["aum"] < 2**53
        ):
            raise ValueError("expected whole won")
        if "return_pct" in row:
            number(row["return_pct"], -100)


def read(home, fund):
    """Validate one local document before exposing any of its fields to the local view."""
    try:
        ticker = fund["fund_id"]
        _, isin, strategy, *_ = _FUNDS[ticker]
        listed = exchange_date(fund["listing_date"])
        if (fund["isin"], fund["strategy"], fund.get("currency", "KRW")) != (
            isin,
            strategy,
            "KRW",
        ):
            raise ValueError("identity mismatch")
        raw = _read_bytes(home, ticker)
        record = load(raw.decode("utf-8-sig"))
    except FileNotFoundError:
        return _unavailable(
            "missing", "상장 전에 기록한 팀의 투자 가설과 예상치가 없습니다."
        )
    except (ValueError, TypeError, KeyError, OSError, RecursionError):
        return _unavailable(
            "invalid", "예상치 파일의 형식, 크기, 중복 항목과 상품 식별자를 확인하세요."
        )

    if not isinstance(record, dict) or record.keys() != _FIELDS:
        return _unavailable(
            "invalid", "출시 전 기록의 필수 항목과 추가 항목을 확인하세요."
        )
    if any(record[key] != fund[key] for key in _IDENTITY):
        return _unavailable(
            "invalid", "상품 식별자, 상장일 또는 운용 방식이 일치하지 않습니다."
        )
    if any(record[key] != value for key, value in _BASIS.items()):
        return _unavailable(
            "invalid",
            "예상 순자산과 수익률의 통화, 측정 시점 또는 산출 기준이 다릅니다.",
        )
    for key in ("source_ref", "thesis", "reject"):
        text = record[key]
        if (
            not isinstance(text, str)
            or not text.strip()
            or len(text) > 4000
            or any(not (c.isprintable() or c in "\n\r\t") for c in text)
        ):
            return _unavailable(
                "invalid", "원문 참조, 투자 가설, 기각 조건의 내용을 확인하세요."
            )
    try:
        cutoff = datetime.fromisoformat(listed).replace(tzinfo=_KST)
        if (
            not _timestamp(record["decided_at"])
            <= _timestamp(record["available_at"])
            < cutoff
        ):
            raise ValueError("not available pre-launch")
    except (ValueError, OverflowError):
        return _unavailable(
            "invalid",
            "결정 시각과 자료 입수 시각은 시간대를 포함하고 한국 상장일 0시보다 빨라야 합니다.",
        )
    try:
        _check_targets(record["horizons"])
    except (ValueError, OverflowError):
        return _unavailable(
            "invalid", "3·6·12개월별 예상 순자산(원)과 누적 수익률(%)을 확인하세요."
        )
    return {
        **record,
        "status": "valid",
        "reason": "",
        "digest": sha256(raw).hexdigest(),
    }
