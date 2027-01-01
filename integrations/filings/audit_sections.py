"""Extract filing evidence from local DartLab panels, without inferring an audit opinion.

For EDGAR panels the caller must supply accessions already verified against CIK
and filing metadata. Those panels carry a ticker and accession but no CIK.
Titles retain source block numbers, including the original DART audit table.
"""

from collections import defaultdict
from functools import lru_cache
from html import unescape
from itertools import groupby
from pathlib import Path
import re


_TAG = re.compile(r"<[^>]*>")
_LINE = re.compile(r"</(?:P|TR|TITLE)>|<BR\b[^>]*>", re.I)
_COMPANY = re.compile(r'<COMPANY-NAME\b[^>]*\bAREGCIK="([0-9]{8})"')
_TR = re.compile(r"<TR\b[^>]*>(.*?)</TR>", re.S | re.I)
_CELL = re.compile(r"<T[HDEU]\b([^>]*)>(.*?)</T[HDEU]>", re.S | re.I)
_SPAN = re.compile(r'ROWSPAN="(\d+)"', re.I)
_AUDIT_FIELDS = ("감사의견", "의견변형사유", "계속기업", "강조사항", "핵심감사사항")
_OMISSION = re.compile(r"(?:기업공시서식|작성기준|분기보고서|반기보고서).{0,90}(?:생략|기재하지|작성하지)")
_KR_LAW = re.compile(r"감사인의 책임은|감사의 목적은|합리적인 확신을 얻|감사기준에 따른 우리의 책임")
_DART_NOTES = re.compile(r"(?:연결|별도|개별)?재무제표(?:에대한|의)?주석")
_PROSE = re.compile(r"[가-힣](?:다[.]|니다|함[.]|음[.])")


def _plain(raw):
    return " ".join(unescape(_TAG.sub(" ", raw)).split())


def _put(out, index, kind, title, scope, topic, text):
    if text and text.strip():
        out[kind, title, scope, topic].append((index, text.strip()))


def _sections(out):
    sections = []
    for (kind, title, scope, topic), lines in out.items():
        start, stop = lines[0][0], lines[-1][0]
        span = str(start) if start == stop else f"{start}~{stop}"
        sections.append(dict(kind=kind, title=f"{title} · 원문 블록 {span}",
                             scope=scope, topic=topic, text="\n".join(text for _, text in lines)))
    return sections


def _opinion_table(out, index, title, raw):
    """Read the explicit fiscal-year and report-type columns, including merged cells."""
    rows = iter(_TR.findall(raw))
    header = []
    for row in rows:
        header = ["".join(_plain(s).split()) for _, s in _CELL.findall(row)]
        if "사업연도" in header and "감사의견" in header and "감사인" in header:
            break
    else:
        return
    if header[0] != "사업연도" or len(set(header)) != len(header):
        return
    span, year, prefix = 0, "", ""
    for row in rows:
        cells = _CELL.findall(row)
        values = [_plain(body) for _, body in cells]
        if span:
            values.insert(0, year)
            span -= 1
        elif cells:
            year = values[0]
            if match := _SPAN.search(cells[0][0]):
                span = max(0, int(match[1]) - 1)
            label = "".join(year.split())
            if re.search(r"전(?:전)?(?:기|분기|반기|년|사업연도)", label):
                prefix = "비교연도 · "
            elif re.search(r"당(?:기|분기|반기|년|사업연도)", label):
                prefix = ""
            else:
                prefix = "연도 미확인 · "
        if len(values) != len(header) or not values[0]:
            continue
        fields = dict(zip(header, values))
        report = fields.get("구분", "")
        compact = "".join(report.split())
        scope = "unknown"
        if compact in ("연결감사보고서", "연결재무제표", "연결"):
            scope = "CFS"
        elif compact in ("별도감사보고서", "별도재무제표", "별도", "개별재무제표"):
            scope = "OFS"
        elif compact == "감사보고서" and "연결감사보고서" in raw:
            scope = "OFS"
        for name, value in fields.items():
            topic = next((item for item in _AUDIT_FIELDS if name.startswith(item)), None)
            if topic and value not in ("", "-", "–", "—"):
                line = " | ".join(filter(None, (values[0], report, fields["감사인"], name, value)))
                _put(out, index, "audit", title, scope, prefix + topic, line)


