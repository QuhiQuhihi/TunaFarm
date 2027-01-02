"""Read the local V1 Atlas on demand. Never serve files or precomputed SVD results."""

import gzip
import os
import re
import zlib
from datetime import date
from pathlib import Path

from .workspace import load

# The V1 IDs belong to this specific US replay (research/market_atlas/reference.py).
_REF = "97143aaf81e9877aa166960a0715788972926e5f"
_SNAPSHOT = "8009bc3eafb0d070d24a34a224e109eeaa6261cfb89c64d42140498bf1037bab"
_MAX_BYTES = 4 * 1024 * 1024
_BAD_DATA = "시장 지형도 자료를 확인할 수 없습니다. 미국 주식 자료판과 지형도 생성 결과를 확인하세요."
_SYMBOL = re.compile(r"[A-Z0-9]{1,8}([./-][A-Z0-9]{1,3})?")


def _require(ok):
    if not ok:
        raise ValueError(_BAD_DATA)


def _number(value, limit):
    return type(value) in (int, float) and -limit <= value <= limit


def _check_day(day, stocks, quarter):
    """Validate the positional group schema before the browser uses indices or IDs."""
    _require(day.keys() == {"d", "b", "n", "total", "score", "a", "f", "x", "v", "end"})
    _require(type(day["total"]) is int and type(day["n"]) is int and 0 < day["n"] <= day["total"]
             and _number(day["score"], 1) and date.fromisoformat(day["b"]) < date.fromisoformat(day["d"]))
    _require(len(day["a"]) == 80 and len(day["f"]) == 180 and bool(day["x"]) == quarter)
    tracks, universe = set(), set()
    for layer in "afx":
        groups = day[layer]
        _require(isinstance(groups, list))
        seen = set()
        for i, row in enumerate(groups):
            _require(isinstance(row, list))
            track, lineage, label, members, corr, x, y, event, peer, near, distance = row
            _require(type(track) is int and 0 <= track <= 9999 and bool(track) == quarter
                     and type(lineage) is int and 0 <= lineage <= 9999
                     and bool(lineage) == (quarter and layer != "a")
                     and isinstance(label, str) and len(label) <= 160
                     and event in ("", "birth", "split", "merge", "both"))
            if track:
                _require(track not in tracks)
                tracks.add(track)
            _require(_number(corr, 10000) and _number(x, 1000) and _number(y, 1000)
                     and type(near) is int and 0 <= near < len(groups) and near != i
                     and _number(distance, 1000) and distance >= 0)
            if peer is not None:
                other = day["x" if layer == "f" else "f"]
                _require(layer != "a" and type(peer) is int and 0 <= peer < len(other) and other[peer][8] == i)
            _require(isinstance(members, list) and len(members) >= 2)
            for member in members:
                _require(type(member) is int and 0 <= member < len(stocks) and member not in seen)
                seen.add(member)
        if layer == "a":
            universe = seen
            _require(len(seen) == day["n"] == len({stocks[m][0] for m in seen}))
        if groups:
            _require(seen == universe)


def _check_evidence(day, prior):
    _require(isinstance(day["v"], dict) and isinstance(day["end"], dict))
    if not prior:
        _require(not day["v"] and not day["end"])
        return
    groups = {str(g[0]): len(prior[k]) for k in "fx" for g in prior[k]}
    for track, value in day["v"].items():
        _require(value.keys() == {"asof", "inner", "cross", "observed", "other", "rival", "coverage", "edge",
                                  "siblings", "origins", "siblingCoverage", "sourceCoverage", "kept", "shared",
                                  "nextSize", "independent", "extra", "priority", "bilateral", "expansion"})
        _require(value["asof"] == day["d"] and track in groups and type(value["rival"]) is int
                 and 0 <= value["rival"] < groups[track])
        for key, item in value.items():
            if key in ("siblings", "origins", "siblingCoverage", "sourceCoverage"):
                _require(isinstance(item, list) and all(isinstance(row, list)
                         and len(row) == (2 if key == "siblings" else 3)
                         and all(v is None or _number(v, 10000) for v in row) for row in item))
            elif key != "asof":
                _require(item is None or type(item) is bool or _number(item, 10000))
    for track, outcome in day["end"].items():
        _require(track in prior["v"] and outcome in ("maintained", "reorganized", "lost"))


