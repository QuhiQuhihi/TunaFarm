"""Read one public DartLab panel and its consolidated OpenDART filing facts, offline.

The caller pins a CC BY 4.0 DartLab revision and validates the Parquet digests.
The panel cover establishes fiscal dates. A receipt number alone does not prove
the public release time. Preserve amendments as independent submissions.
"""

import calendar
import re
from collections import defaultdict
from datetime import date
from html import unescape
from itertools import groupby
from pathlib import Path

_FORMS = {"11011": "사업보고서", "11012": "반기보고서", "11013": "분기보고서", "11014": "분기보고서"}
_TERM = {3: ("11013", "quarter"), 6: ("11012", "six_month"),
         9: ("11014", "nine_month"), 12: ("11011", "annual")}
_TAGS = {
    "ifrs-full_Assets": ("assets", ("BS",)),
    "ifrs-full_CashFlowsFromUsedInOperatingActivities": ("operating_cash_flow", ("CF",)),
    "ifrs-full_PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities": ("ppe_cash_paid", ("CF",)),
    "ifrs-full_Revenue": ("revenue", ("IS", "CIS")),
    "ifrs-full_GrossProfit": ("gross_profit", ("IS", "CIS")),
    "dart_OperatingIncomeLoss": ("operating_income", ("IS", "CIS")),
    "ifrs-full_ProfitLoss": ("net_income", ("IS", "CIS")),
    "ifrs-full_BasicEarningsLossPerShare": ("eps_basic", ("IS", "CIS")),
    "ifrs-full_DilutedEarningsLossPerShare": ("eps_diluted", ("IS", "CIS")),
}
_TAG = re.compile(r"<[^>]+>")
_CHAPTER = re.compile(r"^(?:II\.|IV\.|XI\.|Ⅱ\.|Ⅳ\.|Ⅺ\.)")
_DATES = re.compile(r"(20\d\d)년(\d{1,2})월(\d{1,2})일")
_COMPANY = re.compile(r'<COMPANY-NAME\b[^>]*AREGCIK="([0-9]{8})"[^>]*>([^<]*)</COMPANY-NAME>')
_FORM = re.compile(r'<DOCUMENT-NAME\b[^>]*ACODE="(1101[1-4])"[^>]*>([^<]*)</DOCUMENT-NAME>')
_PERIOD = re.compile(r'AUNIT="PERIOD(FROM|TO)"\s+AUNITVALUE="([0-9]{8})"')
_LINE = re.compile(r"<(?:/P|BR\b[^>]*|/TITLE|/LI)>", re.I)


