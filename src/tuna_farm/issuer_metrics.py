"""Issuer-defined operating metrics. A match is a candidate until the filing is checked."""

import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from html import unescape
from io import BytesIO

# Public company identifiers only. No idea names, internal limits or analyst notes.
ISSUERS = {
    "MOD": (
        "0000067347",
        "investors.modexussolutions.com",
        "Modine|Modexus",
        "모딘",
        "dc",
    ),
    "AAON": ("0000824142", "investors.theaaongroup.com", "AAON", "AAON", "backlog"),
    "VRT": ("0001674101", "investors.vertiv.com", "Vertiv", "버티브", "backlog"),
    "NICE": ("0001003935", "www.nice.com", "NiCE", "나이스", "arr"),
    "PATH": ("0001734722", "ir.uipath.com", "UiPath", "유아이패스", "nrr"),
    "SNOW": (
        "0001640147",
        "investors.snowflake.com",
        "Snowflake",
        "스노우플레이크",
        "nrr",
    ),
    "CRM": (
        "0001108524",
        "investor.salesforce.com",
        "Salesforce",
        "세일즈포스",
        "agentforce",
    ),
    "NOW": ("0001373715", "investor.servicenow.com", "ServiceNow", "서비스나우", "nrr"),
}
LABELS = {
    "dc": "데이터센터 매출 비중",
    "backlog": "전사 수주잔고",
    "arr": "AI ARR",
    "agentforce": "에이전트포스 ARR",
    "nrr": "순매출유지율",
    "cloud": "클라우드 NRR",
}
_DATE = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{1,2}, 20\d\d"


def plain(data):
    text = data.decode("utf-8-sig", errors="replace")
    text = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>|<!--.*?-->", " ", text)
    return " ".join(unescape(re.sub("<[^>]*>", " ", text)).split())


def _date(raw):
    return datetime.strptime(raw[:3] + raw[raw.index(" ") :], "%b %d, %Y").date()


def dates(symbol, text, today):
    if not re.search(ISSUERS[symbol][2], text[:180], re.IGNORECASE):
        raise ValueError("발표 기업 불일치")
    pub = re.search(_DATE, text)
    end = re.search(
        r"\bquarter(?: and full year)?(?: fiscal 20\d\d)? ended (" + _DATE + ")",
        text,
        re.IGNORECASE,
    )
    if not pub:
        raise ValueError("발표일 미확인")
    if symbol == "AAON":
        end = re.search(r"(?:Backlog|As of) (" + _DATE + ")", text)
    if not end:
        raise ValueError("분기말 미확인")
    filed, period = _date(pub[0]), _date(end[1])
    if not 0 < (filed - period).days < 100 or filed > today:
        raise ValueError("공시 기준일 확인 필요")
    return period.isoformat(), filed.isoformat()


def _one(text, pattern):
    matches = list(re.finditer(pattern, text, re.IGNORECASE))
    if not matches:
        return None
    if len({m.groups() for m in matches}) > 1:
        raise ValueError("같은 지표에 다른 값이 있어 대조 필요")
    return matches[0]


def _metric(value, unit, phrase, section, *, inputs=None, op="="):
    return {
        "value": str(value),
        "unit": unit,
        "op": op,
        "phrase": phrase,
        "section": section,
        "inputs": inputs or [],
    }


def _external(text, end):
    table = re.search(
        r"Organic sales and organic sales growth \(unaudited\) \(In millions\) Three months ended ("
        + _DATE
        + r") .{0,240}?External .{0,190}?Net sales: Data Centers \$ ([\d,.]+)"
        r" .{1,130}?Commercial HVAC ([\d,.]+) .{1,130}?Performance Technologies ([\d,.]+)"
        r" .{1,140}?Net Sales \$ ([\d,.]+) ",
        text,
        re.IGNORECASE,
    )
    if not table or _date(table[1]).isoformat() != end:
        return None
    parts = [Decimal(x.replace(",", "")) for x in table.groups()[1:]]
    if min(parts) < 0 or sum(parts[:3]) != parts[3] or not parts[3]:
        raise ValueError("사업부 외부 매출 합계와 연결 순매출 불일치")
    share = (100 * parts[0] / parts[3]).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    return _metric(
        share,
        "%",
        table[2],
        "Organic sales · External Sales",
        inputs=list(map(str, parts)),
    )


def _backlog(text, end):
    headline = _one(
        text, r"Total backlog increased [\d.]+% year-over-year to \$([\d.]+) billion"
    )
    if not headline:
        return None
    rounded = Decimal(headline[1])
    if "Backlog " + date.fromisoformat(end).strftime("%B ") not in text:
        return _metric(rounded, "bn", headline[0], "Backlog · 반올림 발표액")
    table = re.search(
        r"Backlog ("
        + _DATE
        + r") "
        + _DATE
        + " "
        + _DATE
        + r" \(in thousands\) AAON-branded products \$ ([\d,]+) \$ [\d,]+ \$ [\d,]+"
        r" BASX-branded products ([\d,]+) [\d,]+ [\d,]+ \$ ([\d,]+) ",
        text,
    )
    if not table or _date(table[1]).isoformat() != end:
        raise ValueError("수주잔고 표의 기준일 또는 열 확인 필요")
    a, b, total = (int(v.replace(",", "")) for v in table.groups()[1:])
    if (
        a + b != total
        or (Decimal(total) / 10**6).quantize(Decimal(".1"), rounding=ROUND_HALF_UP)
        != rounded
    ):
        raise ValueError("브랜드별 수주잔고 합계와 발표액 불일치")
    return _metric(total, "k", table[4], "Backlog · AAON + BASX", inputs=[a, b])