@lru_cache(maxsize=2048)
def _note_scope(path, xbrl):
    label = "".join(path.split())
    if not _DART_NOTES.search(label):
        return None
    basis = "unknown"
    if "연결재무제표" in label:
        basis = "CFS"
    elif re.search(r"(?:별도|개별|5\.)재무제표", label):
        basis = "OFS"
    tag = (xbrl or "")[:5]
    if tag in ("NT_C_", "NT_S_"):
        marked = "CFS" if tag == "NT_C_" else "OFS"
        if basis not in (marked, "unknown"):
            return None
        return marked
    return basis


def _kr(rows, issuer_id):
    issuers = {key for _, chapter, _, _, _, _, raw in rows if not chapter
               for key in _COMPANY.findall(raw)}
    if issuers != {issuer_id}:
        return []
    out = defaultdict(list)
    for index, chapter, path, leaf, xbrl, kind, raw in rows:
        if not chapter or not raw or "<script" in raw or "<SCRIPT" in raw:
            continue
        title = (path or chapter).replace("␟", " / ").strip()
        if chapter.startswith(("V.", "Ⅴ.")) and kind == "table":
            if "감사의견" in raw or "감사 의견" in raw:
                _opinion_table(out, index, title, raw)
            continue
        scope = _note_scope(title, xbrl) if chapter.startswith(("III.", "Ⅲ.")) else None
        if scope:
            # In newer DART files even long paragraphs are wrapped in layout tables.
            # Preserve prose rows, never turn a numeric cell grid into a sentence.
            if "<TABLE-GROUP" in raw or raw.lstrip().startswith("<TITLE"):
                continue
            topic = (leaf or "").strip() or "재무제표 주석"
            heading = f"{title} / {topic}" if topic not in title else title
            for part in _LINE.split(raw):
                line = _plain(part)
                if len(line) < 10 or (kind == "table" and not _PROSE.search(line)):
                    continue
                if _OMISSION.search(line):
                    _put(out, index, "boilerplate", heading, scope, "기재 생략", line)
                elif re.search("계속기업.{0,30}(?:불확실성|존속능력|유의적 의문)", line):
                    _put(out, index, "notes", heading, scope, "계속기업", line)
                else:
                    _put(out, index, "notes", heading, scope, topic, line)
        elif kind == "text":
            for part in _LINE.split(raw):
                line = _plain(part)
                if _OMISSION.search(line):
                    _put(out, index, "boilerplate", title, "unknown", "기재 생략", line)
                elif chapter.startswith(("V.", "Ⅴ.")) and len(line) >= 20:
                    if _KR_LAW.search(line):
                        _put(out, index, "boilerplate", title, "unknown", "감사인 책임", line)
                    elif topic := next((key for key in ("계속기업", "핵심감사사항", "감사의견")
                                        if key in line), None):
                        _put(out, index, "audit", title, "unknown", topic + " 설명", line)
    return _sections(out)


_REPORT = re.compile(r"\breport of (?:the )?independent regist\s*ered public accounting firm\b", re.I)
_OPINION = re.compile(r"\bopinions? on the (?:consolidated )?financial statements\b|"
                      r"\bwe have audited the (?:accompanying )?(?:consolidated )?(?:financial statements|balance sheets?)", re.I)
_NOTE_TITLE = re.compile(r"\bnotes? to (?:the )?(?:(?:unaudited|condensed|interim|consolidated|combined) )*"
                         r"financi\s*al statements\b", re.I)
_NOTE = re.compile(r"\bNOTE\s+(\d{1,3})(?:\s*[.–—:−-](?!\d)|\s+(?=(?-i:[A-Z]{3})))", re.I)
_CAPS = re.compile(r"^(?:[A-Z]{2,}[,]?(?:\s+|$)|[(][A-Z]+[)][,]?\s+|[&/-]\s+){1,14}")
_CROSS_REF = re.compile(r"(?:see|in|to|under|of|and|per|refer to|described in)\s*$", re.I)
_CAM_HEADER = re.compile(r"\b(?:Critical Audit Matters?|Key Audit Matters?) The (?:critical|key) audit matter")
_CAM_INTRO = re.compile(r"^(?:the )?(?:critical|key) audit matters? .{0,1800}?"
                        r"(?:to which (?:it|they) relate[s]?|to which (?:the )?matters? relate[s]?)\.", re.I)
_CAM_TABLE = re.compile(r"description of the matter|how we addressed|critical audit matter|our audit response", re.I)
_GOING = re.compile(r"\bgoing concern\b", re.I)