def _source(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("missing_or_linked_parquet")
    resolved = str(path.resolve())
    if any(c in resolved for c in "*?[]"):
        raise ValueError("invalid_parquet_path")
    return resolved


def _plain(raw):
    return " ".join(unescape(_TAG.sub(" ", raw)).split())


def _cover(blocks, issuer, acc):
    if not blocks:
        return None
    first = blocks[0]
    form, company = _FORM.search(first), _COMPANY.search(first)
    if (not form or not company or {c[0] for c in _COMPANY.findall(first)} != {issuer}
            or not company[2].strip()
            or _FORMS[form[1]] not in form[2].replace(" ", "")):
        return None
    amended = "정정신고" in _plain(first).replace(" ", "")
    dates, intervals = set(), set()
    for raw in blocks:
        if 'AUNIT="PERIODFROM"' in raw and "사업연도" in _plain(raw).replace(" ", ""):
            pair = _PERIOD.findall(raw)
            if len(pair) == 2 and pair[0][0] == "FROM" and pair[1][0] == "TO":
                intervals.add((pair[0][1], pair[1][1]))
        if "귀중" in raw or amended:
            text = _plain(raw).replace(" ", "")
            if "귀중" in text or (amended and _DATES.fullmatch(text)):
                dates.update("%04d%02d%02d" % tuple(map(int, match)) for match in _DATES.findall(text))
    if acc[:8] not in dates:
        return None
    try:
        filed = date.fromisoformat(acc[:8])
    except ValueError:
        return None
    term = None
    if len(intervals) == 1:
        begin, finish = next(iter(intervals))
        try:
            start, end = date.fromisoformat(begin), date.fromisoformat(finish)
        except ValueError:
            return None
        months = (end.year - start.year) * 12 + end.month - start.month + 1
        if (months in _TERM and start.day == 1 and end.day == calendar.monthrange(end.year, end.month)[1]
                and end < filed and _FORMS[_TERM[months][0]] == _FORMS[form[1]]):
            term = start, end, *_TERM[months]
    return dict(name=unescape(company[2]).strip(), form=_FORMS[form[1]], filed=filed.isoformat(),
                amendment=amended, term=term)


def _sections(blocks):
    """Select business, MD&A and investor risk prose. Exclude tables and boilerplate headings."""
    groups = defaultdict(list)
    for chapter, path, kind, seq, raw in blocks:
        if kind != "text" or not chapter or not _CHAPTER.match(chapter.strip()) or not raw:
            continue
        if re.search(r"<(?:table|script|style)\b", raw, re.I):
            continue
        title = (path or chapter).replace("␟", " / ").strip()
        lines = [_plain(s) for s in _LINE.split(raw)]
        body = "\n".join(s for s in lines if s and s not in (chapter, title.split(" / ")[-1]))
        if body:
            groups[title].append((seq, body))
    result = []
    for title, values in groups.items():
        content = "\n".join(body for _, body in values)
        if re.search(r"[가-힣A-Za-z]", content):
            result.append(dict(title=title, text=content, first_block=values[0][0], last_block=values[-1][0]))
    return result


def _facts(rows, term):
    if term is None:
        return []
    start, end, code, duration = term
    # Only regular fiscal periods with an explicit cover interval are eligible.
    year, month = divmod(end.year * 12 + end.month - 3, 12)
    quarter = date(year, month + 1, 1)
    selected = {}
    conflicts = set()
    for row in rows:
        bsns_year, form, stmt, concept, original, amount, cumulative, currency = row
        if form != code or bsns_year != str(end.year) or concept not in _TAGS:
            continue
        metric, allowed = _TAGS[concept]
        if stmt not in allowed or not currency or not re.fullmatch("[A-Z]{3}", currency):
            continue
        eps = metric.startswith("eps_")
        unit = currency + "/shares" if eps else currency
        if stmt == "BS":
            values = [(end, "instant", amount, "thstrm_amount")]
        elif stmt == "CF" or duration in ("annual", "quarter"):
            values = [(start, duration, amount, "thstrm_amount")]
        else:
            values = [(quarter, "quarter", amount, "thstrm_amount"),
                      (start, duration, cumulative, "thstrm_add_amount")]
        for since, kind, raw, column in values:
            if not raw or not re.fullmatch(r"-?[0-9]{1,30}(?:\.[0-9]{1,12})?", raw):
                continue
            if metric == "assets" and raw.startswith("-"):
                continue
            key = metric, kind
            value = raw if "." in raw else int(raw)
            if key in selected:
                if (selected[key]["value"], selected[key]["unit"]) != (value, unit):
                    conflicts.add(key)
                continue
            selected[key] = dict(metric=metric, concept=concept, value=value, unit=unit,
                                 period_start=since.isoformat(), period_end=end.isoformat(),
                                 period_kind=kind, current_period=True, statement=stmt,
                                 fs_div="CFS", account_name=original, reported_column=column,
                                 period_basis="DART_fiscal_cover", reprt_code=code)
    return [v for key, v in selected.items() if key not in conflicts]


def read(symbol: str, issuer_id: str, finance: Path | None, panel: Path | None, start: str, end: str) -> list[dict]:
    """Use verified filing covers even for filings with no searchable narrative."""
    import duckdb

    if (not re.fullmatch("[0-9A-Z]{6}", symbol) or not re.fullmatch("[0-9]{8}", issuer_id)
            or not int(issuer_id) or date.fromisoformat(start) > date.fromisoformat(end)):
        raise ValueError("종목코드, 공시 고유번호 또는 조회 기간 확인 필요")
    if panel is None:
        # The finance file carries fiscal years and labels, not explicit start/end dates.
        return []
    bounds = [start.replace("-", ""), end.replace("-", "")]
    facts = defaultdict(list)
    with duckdb.connect(":memory:", config={"threads": 1, "memory_limit": "512MB",
                        "autoinstall_known_extensions": False, "autoload_known_extensions": False}) as db:
        if finance is not None:
            db.read_parquet(_source(finance)).create_view("finance")
            required = {"rcept_no", "bsns_year", "reprt_code", "sj_div", "account_id", "account_nm",
                        "thstrm_amount", "currency", "stock_code", "corp_code", "fs_div", "collect_status"}
            fields = set(db.table("finance").columns)
            if required <= fields:
                cum = "thstrm_add_amount" if "thstrm_add_amount" in fields else "NULL"
                detail = "AND coalesce(trim(account_detail),'') IN ('','-')" if "account_detail" in fields else ""
                for acc, *row in db.execute(f"""
                    SELECT rcept_no, bsns_year, reprt_code, sj_div, account_id, account_nm,
                           thstrm_amount, {cum}, currency
                    FROM finance WHERE stock_code=? AND corp_code=? AND fs_div='CFS'
                      AND collect_status='collected' {detail} AND substr(rcept_no,1,8) BETWEEN ? AND ?
                      AND account_id IN (SELECT unnest(?)) AND sj_div IN ('BS','CF','IS','CIS')
                    ORDER BY rcept_no,account_id,sj_div DESC""", [symbol, issuer_id, *bounds, list(_TAGS)]).fetchall():
                    facts[acc].append(row)
        db.read_parquet(_source(panel)).create_view("panel")
        rows = db.execute("""
            SELECT rceptNo, chapter, sectionPath, leafType, blockOrder, contentRaw, corp, period
            FROM panel WHERE substr(rceptNo,1,8) BETWEEN ? AND ?
              AND ((coalesce(chapter, '')='' AND blockOrder<100)
                OR (leafType='text' AND regexp_matches(trim(chapter), '^(II|IV|XI|Ⅱ|Ⅳ|Ⅺ)[.]')))
            ORDER BY rceptNo, blockOrder""", bounds).fetchall()
    output = []
    for acc, rows_for_filing in groupby(rows, key=lambda r: r[0]):
        if not re.fullmatch("[0-9]{14}", acc):
            continue
        entries = list(rows_for_filing)
        if (any(r[6] != symbol or not isinstance(r[4], int) for r in entries)
                or len({r[7] for r in entries}) != 1):
            continue
        parts = [r[1:6] for r in entries]
        if len({p[3] for p in parts}) != len(parts):
            continue
        cover = _cover([p[4] for p in parts if not p[0] and p[4]], issuer_id, acc)
        if not cover:
            continue
        values = _facts(facts.get(acc, ()), cover.pop("term"))
        sections = _sections(parts)
        if sections or values:
            output.append(dict(cover, accession=acc, issuer_id=issuer_id, symbol=symbol,
                               source_url="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=" + acc,
                               panel_period=entries[0][7], text_status="matched" if sections else "no_prose",
                               sections=sections, facts=values))
    return output
