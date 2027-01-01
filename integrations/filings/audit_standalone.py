"""Select public DART audit evidence from identity-checked, local daily filing rows.

The source reader verifies the listing, receipt, fetch status and archive hash.
Never follow attachments. A notice states the issuer's disclosure, not an audit
report. Preserve that distinction in both the source title and the selected text.
"""

from datetime import date
from html import unescape
import re


_TABLE = re.compile(r"<TABLE\b[^>]*>.*?</TABLE\s*>", re.I | re.S)
_ROW = re.compile(r"<TR\b[^>]*>(.*?)</TR\s*>", re.I | re.S)
_CELL = re.compile(r"<T[DHEU]\b[^>]*>(.*?)</T[DHEU]\s*>", re.I | re.S)
_TITLE = re.compile(r"<TITLE\b[^>]*>(.*?)</TITLE>", re.S)
_PARA = re.compile(r"<P(?:\s[^>]*)?>(.*?)</P>", re.S)
_TAG = re.compile(r"<[^>]*>")
_HIDDEN = re.compile(r"<(?:script|iframe|object|embed)\b|display\s*:\s*none|visibility\s*:\s*hidden", re.I)
_SENSITIVE = re.compile(
    r"주민등록|외국인등록|여권번호|사업자등록번호|계좌번호|생년월일|전화번호|휴대폰|연락처|"
    r"이메일|전자우편|담당자|대표이사|대표자성명|본점소재지|자택|팩스|주소[：:]|"
    r"\d{6}[-‐‑–—]?[1-8]\d{6}|(?:\+82|0)(?:1[016789]|2|[3-6]\d)[-.)]\d{3,4}[-.]\d{4}|"
    r"@|https?://|<script|[\x00-\x08\x0b\x0c\x0e-\x1f]", re.I)
_COVER = re.compile(r'<TU\b([^>]*\bAUNIT="PERIOD(?:FROM|TO)"[^>]*)>([^<]*)</TU>')
_DATE = re.compile(r"([12]\d{3})\s*(?:년|[./-])\s*(\d{1,2})\s*(?:월|[./-])\s*(\d{1,2})\s*일?\.?")
_ALLOWED_VALUE = re.compile(
    r"(?:적정|부적정|한정|의견거절|비적정)(?:의견)?|미?해당(?:사항없음)?|"
    r"감사범위제한으로인한한정|해당사항없(?:다|음)|미?기재|예|아니오|아니요|유|무|있음|없음")
_DELAY = re.compile(r"감사보고서.{0,34}(?:지연|연기)|(?:지연|연기).{0,34}감사보고서")
_LATE = re.compile(r"지연|연기|기한내.{0,15}(?:어려|불가|못)|제출일자?를?경과|"
                   r"감사.{0,48}(?:진행중|진행되고|연장|아직|미완료|완료되지|완료하지못|종결이어려|지체|미수령)|"
                   r"제출시한.{0,30}(?:넘|이후)|제출기한.{0,30}(?:이후|초과|경과)")
_HEAD = re.compile(
    r"^(?P<modified>(?:한정의견|부적정의견|의견거절)(?:의)?근거)"
    r"|^(?P<basis>감사의견(?:의)?근거|의견근거)"
    r"|^(?P<opinion>감사의견|한정의견|부적정의견|의견거절)"
    r"|^(?P<concern>계속기업(?:관련|에관한|과관련된)?(?:중요한|유의적)?불확실성)"
    r"|^(?P<cam>핵심감사사항)"
    r"|^(?P<emphasis>강조사항)"
    r"|^(?P<other>기타사항|기타정보)"
    r"|^(?P<management>(?:연결|별도)?재무제표에대한경영진(?:과지배기구)?의책임)"
    r"|^(?P<auditor>(?:연결|별도)?재무제표감사에대한감사인의책임)")
_TYPES = {
    "modified": ("audit", "의견변형사유"), "basis": ("boilerplate", "감사의견 근거"),
    "opinion": ("audit", "감사의견"), "concern": ("audit", "계속기업"),
    "cam": ("audit", "핵심감사사항"), "emphasis": ("audit", "강조사항"),
    "other": ("audit", "기타사항"), "management": ("boilerplate", "경영진 책임"),
    "auditor": ("boilerplate", "감사인 책임"),
}
_NOTE = re.compile(r"^(?:주석\s*)?([1-9]\d?)\s*[.．](?!\d)\s*([가-힣A-Za-z].*)")