def _note_topic(match, text, raw):
    """Use a typographically distinct heading, never a topic inferred from the prose."""
    label = f"Note {int(match[1])}"
    rest = text[match.end():match.end() + 180].strip()
    if heading := _CAPS.match(rest):
        name = heading[0].strip()
        if len(name) >= 4 and name[-1].isalpha() and name not in ("NOTE", "THE COMPANY"):
            return label + " · " + name
    if "\n" in raw:
        for line in raw.splitlines():
            title = line.strip()
            mark = _NOTE.match(title)
            if mark and mark[1] == match[1]:
                name = title[mark.end():].strip()
                if 3 <= len(name) <= 95 and not re.search(r"[.;!?]", name):
                    return label + " · " + name
    return label


def _audit_text(out, index, title, scope, text):
    # The standard audit procedures and independence language are not findings.
    label = "감사의견"
    for part in re.split(r"(?=\b(?:Basis for Opinions?|Critical Audit Matters?|Key Audit Matters?)\b)", text):
        part = part.strip()
        if not part:
            continue
        if part.lower().startswith("basis for opinion"):
            label = "감사인 책임"
        elif part.lower().startswith(("critical audit matter", "key audit matter")):
            label = "핵심감사사항"
            # An introductory definition by itself is not a company-specific CAM.
            intro = _CAM_INTRO.match(part)
            if intro:
                _put(out, index, "boilerplate", title, scope, "핵심감사사항 정의", intro[0])
                part = part[intro.end():].strip()
        if len(part) < 28:
            continue
        if _GOING.search(part):
            _put(out, index, "audit", title, scope, "계속기업", part)
        else:
            kind = "boilerplate" if label == "감사인 책임" else "audit"
            _put(out, index, kind, title, scope, label, part)


def _us(rows):
    out = defaultdict(list)
    active, scope, section, cam, topic = None, "unknown", "", False, ""
    for index, _, path, _, _, kind, raw in rows:
        title = path.replace("␟", " / ").strip()
        if title != section:
            active, scope, cam = None, "unknown", False
            section = title
        if kind == "table":
            if cam:
                text = _plain(raw)
                if _CAM_TABLE.search(text):
                    _put(out, index, "audit", title, scope, "핵심감사사항", text)
            continue
        lower = raw.lower()
        if active is None and not cam and not any(
            s in lower for s in ("note", "report of", "critical audit matter", "key audit matter")
        ):
            continue
        text = " ".join(raw.split())
        reports = list(_REPORT.finditer(text)) if "report of" in lower else []
        if reports:
            active, cam = None, False
            for j, start in enumerate(reports):
                stop = reports[j + 1].start() if j + 1 < len(reports) else len(text)
                body = text[start.end():stop].split("/s/")[0]
                if not _OPINION.search(body[:520]) or "we have audited" not in body[:900].lower():
                    continue
                scope = "CFS" if "consolidated" in body[:640].lower() else "unknown"
                _audit_text(out, index, title, scope, body)
                cam = bool(re.search(r"critical audit matter|key audit matter", body, re.I))
            continue
        if "audit matter" in lower and (heading := _CAM_HEADER.search(text)):
            body = text[heading.start():].split("/s/")[0]
            scope = "CFS" if "consolidated financial statements" in body[:640].lower() else "unknown"
            _audit_text(out, index, title, scope, body)
            active, cam = None, "/s/" not in text
            continue
        if cam:
            if _CAM_TABLE.search(text):
                _put(out, index, "audit", title, scope, "핵심감사사항", text.split("/s/")[0])
            if "/s/" in text:
                cam = False
            continue
        if active is None and "note" not in lower:
            continue
        cursor = 0
        for match in _NOTE.finditer(text) if "note" in lower else ():
            if _CROSS_REF.search(text[max(0, match.start()-18):match.start()]):
                continue
            n = int(match[1])
            if active is None:
                prefix = text[max(0, match.start()-240):match.start()]
                headers = list(_NOTE_TITLE.finditer(prefix))
                if n != 1 or not headers:
                    continue
                if re.search(r"(?:see|refer to)(?: the)?(?: accompanying)?\s*$",
                             prefix[:headers[-1].start()], re.I):
                    continue
                scope = "CFS" if "consolidated" in headers[-1][0].lower() else "unknown"
            elif n > active:
                _put(out, index, "notes", title, scope, topic, text[cursor:match.start()])
            else:
                continue
            active, cursor = n, match.start()
            topic = _note_topic(match, text, raw)
        if active is not None:
            _put(out, index, "notes", title, scope, topic, text[cursor:])
    return _sections(out)


