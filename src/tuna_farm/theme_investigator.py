"""Local evidence search, independent of the FINOS query database and of model sign-in.

Only identifiers from registered public issuer lists are sent to disclosure services.
Notion text and newly discovered file contents never become instructions or network URLs.
"""

import hashlib
import json
import re
import sqlite3
from datetime import date
from pathlib import Path

from . import theme_dart, theme_financials, theme_market, theme_universe
from .idea_inbox import _private_path
from .theme_universe import archive, read, save

_CUTOFF = "2026-10-13"
_PERIOD = date(2026, 6, 30)


def match_local(root, meta):
    """Only inspect explicitly named deliverables under the local research roots."""
    found = []
    names = set(meta["listed_files"])
    for location in [root / "incoming", *(Path(v) for v in meta["search_folders"])]:
        if not location.is_absolute() or str(location).startswith(("\\\\", "//")):
            continue
        if not location.is_dir() or location.is_symlink() or location.is_junction():
            continue
        for directory, subdirs, files in location.walk():
            subdirs[:] = [
                s
                for s in subdirs
                if not s.startswith(".")
                and s not in {"node_modules", "venv"}
                and not (directory / s).is_junction()
                and len((directory / s).relative_to(location).parts) <= 5
            ]
            for filename in names.intersection(files):
                path = directory / filename
                if (
                    path.is_symlink()
                    or not path.resolve().is_relative_to(location.resolve())
                    or not 0 < path.stat().st_size < 32 * 1024 * 1024
                ):
                    continue
                if filename in ("screen.md", "candidates.json") and not (
                    location == root / "incoming"
                    or re.search(
                        "discover|etf-product|20261013", str(directory), re.IGNORECASE
                    )
                ):
                    continue
                data = path.read_bytes()
                digest = hashlib.sha256(data).hexdigest()
                detail = {
                    "file": path.name,
                    "location": str(path),
                    "sha256": digest,
                    "matches": {},
                }
                if filename == "candidates.json":
                    try:
                        payload = json.loads(data)
                        for code, key in meta["research"].items():
                            entries = (
                                payload.get(key) if isinstance(payload, dict) else None
                            )
                            if isinstance(entries, list):
                                tickers = [
                                    v
                                    if isinstance(v, str)
                                    else v.get("ticker") or v.get("symbol")
                                    for v in entries
                                    if isinstance(v, (dict, str))
                                ]
                                clean = [
                                    v
                                    for v in tickers
                                    if isinstance(v, str)
                                    and re.fullmatch(r"[A-Z0-9.]{1,16}", v)
                                ]
                                detail["matches"][code] = {
                                    "rows": len(entries),
                                    "unique": sorted(set(clean)),
                                    "unresolved": len(entries) - len(set(clean)),
                                }
                    except (ValueError, UnicodeError):
                        detail["unreadable"] = True
                archive(root / "discovered", detail)
                found.append(detail)
    return found


def _checked_records(path, item):
    data = _private_path(path / item["path"])
    if not data.is_relative_to(path.resolve()):
        raise ValueError("공시 경로 확인")
    raw = data.read_bytes()
    if hashlib.sha256(raw).hexdigest() != item["sha256"]:
        raise ValueError("원문 변경")
    return raw


def _sec_file(folder, sym, item):
    if not item or not item.get("path"):
        return []
    doc = json.loads(_checked_records(folder, item))
    if doc["symbol"] != sym or doc["cik"] != item["cik"]:
        raise ValueError("SEC 제출인 불일치")
    return [
        {**r, "scope": "SEC", "url": r["source_url"], "sha256": item["sha256"]}
        for r in doc["records"]
        if r["period_kind"] == "quarter"
        and r["metric"] == "revenue"
        and r["unit"] == "USD"
    ]


