"""Workspace-local Explorer selections. Reading the list never creates a proposal."""
import json
import re
from datetime import date
from urllib.parse import urlsplit

from . import lab_log, peer_study, product_ideas
from .analysis import identity


def _stock(item):
    symbol = product_ideas._text(item["symbol"], 16)
    url = product_ideas._text(item["url"], 1024)
    link = urlsplit(url)
    if (not re.fullmatch(r"[A-Z0-9]+([./-][A-Z0-9]+)?", symbol)
            or link.scheme != "https" or not link.hostname or link.username is not None):
        raise ValueError("대표 종목 코드와 출처를 확인하세요.")
    stock = dict(symbol=symbol, name=product_ideas._text(item["name"], 80),
                 role=product_ideas._text(item["role"], 160), url=url)
    if "market" in item:
        stock["market"] = product_ideas._text(item["market"], 2)
    return stock


def _entry(item):
    key = identity(item["key"])
    stocks = [_stock(stock) for stock in item["stocks"]]
    if len(stocks) != 3 or len({s["symbol"] for s in stocks}) != 3:
        raise ValueError("대표 종목 세 개를 확인하세요.")
    row = dict(stocks=stocks, note=product_ideas._text(item.get("note", ""), 512, optional=True))
    if item.get("checked"):
        row["checked"] = date.fromisoformat(item["checked"]).isoformat()
    if key.startswith("idea-"):
        # Only the current authorised intake can supply a title or a source reference.
        return key, row
    title = product_ideas._text(item["title"], 160)
    if key.startswith("ace-"):
        code = key.removeprefix("ace-")
        brand = product_ideas._text(item["brand"], 160)
        draft = peer_study.proposal(code, brand)
        draft["reference"] = draft["reference"].removeprefix(brand + " · ")
        draft.update(title=title, brand=brand)
        row.update(kind="sample", code=code, status="검증 전", observation=draft["counterargument"])
    elif key.startswith("local-"):
        draft = dict(title=title, investor_value=product_ideas._text(item["investor_value"], 2048),
                     next_check=product_ideas._text(item["next_check"], 2048))
        row.update(kind="local", status="검토 전")
    else:
        raise ValueError("아이디어 출처를 확인하세요.")
    row.update(title=title, draft=draft, summary=draft["investor_value"], next_check=draft["next_check"])
    return key, row


def read(desk):
    path = desk.team_home / "idea-candidates.json"
    if not path.is_file():
        return None
    items = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(items, list):
        raise ValueError("아이디어 후보 목록을 확인하세요.")
    entries = dict(_entry(item) for item in items)
    if len(entries) != len(items):
        raise ValueError("중복된 아이디어 후보가 있습니다.")
    return entries


def _source(key, row):
    return dict(kind="candidate", source_id=key, title=row["title"], version=lab_log.digest([key, row]),
                stocks=row["stocks"], note=row["note"], checked=row.get("checked", ""))


def _ref(source):
    return "C-" + source["version"][:24]


def resolve(desk, ref):
    for key, row in (read(desk) or {}).items():
        if not key.startswith("idea-"):
            source = _source(key, row)
            if ref == _ref(source):
                return source
    raise ValueError("아이디어 후보가 변경됐습니다. 목록에서 다시 선택하세요.")


def select(entries, sources, ideas):
    current = {s["idea_id"]: s for s in sources if s.get("idea_id")}
    result = []
    for key, row in entries.items():
        if key.startswith("idea-"):
            if key in current:
                result.append({**current[key], **row})
            continue
        source = _source(key, row)
        idea_id = product_ideas.theme_id(source)
        result.append(dict(row, idea_id=idea_id, saved=bool(ideas.get(idea_id)), ref=_ref(source)))
    return result