def _docs(db, accessions, symbol, issuer_id):
    entries = db.execute("""
        SELECT accession_no, section_order, section_title, section_content, cik, ticker, filing_url
        FROM panel WHERE accession_no IN (SELECT unnest(?)) ORDER BY accession_no,section_order
    """, [accessions]).fetchall()
    for acc, group in groupby(entries, key=lambda row: row[0]):
        records = list(group)
        if any(seq != i or cik != issuer_id or ticker != symbol or not title or not body
               or not re.fullmatch(r"https://www\.sec\.gov/Archives/edgar/data/"
                                   rf"(?:{issuer_id}|{int(issuer_id)})/{acc.replace('-', '')}/"
                                   r"[A-Za-z0-9_.-]+\.(?:html?|txt)", url or "")
               for i, (_, seq, title, body, cik, ticker, url) in enumerate(records)):
            continue
        yield acc, [(seq, "", title, "", "", "text", "\n".join(
            s for s in raw.splitlines() if not s.lstrip().startswith("|")))
                    for _, seq, title, raw, *_ in records]


def _blocks(db, accessions, symbol, kr):
    # Project only helpful blocks. An unrelated block with a reused identifier
    # or duplicate position invalidates that whole accession.
    valid = db.execute("""
        SELECT rceptNo FROM panel WHERE rceptNo IN (SELECT unnest(?))
        GROUP BY rceptNo HAVING count(*) = count(DISTINCT blockOrder)
        AND bool_and(corp IS NOT DISTINCT FROM ?) AND min(blockOrder)>=0
    """, [accessions, symbol]).fetchall()
    if not valid:
        return
    if kr:
        predicate = """
            (coalesce(chapter,'')='' AND blockOrder<100)
            OR (regexp_matches(chapter, '^(III|Ⅲ)[.]') AND contains(sectionPath,'주석')
                AND (leafType='text' OR ((contains(contentRaw,'BORDER="0"') OR contains(contentRaw,'<P>'))
                     AND (contains(contentRaw,'다.') OR contains(contentRaw,'니다')
                          OR contains(contentRaw,'함.') OR contains(contentRaw,'음.')))))
            OR (regexp_matches(chapter, '^(V|Ⅴ)[.]') AND
                (leafType='text' OR contains(contentRaw,'감사의견') OR contains(contentRaw,'감사 의견')))
            OR (leafType='text' AND (contains(contentRaw,'기재하지') OR contains(contentRaw,'생략')))
        """
    else:
        predicate = """leafType='text' OR contains(contentRaw,'Matter')
                       OR contains(contentRaw,'Audit Response')"""
    entries = db.execute(f"""
        SELECT rceptNo, blockOrder, chapter, sectionPath, blockLeaf, xbrlClass, leafType, contentRaw
        FROM panel WHERE rceptNo IN (SELECT unnest(?)) AND contentRaw IS NOT NULL AND ({predicate})
        ORDER BY rceptNo,blockOrder""", [[row[0] for row in valid]]).fetchall()
    for acc, group in groupby(entries, key=lambda row: row[0]):
        yield acc, [row[1:] for row in group if kr or row[3]]


def read(country: str, symbol: str, issuer_id: str, panel: Path,
         accessions: set[str]) -> dict[str, list[dict]]:
    """Use only explicitly requested, identity-checked filing accessions."""
    import duckdb

    kr = country.lower() in ("kr", "dart")
    if not kr and country.lower() not in ("us", "sec"):
        raise ValueError("unsupported_country")
    if not (re.fullmatch(r"[0-9]{8}" if kr else r"[0-9]{10}", issuer_id) and int(issuer_id)):
        raise ValueError("invalid_issuer")
    requested = sorted(acc for acc in accessions if re.fullmatch(
        r"[0-9]{14}" if kr else r"[0-9]{10}-[0-9]{2}-[0-9]{6}", acc))
    if not panel or not requested:
        return {}
    if panel.is_symlink() or not panel.is_file() or any(c in str(panel.resolve()) for c in "*?[]"):
        raise ValueError("invalid_panel_path")
    config = {"threads": 1, "memory_limit": "768MB", "autoinstall_known_extensions": False,
              "autoload_known_extensions": False}
    result = {}
    with duckdb.connect(":memory:", config=config) as db:
        source = db.read_parquet(str(panel.resolve()))
        source.create_view("panel")
        if not kr and "accession_no" in source.columns:
            rows = _docs(db, requested, symbol, issuer_id)
        else:
            rows = _blocks(db, requested, symbol, kr)
        for acc, group in rows:
            sections = _kr(group, issuer_id) if kr else _us(group)
            if sections:
                result[acc] = sections
    return result