def _plain(raw):
    return " ".join(unescape(_TAG.sub(" ", raw.replace("&cr;", " "))).split())


def _compact(value):
    return "".join(value.split())


def _safe(text):
    return bool(text and not _SENSITIVE.search(_compact(text)))


def _entry(doc):
    raw, acc = doc.get("raw"), doc.get("accession")
    if (not isinstance(raw, str) or not raw.strip() or doc.get("fetch_status", "ok") != "ok"
            or not re.fullmatch("[0-9]{14}", acc or "")
            or not re.fullmatch("[0-9]{8}", doc.get("issuer_id") or "")
            or not int(doc["issuer_id"]) or not re.fullmatch(r"\d{4}-\d\d-\d\d", doc.get("filed") or "")):
        return None
    # Receipt prefixes occasionally predate publication. The verified catalogue
    # and day-file metadata establish the filing date when that occurs.
    day = doc["filed"].replace("-", "")
    if doc.get("source_path") == f"dart/direct/{acc}.html" and day == acc[:8]:
        if _compact(doc.get("report_name") or doc.get("form") or "") != "감사보고서제출":
            return None
    elif doc.get("source_path"):
        if doc["source_path"] != f"dart/allFilings/{day}.parquet":
            return None
    elif day != acc[:8]:
        return None
    try:
        date.fromisoformat(doc["filed"])
    except ValueError:
        return None
    form = _compact(doc.get("report_name") or doc.get("form") or "")
    if "자회사" in form or "손자회사" in form or "감사보고서" not in form:
        return None
    if "기타경영사항" in form and _DELAY.search(form):
        return "delay"
    if re.fullmatch(r"(?:\[(?:기재정정|첨부추가)\])?감사보고서제출"
                    r"(?:\((?:\d{2}|\d{4})(?:년|년?(?:사업)?[연년]도)(?:감사보고서재발행)?\))?", form):
        return "notice"
    match = re.fullmatch(r"(?:\[기재정정\])?(연결)?감사보고서(?:\(\d{4}[.]\d{1,2}\))?", form)
    if not match or "</DOCUMENT>" not in raw:
        return None
    ids = set(re.findall(r'<COMPANY-NAME\b[^>]*\bAREGCIK="([0-9]{8})"', raw))
    names = re.findall(r'<DOCUMENT-NAME\b[^>]*\bACODE="(\d+)"[^>]*>([^<]*)', raw)
    expected = ("00761", "연결감사보고서") if match[1] else ("00760", "감사보고서")
    if ids != {doc["issuer_id"]} or {(code, _compact(title)) for code, title in names} != {expected}:
        return None
    return "CFS" if match[1] else "OFS"


def _rows(table):
    for number, tr in enumerate(_ROW.findall(table), 1):
        cells = [_plain(s) for s in _CELL.findall(tr)]
        if cells:
            yield number, cells


def _date(value):
    match = _DATE.fullmatch(value.strip())
    if match:
        try:
            return date(*map(int, match.groups())).isoformat()
        except ValueError:
            pass
    return None


def _section(kind, title, scope, topic, text):
    return dict(kind=kind, title=title, scope=scope, topic=topic, text=text)