def extract(symbol, text, end):
    """Keep scopes separate. In particular, orders growth, ACV and renewal are not substitutes."""
    if symbol == "MOD":
        return _external(text, end)
    if symbol == "AAON":
        return _backlog(text, end)
    if symbol == "VRT":
        m = _one(text, r"backlog (?:increased to|of|was) \$([\d.]+) billion")
        return _metric(Decimal(m[1]), "bn", m[0], "Backlog") if m else None
    if symbol == "NICE":
        m = _one(text, r"\bAI ARR (?:reached|reaching) \$([\d,.]+) million")
        return (
            _metric(Decimal(m[1].replace(",", "")), "m", m[0], "AI ARR") if m else None
        )
    if symbol == "CRM":
        m = _one(text, r"\bAgentforce ARR (exceeded|reached|was) \$([\d.]+) billion")
        if not m:
            return None
        return _metric(
            Decimal(m[2]),
            "bn",
            m[0],
            "Agentforce ARR",
            op=">" if m[1].lower() == "exceeded" else "=",
        )
    pattern = {
        "PATH": r"Dollar[ -]based net retention rate of (\d{1,3}) percent",
        "SNOW": r"Net revenue retention rate of (\d{1,3})%",
        "NOW": r"\bNet revenue retention rate (?:of|was) (\d{1,3})%",
    }[symbol]
    m = _one(text, pattern)
    return _metric(int(m[1]), "%", m[0], "Financial highlights") if m else None


def cloud_slide(page, end, amount):
    d = date.fromisoformat(end)
    quarter = "Q" + str(d.month // 3)
    if (
        not page.startswith(f"{quarter} {d.year} Cloud Growth")
        or f"LTM {quarter}/{d.year}" not in page
        or "Cloud NRR" not in page
        or "Self-Service" not in page
        or "ARR" not in page
    ):
        raise ValueError("발표자료의 지표 정의 또는 기간 미확인")
    row = _one(page, r"\$([\d,]+)M \d+% \d+% (\d+)%")
    if not row or Decimal(row[1].replace(",", "")) != Decimal(amount):
        raise ValueError("발표자료와 보도자료의 AI ARR 대조 필요")
    return _metric(int(row[2]), "%", row[0], "실적 발표자료 7쪽 · LTM Cloud NRR")


def slide_from_pdf(raw, end, amount):
    from pypdf import PdfReader

    pdf = PdfReader(BytesIO(raw))
    page = pdf.pages[6].extract_text(extraction_mode="layout")
    return cloud_slide(" ".join(page.split()), end, amount)


def aaon_original(raw, end, rounded):
    """Reconcile an agent-discovered quarterly report with its release, before any amendment."""
    from pypdf import PdfReader

    doc = PdfReader(BytesIO(raw))
    cover = " ".join(doc.pages[0].extract_text().split())
    period = re.search(r"quarterly period ended (" + _DATE + ")", cover, re.IGNORECASE)
    if (
        not period
        or _date(period[1]).isoformat() != end
        or not re.search("AAON", cover, re.IGNORECASE)
    ):
        raise ValueError("분기보고서 표지 확인")
    for i in range(1, min(65, len(doc.pages))):
        page = " ".join(doc.pages[i].extract_text(extraction_mode="layout").split())
        table = re.search(
            r"historical backlog levels: (" + _DATE + r") .{1,65}?\(in thousands\) "
            r"AAON-branded Products \$ ([\d,]+) \$ [\d,]+ \$ [\d,]+ "
            r"BASX-branded Products ([\d,]+) [\d,]+ [\d,]+ Total Backlog \$ ([\d,]+) ",
            re.sub(r",(?=20\d\d\b)", ", ", page),
            re.IGNORECASE,
        )
        if table and _date(table[1]).isoformat() == end:
            a, b, total = [int(x.replace(",", "")) for x in table.groups()[1:]]
            if a + b != total or (Decimal(total) / 10**6).quantize(
                Decimal(".1"), rounding=ROUND_HALF_UP
            ) != Decimal(rounded):
                raise ValueError("분기보고서와 실적 발표의 수주잔고 대조 필요")
            return _metric(
                total,
                "k",
                table[4],
                f"최초 10-Q {i + 1}쪽 · AAON + BASX",
                inputs=[a, b],
            ), i + 1
    raise ValueError("분기보고서에서 표 미확인")


def amended_backlog(text, old_end, new_end):
    table = re.search(
        r"Backlog ("
        + _DATE
        + r") ("
        + _DATE
        + r") "
        + _DATE
        + r" \(in thousands\) AAON-branded products \$ [\d,]+ \$ ([\d,]+) \$ [\d,]+"
        r" BASX-branded products [\d,]+ ([\d,]+) [\d,]+ \$ [\d,]+ \$ ([\d,]+) ",
        text,
    )
    if (
        not table
        or _date(table[1]).isoformat() != new_end
        or _date(table[2]).isoformat() != old_end
    ):
        return None
    a, b, total = (int(v.replace(",", "")) for v in table.groups()[2:])
    if a + b != total:
        raise ValueError("정정 수주잔고 확인 필요")
    return _metric(total, "k", table[5], "Backlog · 비교 열", inputs=[a, b])
