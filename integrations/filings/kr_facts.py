"""Read consolidated closing assets and year-to-date operating cash flows from archived DART HTML."""

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import date
from urllib.parse import parse_qs, urlsplit

from tuna_farm.theme_dart import _Statements

_KINDS = {3: "quarter", 6: "six_month", 9: "nine_month", 12: "annual"}
_UNITS = {"(단위:원)": 1, "(단위:천원)": 1000, "(단위:백만원)": 1_000_000}


def _statement(html, name):
    # Some legacy XBRL viewer pages put headings directly before the table.
    marker = f"class='table-group-xbrl'>{name}</P>"
    parser = _Statements()
    parser.feed(html)
    pairs = [(h[1:], t) for h, t in zip(parser.tables, parser.tables[1:])
             if h and h[0] and re.fullmatch(r"(분기|반기)?연결" + name, h[0][0])]
    if marker in html:
        if html.count(marker) != 1 or "연결재무제표" not in re.sub(r"\s+", "", html):
            raise ValueError("연결 XBRL 제목 불명확")
        part = _Statements()
        part.feed(html.split(marker)[1].split("class='table-group-xbrl'")[0])
        if len(part.tables) != 2:
            raise ValueError("연결 XBRL 표 확인 필요")
        pairs.append(part.tables)
    if len(pairs) != 1:
        raise ValueError("연결 재무제표 누락 또는 중복")
    return pairs[0]


def _total(table, label, col):
    rows = [r for r in table[1:] if r and re.fullmatch(label, r[0])]
    if len(rows) != 1:
        raise ValueError("합계 행 누락 또는 중복")
    row = rows[0]
    if table[0][0] == "과목":
        # Old templates have a detail column and a total column per period.
        if len(row) != col + 2 * (len(table[0]) - col) or row[col]:
            raise ValueError("구서식 합계 열 불명확")
        col += 1
    elif table[0][0] or len(row) != len(table[0]):
        raise ValueError("당기 합계 열 확인 필요")
    raw = row[col]
    number = raw[1:-1] if raw.startswith("(") and raw.endswith(")") else raw.removeprefix("-")
    if not re.fullmatch(r"[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+", number):
        raise ValueError("금액 누락 또는 형식 확인 필요")
    return row[0], raw, int(number.replace(",", "")) * (-1 if number != raw else 1)


def parse(html, end, metric):
    assets = metric == "assets"
    name = "재무상태표" if assets else "현금흐름표"
    header, table = _statement(html, name)
    start = end if assets else end.replace(month=1, day=1)
    dates = [date(*map(int, parts)) for parts in
             re.findall(r"(\d{4})[.년](\d{1,2})[.월](\d{1,2})", header[0][0])]
    if dates != ([end] if assets else [start, end]):
        raise ValueError("당기 결산일 또는 누적 기간 불일치")
    label = re.split(r"\d{4}[.년]", header[0][0])[0].removesuffix("말")
    col = 2 if table[0][1] == "주석" else 1
    if not label or [i for i, cell in enumerate(table[0]) if cell.removesuffix("말") == label] != [col]:
        raise ValueError("당기 열 불일치")
    unit = header[-1][-1]
    if unit not in _UNITS:
        raise ValueError("단위 확인 필요")
    scale = _UNITS[unit]
    concept, raw, amount = _total(
        table, "자산총계" if assets else r"영업활동(?:으로인한)?현금흐름(?:\(주\d+\))?", col
    )
    if assets and (amount < 0 or amount != _total(table, "자본과부채총계|부채및자본총계", col)[2]):
        raise ValueError("자산과 부채·자본 총계 불일치")
    return dict(metric=metric, concept=concept, raw=raw, scale=scale, unit="KRW", value=amount * scale,
                start=start.isoformat(), end=end.isoformat(), column=table[0][col], reported_unit=unit,
                statement="연결" + name, period_kind="instant" if assets else _KINDS[end.month])


def _linked_html(folder, item, entry):
    query = parse_qs(urlsplit(item["source_url"]).query)
    acc, symbol = item["accession"], item["symbol"]
    if not (re.fullmatch("[0-9]{14}", acc) and re.fullmatch("[0-9]{6}", symbol)
            and acc[:8] == item["filed"].replace("-", "")
            and item["source_url"].startswith("https://dart.fss.or.kr/report/viewer.do?")
            and query.get("rcpNo") == [acc] and len(query.get("dcmNo", [])) == 1
            and re.fullmatch("[0-9]+", query["dcmNo"][0])
            and entry.get("scope", "consolidated") == "consolidated"
            and item["source_version"] == entry["sha256"] and item["period_end"] == entry["report"]
            and all(item[key] == entry[key] for key in ("accession", "source_url", "filed", "acquired_at"))):
        raise ValueError("재무제표 접수번호 또는 보관본 연결 불일치")
    stem = f"{symbol}/{acc}-{query['dcmNo'][0]}"
    if entry["path"] not in (stem + ".html", stem + "." + entry["sha256"] + ".html"):
        raise ValueError("보관본 경로 불일치")
    path = folder / entry["path"]
    if path.is_symlink() or path.parent.is_junction() or path.parent.is_symlink():
        raise ValueError("보관본 경로 확인 필요")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != item["source_version"]:
        raise ValueError("재무제표 원본 해시 불일치")
    return raw.decode("utf-8")


def extra(feeds):
    folder = feeds / "kr_financials"
    manifest = json.loads((folder / "current.json").read_bytes())["issuers"]
    with closing(sqlite3.connect((feeds / "current.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        rows = db.execute("""SELECT DISTINCT symbol, issuer_id, source, period_end, filed,
                             accepted_at, available_at, acquired_at, accession, source_url, source_version
                             FROM fact WHERE source='DART' ORDER BY filed, accession""").fetchall()
    if len({row["accession"] for row in rows}) != len(rows):
        raise ValueError("공시별 기초 정보 충돌")
    for row in rows:
        company = manifest[row["symbol"]]
        entry, = [e for e in company["reports"] if e["accession"] == row["accession"]]
        if company["corp"] != row["issuer_id"]:
            raise ValueError("DART 기업 식별자 불일치")
        html = _linked_html(folder, row, entry)
        for metric in ("assets", "operating_cash_flow"):
            try:
                result = parse(html, date.fromisoformat(row["period_end"]), metric)
            except (ValueError, IndexError, KeyError):
                # An ambiguous table cannot support a fact. Keep the independent statement.
                continue
            evidence = dict(result, accession=row["accession"], filed=row["filed"],
                            source_url=row["source_url"], sha256=row["source_version"])
            yield dict(row, metric=metric, concept=result["concept"], unit="KRW", value=result["value"],
                       period_start=result["start"], period_kind=result["period_kind"],
                       original_fields=json.dumps(evidence, ensure_ascii=False, separators=(",", ":")))