def _notice(raw):
    """Use only the explicitly labelled current column. Never index financial data rows."""
    entries, dates = [], []
    if "감사보고서제출" not in _compact(_plain(raw[:6000])):
        return entries, dates
    for pos, match in enumerate(_TABLE.finditer(raw), 1):
        table = match[0]
        if "감사" not in table or _HIDDEN.search(table):
            continue
        caption = _compact(_plain(raw[max(0, match.start()-450):match.start()]))
        caption = caption[caption.rfind("["):]
        if "연결재무제표" in caption:
            scope = "CFS"
        elif "별도재무제표" in caption or "개별재무제표" in caption:
            scope = "OFS"
        else:
            scope = "unknown"
        rows = list(_rows(table))
        if not rows:
            continue
        if scope == "unknown" and not any("감사의견등" in _compact(r[0]) for _, r in rows):
            continue
        header = [_compact(c) for c in rows[0][1][1:]]
        now = [i for i, key in enumerate(header) if key in ("당해사업연도", "당기", "당사업연도")]
        if len(now) != 1:
            continue
        for n, cells in rows[1:]:
            if len(cells) < len(header) + 1:
                continue
            labels = _compact("".join(cells[:-len(header)]))
            value = cells[-len(header) + now[0]]
            label = cells[0]
            if labels.endswith("결산기간시작일") or labels == "종료일":
                dates.append(("period_end" if labels == "종료일" else "period_start", _date(value)))
                continue
            if re.fullmatch(r"(?:가[.]|[-ㆍ])?감사의견(?:\(당해사업년도\))?", labels):
                topic = "감사의견"
            elif "계속기업" in labels and "해당여부" in labels:
                topic = "계속기업 사유 해당여부"
            elif "계속기업" in labels and "기재여부" in labels:
                topic = "계속기업 기재여부"
            elif "내부회계관리제도" in labels and "의견" in labels and "여부" in labels:
                topic = "내부회계관리제도"
            else:
                continue
            if _ALLOWED_VALUE.fullmatch(_compact(value)) and _safe(label):
                title = f"감사보고서 제출 안내 · 표 {pos} 행 {n}"
                text = " | ".join((rows[0][1][1+now[0]], label, value))
                entries.append(_section("audit", title, scope, topic, text))
    return entries, dates


def _delay(raw):
    result = []
    for i, match in enumerate(_TABLE.finditer(raw), 1):
        if _HIDDEN.search(match[0]):
            continue
        rows = list(_rows(match[0]))
        if not any(_compact(r[0]).endswith("제목") and _DELAY.search(_compact(r[-1])) for _, r in rows):
            continue
        for n, cells in rows:
            if (len(cells) == 2 and _compact(cells[0]).endswith(("주요내용", "지연사유", "연기사유"))
                    and _safe(cells[1]) and len(cells[1]) >= 30
                    and "감사" in cells[1] and _LATE.search(_compact(cells[1]))):
                result.append(_section("audit", f"기타경영사항 · 표 {i} 행 {n}", "unknown",
                                       "감사보고서 제출 지연", cells[1]))
    return result


def period(doc: dict) -> dict[str, str]:
    """Only explicit cover/current-period dates and a labelled initial filing date."""
    source = _entry(doc)
    if not source or source == "delay":
        return {}
    raw = doc["raw"]
    if source == "notice":
        _, values = _notice(raw)
    else:
        values = []
        for attrs, displayed in _COVER.findall(raw):
            coded = re.search(r'AUNITVALUE="([0-9]{8})"', attrs)
            value = _date(displayed)
            if not coded or not value or value.replace("-", "") != coded[1]:
                return {}
            values.append(("period_start" if '"PERIODFROM"' in attrs else "period_end", value))
    result = {}
    for key in ("period_start", "period_end"):
        found = {value for k, value in values if k == key}
        if len(found) == 1 and None not in found:
            result[key] = next(iter(found))
    end = result.get("period_end")
    if not end or end >= doc["filed"] or result.get("period_start", end) > end:
        return {}
    form = doc.get("report_name") or doc.get("form", "")
    if "정정" in form:
        original = {_date(row[-1]) for _, row in _rows(raw[:30000])
                    if len(row) >= 2 and "최초제출일" in _compact(row[0])}
        if len(original) == 1 and None not in original:
            day = next(iter(original))
            if end < day <= doc["filed"]:
                result["original_filed"] = day
    return result


def _paragraphs(section):
    # Signatures, contact details and tabular financial amounts are out of scope.
    article = _TABLE.sub("", section)
    for number, match in enumerate(_PARA.finditer(article), 1):
        if _HIDDEN.search(match[1]):
            continue
        # DART often places a heading and the next paragraph in a single P.
        chunks = re.split(r"<BR\s*/?>|&cr;|(?=<SPAN\b[^>]*USERMARK=\"[^\"]*\bB\b)", match[1])
        for chunk in chunks:
            line = _plain(chunk)
            if line:
                for piece in re.split(r"(?<=[.])\s*(?=(?:감사의견근거|기타사항|강조사항|핵심감사사항|"
                                      r"(?:연결)?재무제표(?:감사)?에 대한 (?:감사인|경영진)))", line):
                    yield number, piece