def _kr_file(folder, item):
    result = []
    for report in item["reports"]:
        _checked_records(folder, report)
        for r in report["records"]:
            if (
                r["period_kind"] == "quarter"
                and r["metric"] == "revenue"
                and r["unit"] == "KRW"
            ):
                result.append(
                    {
                        **r,
                        "filed": report["filed"],
                        "scope": report.get("scope", "consolidated"),
                        "url": report["source_url"],
                        "accession": report["accession"],
                        "sha256": report["sha256"],
                        "form": "DART 개별"
                        if report.get("scope") == "standalone"
                        else "DART 연결",
                    }
                )
    return result


def _find_dart(folder, sym, issuer):
    """If consolidated statements are absent check the separate filing, retaining its scope."""
    attempts = []
    for standalone in (False, True):
        label = "개별" if standalone else "연결"
        try:
            report = theme_dart._fetch(
                folder, sym, issuer, _PERIOD, None, standalone=standalone
            )
        except (OSError, ValueError, KeyError, IndexError):
            report = None
        if report and report["filed"] < _CUTOFF:
            entry = {**issuer, "reports": [report]}
            save(folder / (sym + ".json"), entry)
            attempts.append(label + " 확인")
            return _kr_file(folder, entry), attempts
        attempts.append(label + " 미확인")
    return [], attempts


def _issuers(path):
    return read(path)["issuers"] if path.is_file() else {}


def latest(rows, cutoff):
    available = [r for r in rows if r["end"] <= r["filed"] < cutoff]
    if not available:
        return None
    recent = max(available, key=lambda r: (r["end"], r["filed"]))
    # Confirmation of the existence of a disclosure, not a choice between conflicting measures.
    return {
        k: recent.get(k)
        for k in (
            "start",
            "end",
            "filed",
            "form",
            "url",
            "scope",
            "accession",
            "sha256",
        )
    }


def company_reports(root, symbols, *, online):
    funds = root.parent
    pool = {}
    log = []
    for folder in (
        funds / "us_financials",
        funds / "us_supplement",
        root / "extra_sec",
        root / "checked_sec",
    ):
        for sym, item in _issuers(folder / "manifest.json").items():
            if sym in symbols:
                try:
                    pool.setdefault(sym, []).extend(_sec_file(folder, sym, item))
                except FileNotFoundError:
                    log.append(sym+" · SEC 보관 파일 미확인, 대체 출처 조회")
    for folder in (funds / "kr_financials", root / "extra_dart"):
        for sym, item in _issuers(folder / "current.json").items():
            if sym in symbols:
                try:
                    pool.setdefault(sym, []).extend(_kr_file(folder, item))
                except FileNotFoundError:
                    log.append(sym+" · DART 보관 파일 미확인, 원문 재조회")
    for p in (root / "checked_dart").glob("??????.json"):
        if p.stem in symbols:
            pool.setdefault(p.stem, []).extend(_kr_file(p.parent, read(p)))
    # Fall through to each issuer's public financial-results exhibit when XBRL is missing or older.
    for press in sorted((root / "press").glob("*.json")):
        for sym, item in read(press).items():
            previous = latest(pool.get(sym, []), _CUTOFF)
            if (
                sym in symbols
                and item["metric"] == "revenue"
                and item["filed"] < _CUTOFF
                and (not previous or item["end"] > previous["end"])
            ):
                pool.setdefault(sym, []).append(
                    {
                        **item,
                        "url": item["source_url"],
                        "form": item["form"] + " 첨부",
                        "scope": "SEC 실적 발표 첨부",
                    }
                )
                log.append(sym + " · 분기 공백을 제출 서류의 실적 발표 표로 대조")
    foreign = root / "de" / "current.json"
    if foreign.exists():
        de = read(foreign)
        earnings = de["earnings"]
        if de["symbol"] in symbols and earnings["filed"] < _CUTOFF:
            pool[de["symbol"]] = [
                {
                    **earnings,
                    "start": earnings["period_start"],
                    "end": earnings["period_end"],
                    "url": earnings["source_url"],
                    "form": "6-K 첨부",
                    "scope": earnings["basis"],
                }
            ]
    missing = {sym for sym in symbols if not latest(pool.get(sym, []), _CUTOFF)}
    if online and missing:
        known = {}
        for path in [
            root / "extra_sec" / "issuers.json",
            funds / "us_financials" / "issuers.json",
        ]:
            if path.is_file():
                known.update(read(path))
        ask = {s: known[s] for s in missing if s in known}
        if ask:
            folder = root / "checked_sec"
            save(folder / "issuers.json", ask)
            result = theme_financials.refresh(folder)
            for sym, item in result["issuers"].items():
                pool.setdefault(sym, []).extend(_sec_file(folder, sym, item))
                log.append(sym + " · SEC 추가 조회")
        known = _issuers(root / "extra_dart" / "current.json")
        if (root/"extra_dart"/"issuers.json").exists():
            known.update(read(root/"extra_dart"/"issuers.json"))
        if (funds / "kr_financials" / "issuers.json").exists():
            known.update(read(funds / "kr_financials" / "issuers.json"))
        for sym in sorted(missing & known.keys()):
            if re.fullmatch(r"\d{6}", sym) and re.fullmatch(
                r"\d{8}", known[sym]["corp"]
            ):
                rows, tried = _find_dart(
                    root / "checked_dart",
                    sym,
                    {"corp": known[sym]["corp"], "name": known[sym]["name"]},
                )
                pool[sym] = rows
                log.append(sym + " · " + " → ".join(tried))
    return {sym: latest(pool.get(sym, []), _CUTOFF) for sym in symbols}, log


