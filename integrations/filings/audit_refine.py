"""Conservatively split mixed English audit passages, preserving every source character."""

import re


_HEADINGS = re.compile(
    r"(?P<modified>basis for (?:a |the )?(?:qualified|adverse|disclaimer of (?:an? )?)\s*opinions?)"
    r"|(?P<standard>basis for (?:our )?opinions?)"
    r"|(?P<concern>(?:material uncertainty related to |substantial doubt about (?:the )?"
    r"(?:company|group|entity)['’]s ability to continue as a )?going concern)"
    r"|(?P<cam>(?:critical|key) audit matters?)", re.I)
_AUDIT = re.compile(r"\b(?:we (?:have audited|were engaged to audit)|in our opinion|"
                    r"we do not express an opinion)\b", re.I)
_OPINION = re.compile(r"\b(?:in our opinion|we do not express an opinion|"
                      r"we (?:are|were) unable to express an opinion)\b", re.I)
_LAW_START = re.compile(
    r"(?:these|the)(?: accompanying)?(?: consolidated)? financial statements are the responsibility"
    r"|(?:the )?(?:company|group|entity)['’]s management is responsible"
    r"|our responsibility is to (?:express|conduct)"
    r"|we conducted our audits? in accordance with"
    r"|we are a public accounting firm registered", re.I)
_LAW_CUES = tuple(re.compile(phrase, re.I) for phrase in (
    "our responsibility is to", "we conducted our audits? in accordance with",
    "independent with respect to", "reasonable assurance", "reasonable basis for our opinions?",
    "public company accounting oversight board", "our audits? included performing procedures",
))
_SUBSTANTIVE = re.compile(
    r"\b(?:qualified opinion|adverse opinion|disclaimer of opinion|going concern|"
    r"substantial doubt|material uncertainty|except for|disagreement with|"
    r"material weaknesses?|restatement|emphasis of matter|as discussed in note)\b", re.I)
_CAM_START = re.compile(r"(?:the )?(?:critical|key) audit matters? (?:communicated|are|is|"
                        r"described|identified|relate|reported)\b", re.I)
_CAM_END = re.compile(r"\bto which (?:(?:it|they|the matters?) relate[s]?)\.", re.I)
_NO_CAM = re.compile(r"\bwe (?:have )?determined that there (?:are|were) no critical audit matters\b", re.I)
_CONCERN_START = re.compile(r"(?:the (?:accompanying )?(?:consolidated )?financial statements|"
                            r"as (?:discussed|described|disclosed) in note|we draw attention|"
                            r"the company|the group)\b", re.I)
_TOPICS = {"감사의견", "감사인 책임", "계속기업", "의견변형사유"}


def _boundary(text, match):
    start = match.start()
    prefix = text[:start].rstrip()
    return not prefix or prefix.endswith(".") or "\n" in text[len(prefix):start]


def _standard(text):
    return (_LAW_START.match(text) and not _SUBSTANTIVE.search(text)
            and sum(bool(cue.search(text)) for cue in _LAW_CUES) >= 2)


def _parse_block(text, heading, body):
    """Return source slices only when the heading and the following prose agree."""
    if heading == "standard":
        if _standard(body):
            return [("boilerplate", "감사인 책임", text)]
    elif heading == "concern":
        if _CONCERN_START.match(body) and re.search(r"going concern|substantial doubt|uncertainty", body, re.I):
            return [("audit", "계속기업", text)]
    elif heading == "modified":
        # A modification's basis is evidence, even though its heading resembles
        # the one used for the usual independence and responsibility clauses.
        for law in _LAW_START.finditer(text):
            if _boundary(text, law) and _standard(text[law.start():]):
                if text[:law.start()].rstrip().endswith("."):
                    return [("audit", "의견변형사유", text[:law.start()]),
                            ("boilerplate", "감사인 책임", text[law.start():])]
        if body and "." in body and not _LAW_START.search(body):
            return [("audit", "의견변형사유", text)]
    elif heading == "cam":
        if _NO_CAM.match(body):
            return [("audit", "핵심감사사항", text)]
        if not _CAM_START.match(body):
            return None
        end = _CAM_END.search(text, 0, 2000)
        none = _NO_CAM.search(text, 0, 2000)
        if end and "does not alter" in text[:end.end()].lower():
            position = end.end()
        elif none and _boundary(text, none):
            position = none.start()
        else:
            return None
        parts = [("boilerplate", "핵심감사사항 정의", text[:position])]
        if text[position:].strip():
            parts.append(("audit", "핵심감사사항", text[position:]))
        else:
            parts[0] = ("boilerplate", "핵심감사사항 정의", text)
        return parts
    return None


def refine(section: dict) -> list[dict]:
    """Refine an already extracted section. Ambiguity leaves the input untouched.

    Both the scope and the source block coordinates are inherited. Concatenating
    the resulting texts in order reproduces the original passage, including spaces.
    """
    if (section.get("kind") not in ("audit", "boilerplate")
            or section.get("topic") not in _TOPICS or not isinstance(section.get("text"), str)):
        return [section]
    text = section["text"]
    if not re.search(r"\bfinancial statements?\b", text, re.I):
        return [section]
    headings = [m for m in _HEADINGS.finditer(text)
                if _boundary(text, m) and (m.end() == len(text) or text[m.end()].isspace())]
    names = [m.lastgroup for m in headings]
    if not names or len(names) != len(set(names)):
        return [section]
    pieces = []
    prefix = text[:headings[0].start()]
    if prefix.strip():
        if not (_AUDIT.search(prefix) and _OPINION.search(prefix)):
            return [section]
        if re.search(r"\b(?:going concern|critical audit matter|key audit matter)\b", prefix, re.I):
            return [section]
        pieces.append(("audit", "감사의견", prefix))
    elif names[0] not in ("standard", "modified"):
        return [section]
    for i, marker in enumerate(headings):
        start = marker.start() if i or pieces else 0
        stop = headings[i+1].start() if i+1 < len(headings) else len(text)
        parsed = _parse_block(text[start:stop], marker.lastgroup, text[marker.end():stop].lstrip())
        if not parsed:
            return [section]
        pieces.extend(parsed)
    if len(pieces) < 2:
        return [section]
    return [dict(section, kind=kind, topic=topic, text=passage) for kind, topic, passage in pieces]
