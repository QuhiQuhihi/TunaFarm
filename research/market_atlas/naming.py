"""Offline provisional names for US market maps.

Use only the current group's tickers, strongest average correlation first.
The static dictionary is hand-curated by business. It does not load old map
memberships, prices, named events, dates, model outputs or eventual survivors.
Labels are descriptive hypotheses, not dated sector or revenue evidence.
Korean display names are common public names, not historical issuer records.
"""

import json
from collections import Counter
from pathlib import Path

names = json.loads(Path(__file__).with_name("korean_names.json").read_text(encoding="utf-8"))

# Give one vote per issuer for the known share classes below.
_ALIASES = {
    "GOOG": "GOOGL", "BRK/A": "BRK/B", "RUSHB": "RUSHA", "UA": "UAA",
    "LBTYK": "LBTYA", "LILA": "LILAK", "NWS": "NWSA",
    "FOX": "FOXA", "Z": "ZG", "BATRA": "BATRK", "FWONK": "FWONA",
    "GEF/B": "GEF", "BH/A": "BH", "CENTA": "CENT", "LLYVK": "LLYVA",
}


def _lookup():
    result = {}
    source = Path(__file__).with_name("industries.txt")
    for line in source.read_text(encoding="utf-8").splitlines():
        broad, narrow, members = line.split("|")
        for ticker in members.split():
            if ticker in result:
                raise ValueError(f"Duplicate ticker {ticker}")
            result[ticker] = (broad, narrow)
    return result


_LOOKUP = _lookup()

# Related lines of business can span categories. Only use a joint label
# when both lines contribute and their union explains most of the group.
_JOINT = (
    ("전기·전자부품", {"전력설비·전기부품", "반도체·전자부품"}),
    ("반도체·통신장비", {"반도체·전자부품", "IT 장비·네트워크"}),
    ("클라우드·네트워크", {"클라우드·소프트웨어", "IT 장비·네트워크"}),
    ("원자력·에너지 기술", {"원자력·핵연료", "재생에너지·저장장치"}),
    ("진단·의료기기", {"의료기기", "생명과학·진단"}),
    ("자산운용·증권", {"자산운용", "은행·증권"}),
    ("식품·외식", {"외식·식품 유통", "식품·음료"}),
    ("산업설비·인프라", {"산업기계·부품", "건설·인프라"}),
    ("온라인 플랫폼·미디어", {"온라인 플랫폼·광고", "방송·미디어"}),
    ("기업 서비스·금융정보", {"기업 지원 서비스", "금융시장 인프라"}),
)


def label(symbols):
    """Return a provisional label or '' if the whole group/core lack support.

    Require a majority of all issuers and at least half of the central
    eight, including unknowns in both denominators. Try narrow before broad.
    A joint label requires at least two votes from each business, 65%
    combined support and at least five of the central eight when available.
    """
    ordered = (str(s).strip().upper() for s in symbols)
    distinct = list(dict.fromkeys(_ALIASES.get(s, s) for s in ordered if s))
    if len(distinct) < 3:
        return ""
    rows = [_LOOKUP.get(symbol, ("", "")) for symbol in distinct]
    for idx in (1, 0):
        votes = [r[idx] for r in rows]
        title, count = Counter(votes).most_common(1)[0]
        head = votes[:8]
        if (title and count >= 3 and count * 2 > len(votes)
                and head.count(title) * 2 >= len(head)):
            return title
    # The final pass above counted broad categories.
    for title, categories in _JOINT:
        if (all(votes.count(category) >= 2 for category in categories)
                and sum(v in categories for v in votes) >= 0.65 * len(votes)
                and sum(v in categories for v in head) >= 0.625 * len(head)):
            return title
    return ""