def market(root, symbols):
    """Read audited event-day observations, not a proposed portfolio backfilled over time."""
    path = root / "market.json"
    try:
        home = theme_universe._market_home(root.parent / "universe")
        items = theme_market.inventory(symbols=sorted(symbols), home=home)
        chosen = {}
        for sym in sorted(symbols):
            candidates = [
                r
                for r in items
                if r["symbol"] == sym
                and r["asset_type"] in ("Stock", "DR")
                and r["country"] == ("KR" if sym.isdigit() else "US")
                and r["identity"] == "matched"
                and r["range_start"] <= _CUTOFF
                and r["range_end"] >= "2026-09-22"
            ]
            if len(candidates) == 1:
                chosen[sym] = candidates[0]["listing_id"]
        quote = theme_market.read(
            list(chosen.values()),
            start="2026-09-22",
            end="2026-10-15",
            home=home,
            audit_id=items[0]["audit_id"],
        )
        records = {}
        for sym, index in chosen.items():
            entry = quote["items"][index]
            if entry["symbol"] != sym:
                raise ValueError("상장 기호 변경")
            points = {
                p["trade_date"]: {
                    k: p[k]
                    for k in (
                        "close",
                        "source_ref",
                        "volume",
                        "listed",
                        "close_usable",
                        "issues",
                    )
                }
                for p in entry["observations"]
                if p["trade_date"]
                in (
                    "2026-09-22",
                    "2026-09-29",
                    "2026-09-30",
                    "2026-10-12",
                    _CUTOFF,
                    "2026-10-14",
                    "2026-10-15",
                )
            }
            records[sym] = {
                **{
                    k: entry[k]
                    for k in (
                        "identifier",
                        "country",
                        "name",
                        "range_start",
                        "range_end",
                        "currency",
                        "listing_id",
                    )
                },
                "points": points,
            }
        snapshot = {
            "audit": quote["audit_id"],
            "first_seen": quote["first_seen_at"],
            "items": records,
        }
        key = archive(root / "market", snapshot)
        save(path, {"version": key})
        return snapshot, False
    except (OSError, ValueError, KeyError, IndexError, sqlite3.Error):
        if not path.exists():
            return {"items": {}, "audit": "시세 미확인"}, True
        key = read(path)["version"]
        if not re.fullmatch("[0-9a-f]{64}", key):
            raise ValueError("시세 보관본 확인")
        data = _private_path(root / "market" / (key + ".json")).read_bytes()
        if hashlib.sha256(data).hexdigest() != key:
            raise ValueError("시세 보관본 확인")
        return json.loads(data), True