def _emit(title, kind, scope, topic, lines):
    if not lines:
        return []
    start, end = lines[0][0], lines[-1][0]
    span = str(start) if start == end else f"{start}~{end}"
    text = "\n".join(line for _, line in lines)
    if len(text) < 15 or not _safe(topic) or not _safe(text):
        return []
    return [_section(kind, f"{title} · 원문 문단 {span}", scope, topic, text)]


def _opinion(title, scope, raw):
    pieces, out = [], []
    category = None
    for number, line in _paragraphs(raw):
        clean = _compact(line)
        heading = _HEAD.match(clean)
        if heading and not clean.startswith(("감사의견에", "감사의견을", "감사의견과", "감사의견은")):
            category = heading.lastgroup
        elif category is None and (clean.startswith(("우리는", "본감사인은")) or "우리의의견으로는" in clean):
            category = "opinion"
        elif category == "opinion" and clean.startswith(("우리는대한민국의회계감사기준", "우리는회계감사기준")):
            category = "basis"
        if category is None or not _safe(line):
            continue
        kind, topic = _TYPES[category]
        if category == "cam" and ("별도의의견을" in clean or "핵심감사사항은" in clean):
            kind, topic = "boilerplate", "핵심감사사항 정의"
        if category == "modified" and re.search(r"^우리는(?:대한민국의)?회계감사기준에따라", clean):
            category = "basis"
            kind, topic = _TYPES[category]
        if not pieces or pieces[-1][:2] != (kind, topic):
            pieces.append((kind, topic, []))
        pieces[-1][2].append((number, line))
    for kind, topic, lines in pieces:
        body = _compact("".join(line for _, line in lines))
        if topic == "감사의견":
            # A bold heading can be broken into several short XML span runs.
            if body.endswith("감사의견근거"):
                end = ""
                while lines and len(end) < len("감사의견근거"):
                    end = _compact(lines.pop()[1]) + end
                if end != "감사의견근거":
                    continue
            if not re.search(r"의견으로는|의견을표명하지|의견을표명할수없|공정하게표시|"
                             r"의견거절|부적정의견|한정의견", body):
                continue
        if topic == "감사의견 근거" and not re.search("감사기준|감사증거|독립적", body):
            continue
        out.extend(_emit(title, kind, scope, topic, lines))
    return out


def _notes(title, scope, raw):
    result, lines = [], []
    active, topic = 0, "재무제표 주석"
    for number, line in _paragraphs(raw):
        mark = _NOTE.match(line)
        if mark and int(mark[1]) > active:
            result.extend(_emit(title, "notes", scope, topic, lines))
            active = int(mark[1])
            label = re.split(r"\s*\(\d+\)|\s*[\[：:]", mark[2], maxsplit=1)[0].strip()
            if not (1 <= len(label) <= 48 and _safe(label)) or re.search(r"[.。]|입니다|습니다", label):
                label = "재무제표 주석"
            topic = f"{active}. {label}" if label != "재무제표 주석" else label
            lines = []
        if active and _safe(line):
            lines.append((number, line))
    result.extend(_emit(title, "notes", scope, topic, lines))
    return result


def extract(doc: dict) -> list[dict]:
    """Return only sections independently evidenced by this exact DART receipt."""
    basis = _entry(doc)
    if not basis:
        return []
    raw = doc["raw"]
    if basis == "notice":
        return _notice(raw)[0]
    if basis == "delay":
        return _delay(raw)
    headings = list(_TITLE.finditer(raw))
    report = "연결감사보고서" if basis == "CFS" else "감사보고서"
    result = []
    for n, title in enumerate(headings):
        heading = _compact(_plain(title[1]))
        end = headings[n+1].start() if n+1 < len(headings) else len(raw)
        section = raw[title.end():end]
        label = f"{report} · {heading} · 표제 {n+1}"
        if heading in ("독립된감사인의감사보고서", "독립된감사인의연결감사보고서", "외부감사인의감사보고서"):
            result.extend(_opinion(label, basis, section))
        elif heading in ("주석", "재무제표에대한주석", "연결재무제표에대한주석", "재무제표주석", "연결재무제표주석"):
            if ("연결" in heading and basis == "OFS") or ("separate financial" in title[0] and basis == "CFS"):
                continue
            result.extend(_notes(label, basis, section))
    return result
