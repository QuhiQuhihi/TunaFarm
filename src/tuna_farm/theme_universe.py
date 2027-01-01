"""Team source revisions and dated coverage. Never infer pre-map membership from prices."""

import hashlib
import json
import os
import re
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from urllib.parse import urlencode
from uuid import UUID

from . import history, theme_market
from .idea_inbox import _private_path


def read(path):
    return json.loads(_private_path(path).read_bytes())


def save(path, obj):
    path = _private_path(path)
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = _private_path(path.with_suffix(".part"))
    tmp.write_text(
        json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True),
        encoding="utf8",
    )
    tmp.replace(path)


def archive(folder, obj):
    digest = hashlib.sha256(
        json.dumps(obj, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()
    dest = folder / (digest + ".json")
    if not dest.exists():
        save(dest, obj)
    elif read(dest) != obj:
        raise ValueError("원본 보관본 확인")
    return digest


def _api(token, path):
    time.sleep(0.38)
    with closing(HTTPSConnection("api.notion.com", timeout=20)) as conn:
        conn.request(
            "GET",
            "/v1/" + path,
            headers={
                "Authorization": "Bearer " + token,
                "Notion-Version": "2026-12-01",
            },
        )
        reply = conn.getresponse()
        if reply.status != 200:
            raise ValueError("노션 읽기 권한 확인")
        raw = reply.read(4194305)
        if len(raw) > 4194304:
            raise ValueError("노션 표 크기 확인")
        return json.loads(raw)


def _children(token, parent):
    cursor = None
    for _ in range(20):
        query = {"page_size": 100}
        if cursor:
            query["start_cursor"] = cursor
        page = _api(
            token, "blocks/" + UUID(parent).hex + "/children?" + urlencode(query)
        )
        for block in page["results"]:
            if not block.get("in_trash") and not block.get("archived"):
                yield block
        if not page["has_more"]:
            return
        cursor = page["next_cursor"]
        if not cursor:
            break
    raise ValueError("부분 조회")


def _checked_page(token, uid):
    page = _api(token, "pages/" + uid)
    if UUID(page["id"]).hex != uid or page.get("archived") or page.get("in_trash"):
        raise ValueError("시장 지도 페이지 확인")
    return page["last_edited_time"]


def check_changes(folder, seed):
    """Read-only watch. A proposed roster never silently replaces a reviewed source."""
    token = os.getenv("NOTION_TOKEN")
    if not token:
        return "local"
    uid = UUID(seed["url"].rsplit("/", 1)[1]).hex
    revised = _checked_page(token, uid)
    if datetime.fromisoformat(revised) <= datetime.fromisoformat(seed["edited_at"]):
        return "unchanged"
    tables = []
    for block in _children(token, uid):
        if block["type"] != "table":
            continue
        rows = [
            [
                "".join(span["plain_text"] for span in cell)
                for cell in row["table_row"]["cells"]
            ]
            for row in _children(token, block["id"])
            if row["type"] == "table_row"
        ]
        if rows and any(
            head in rows[0] for head in ("시장·티커", "편입 후보", "제외 사유", "사유")
        ):
            tables.append(rows)
    if not tables or revised != _checked_page(token, uid):
        raise ValueError("시장 지도 표나 버전 확인")
    archive(
        folder / "pending", {"url": seed["url"], "edited_at": revised, "tables": tables}
    )
    return "pending"


def members(seed, case):
    (ref,) = (r for r in case["references"] if r["title"] == "시장 지도")
    if (
        any(ref[k] != seed[k] for k in ("url", "edited_at"))
        or case["code"] != seed["code"]
    ):
        raise ValueError("검토본과 시장 지도 버전 불일치")
    main, exclusions = seed["tables"]
    layer = {}
    if "시장·티커" in main[0]:
        for row in main[1:]:
            key = row[main[0].index("시장·티커")].split(" / ")[1]
            if key in layer:
                raise ValueError("중복 종목")
            layer[key] = row[0]
    else:
        for row in main[1:]:
            for key in row[main[0].index("편입 후보")].split(", "):
                if key in layer:
                    raise ValueError("중복 종목")
                layer[key] = row[0]
    group = case["owns"] + (case.get("local") or [])
    control = case["excluded"]
    if (
        set(group) != set(layer)
        or set(group) & set(control)
        or len(set(group + control)) != len(group + control)
        or not set(control) <= {row[1] for row in exclusions[1:]}
    ):
        raise ValueError("편입·제외 목록 대조 필요")
    return [
        {
            "symbol": s,
            "role": "candidate" if s in layer else "comparison",
            "layer": layer.get(s, "팀 제외군"),
        }
        for s in group + control
    ]


def coverage(rows, symbols, as_of):
    # Absence is unknown. A tradable record is never an inferred entry, exit or approval.
    return [
        {
            "date": day,
            "observed": [s for s in symbols if s in active],
            "missing": [s for s in symbols if s not in active],
        }
        for day, active in sorted(rows.items())
        if day > as_of
    ]


def _market_home(folder):
    """Watch for newer, closed deliveries alongside the registered file. Never promote a shared release."""
    shared = history.DEFAULT_HOME
    head = history._state(shared)
    if not head.get("current") or head["last_attempt"] != head["current"]:
        raise ValueError("시세 등록 확인")
    base = history._accepted_report(shared, head["current"])["release"]
    path = Path(base["source_file"])
    prefix = "US_KR_stocks_ETFs_2022-01-01_"
    names = re.compile(re.escape(prefix) + r"(\d{4}-\d\d-\d\d)\.sqlite")
    if not names.fullmatch(path.name):
        return shared
    private = folder / "market-audit"
    state = history._state(private)
    current = base
    home = shared
    if state.get("current"):
        local = history._accepted_report(private, state["current"])["release"]
        if local["end"] > current["end"]:
            home, current = private, local
    candidates = [
        p
        for p in path.parent.glob(prefix + "*.sqlite")
        if (m := names.fullmatch(p.name))
        and m.group(1) > current["end"]
        and not p.is_symlink()
        and p.is_file()
        and time.time() - p.stat().st_mtime > 300
    ]
    if candidates:
        report = history.register(max(candidates), home=private)
        if report["failures"] or any(
            report["release"]["through"][k] < v for k, v in current["through"].items()
        ):
            raise ValueError("새 시세 파일 감사 보류")
        home = private
    return home


def refresh(folder, batch):
    seeds = read(folder / "seed.json")
    cases = {c["code"]: c for c in batch["cases"]}
    if {s["code"] for s in seeds} != {"T01", "T02"} or len(seeds) != 2:
        raise ValueError("시장 지도 번호 확인")
    rosters, ids = {}, {}
    for seed in seeds:
        code = seed["code"]
        case = cases[code]
        roster = members(seed, case)
        if not {case["kr"], case["us"]} <= set(seed["peer_codes"]):
            raise ValueError("비교 상품 확인")
        for s in [r["symbol"] for r in roster] + [case["us"], case["kr"]]:
            ids[s] = batch["instruments"][s]["listing_id"]
        rosters[code] = roster
    # Use immutable listings. The market reader independently excludes house products.
    market = theme_market.read(
        list(ids.values()), start="2026-01-01", home=_market_home(folder)
    )
    result = {
        "batch": batch["id"],
        "audit_id": market["audit_id"],
        "snapshot": market["snapshot_id"],
        "first_seen": market["first_seen_at"],
        "through": market["through"],
        "cases": {},
    }
    for seed in seeds:
        code = seed["code"]
        case = cases[code]
        roster = rosters[code]
        source_date = (
            datetime.fromisoformat(seed["edited_at"])
            .astimezone(timezone(timedelta(hours=9)))
            .date()
            .isoformat()
        )
        observations = {}
        by_market = {}
        for entry in roster:
            symbol = entry["symbol"]
            info = market["items"][ids[symbol]]
            if (
                info["symbol"] != symbol
                or info["identifier"] != batch["instruments"][symbol]["identifier"]
                or info["asset_type"] not in ("Stock", "DR")
            ):
                raise ValueError("증권 식별자 재확인")
            entry.update(
                country=info["country"],
                identifier=info["identifier"],
                listing_id=ids[symbol],
            )
            if entry["role"] == "comparison":
                continue
            key = info["country"]
            by_market.setdefault(key, []).append(symbol)
            days = observations.setdefault(key, {})
            for price in info["observations"]:
                day = days.setdefault(price["trade_date"], set())
                if price["usable"] and price["listed"]:
                    day.add(symbol)
        dates = {
            k: coverage(observations[k], v, source_date) for k, v in by_market.items()
        }
        peer = market["items"][ids[case["us"]]]
        if (
            peer["symbol"] != case["us"]
            or peer["asset_type"] != "ETF"
            or peer["currency"] != "USD"
        ):
            raise ValueError("해외 레퍼런스 확인")
        prices = [
            {"date": p["trade_date"], "close": p["close"], "source": p["source_ref"]}
            for p in peer["observations"]
            if p["close_usable"] and p["listed"]
        ]
        try:
            change = check_changes(folder, seed)
        except (HTTPException, OSError, ValueError, KeyError, TypeError):
            change = "unverified"
        result["cases"][code] = {
            "source_date": source_date,
            "source_url": seed["url"],
            "source_time": seed["edited_at"],
            "source_version": archive(folder / "sources", seed),
            "notion": change,
            "roster": roster,
            "observations": dates,
            "peer_codes": seed["peer_codes"],
            "us": case["us"],
            "us_prices": prices,
        }
    archive(folder / "history", result)
    save(folder / "current.json", result)
    return result