def _project(data):
    """Only the map, dated evidence and original example trios enter the document."""
    _require(data["ref"] == _REF and data["digest"] == _SNAPSHOT)
    stocks, days = data["s"], data["dates"]
    _require(isinstance(stocks, list) and isinstance(days, list) and len(days) == 31)
    for stock in stocks:
        _require(isinstance(stock, list))
        ticker, name = stock
        _require(_SYMBOL.fullmatch(ticker) and isinstance(name, str) and 0 < len(name) <= 128)
    for i, day in enumerate(days):
        end = date.fromisoformat(day["d"])
        _require(end.isoformat() == day["d"] and (end.year - 2024) * 12 + end.month == 3 + i)
        _check_day(day, stocks, i % 3 == 0)
        _check_evidence(day, days[i - 3] if i >= 3 and i % 3 == 0 else None)
    examples = data["examples"]
    _require(examples == {"2101": "power", "1035": "semi", "1734": "gold", "2700": "grid"})
    baskets = {}
    for track, key in examples.items():
        case = data["baskets"][key]
        day, members = next((d["d"], g[3]) for d in days for g in d["x"] if str(g[0]) == track)
        seeds = case["seeds"]
        _require(case["formed"] == day and isinstance(seeds, list) and len(seeds) == len(set(seeds)) == 3
                 and set(seeds) <= {stocks[m][0] for m in members})
        baskets[key] = {"formed": day, "seeds": seeds}
    return {"ref": _REF, "digest": _SNAPSHOT, "s": stocks, "dates": days, "examples": examples, "baskets": baskets}


def load_atlas():
    """Reopen on each lookup so a missing or replaced file cannot authorize a stale save."""
    try:
        root = Path(os.environ.get("TUNA_ATLAS_DATA") or Path.home() / ".tuna-farm" / "market-atlas")
        path = root / "core.json.gz"
        _require(path.is_file() and path.stat().st_size <= _MAX_BYTES)
        with gzip.open(path, "rb") as source:
            raw = source.read(_MAX_BYTES + 1)
        _require(len(raw) <= _MAX_BYTES)
        return _project(load(raw.decode("utf-8")))
    except (OSError, EOFError, zlib.error, TypeError, ValueError, KeyError, IndexError, AttributeError,
            RecursionError, StopIteration):
        raise ValueError(_BAD_DATA) from None


def origin(snapshot_id, snapshot):
    """Reconstruct the source of a basket from one observation, never from client labels."""
    return observation(snapshot_id, snapshot)[0]


def observation(snapshot_id, snapshot):
    """Only the provenance is persisted. Member labels are for the dated editor."""
    data = load_atlas()
    if snapshot != data["digest"]:
        raise ValueError("시장 지형도와 종목 분석의 미국 시세 자료판이 다릅니다.")
    for day in data["dates"]:
        stamp = day["d"].replace("-", "")
        for layer in "afx":
            for i, (track, lineage, title, members, *_) in enumerate(day[layer], 1):
                if track:
                    prefix = "RG" if layer == "a" else "CL"
                    cluster = f"{prefix}-{track:04d}"
                    sid = f"{stamp}-{prefix}{track:04d}-V1"
                else:
                    cluster = f"M-{stamp}-{layer.upper()}{i:03d}"
                    sid = f"{cluster}-V1"
                if sid != snapshot_id:
                    continue
                symbols = list(dict.fromkeys(data["s"][m][0] for m in members))
                if len(symbols) < 3:
                    raise ValueError("바스켓을 검토하려면 해당 시점의 구성 종목이 3개 이상이어야 합니다.")
                case = data["baskets"].get(data["examples"].get(str(track)))
                seeds = case["seeds"] if case and set(case["seeds"]) <= set(symbols) else symbols[:3]
                source = {"snapshot_id": sid, "cluster_id": cluster, "lineage_id": f"TH-{lineage:04d}" if lineage else "",
                          "as_of": day["d"], "title": title or "혼합 · " + "·".join(symbols[:2]), "seeds": seeds}
                return source, [data["s"][m] for m in members]
    raise ValueError("시장 지형도의 기준일과 관측 ID를 확인하세요.")
