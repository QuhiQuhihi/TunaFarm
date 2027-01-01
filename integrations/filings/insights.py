"""Local filing excerpts and year-over-year checks. No network or cross-filing NLP."""

from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext
from itertools import groupby
from math import log, sqrt
import re


_HEADINGS = tuple(map(re.compile, (
    r"management.{0,8}discussion|results of operations|operating and financial review|영업실적|경영성과",
    r"경영진단|매출 및 수주|유동성|liquidity|financial review",
    r"risk factors|market risk|위험관리|우발부채",
    r"사업의 개요|사업의 내용|business|overview",
)))
_SKIP = re.compile(
    r"해당사항|해당 사항|기재하지|생략|서식 작성|기재 예정|참조|예측정보|다음과 같|"
    r"forward.looking|undue reliance|incorporated by reference|refer to |see (?:note|item)|"
    r"table of contents|following table|read in conjunction|page \d|no material changes|https?://", re.I)
_CHANGE = re.compile(
    r"증가|감소|상승|하락|둔화|확대|축소|개선|악화|손실|감축|흑자|적자|"
    r"\b(?:increased|decreased|grew|declined|rose|fell|growth|impairment|disruption|reduction)\b", re.I)
_CAUSE = re.compile(r"영향으로|기인|힘입어|에 따라|driven by|due to|result(?:ed|ing) from|attributable to", re.I)
_BUSINESS = re.compile(
    r"매출|영업이익|영업손실|점유율|현금흐름|시장|생산|투자|원가|수요|공급|위험|"
    r"\b(?:revenue|sales|income|demand|risk|supply|costs?|cash flows?|margin|expenses?)\b", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])(?<!\b[A-Za-z]\.)\s+|(?<=다\.)(?=\S)|\n+|[•●▪]")
_REPEAT = re.compile(r"^([A-Z][A-Za-z]+(?: [A-Za-z]+){0,3})\s+(?=\1\b)", re.I)
_WORD = re.compile(r"[가-힣]{2,}|[a-z]{3,}")
_COMMON = frozenset(("the and was for that this with are from our these those has have were during "
                     "year years months ended company fiscal compared its which may will would could "
                     "당사는 당사의 회사는 있으며 있습니다 입니다 대한 통해 등을 위한 따라 관련").split())


def _priority(section):
    title = section.get("title", "").lower()
    return next((i for i, pattern in enumerate(_HEADINGS) if pattern.search(title)), len(_HEADINGS))


def _excerpt(sections):
    """Rank complete, contiguous sentences by topic, section and TF-IDF centroid similarity."""
    order = sorted((_priority(section), -len(section["text"]), index)
                   for index, section in enumerate(sections, 1))
    budget = 22_000
    candidates, counts = {}, Counter()
    for rank, _, index in order:
        if budget <= 0:
            break
        section = sections[index - 1]
        passage = section["text"][:min(9_000, budget)]
        budget -= len(passage)
        for line in _SENTENCE.split(passage):
            text = _REPEAT.sub("", line.strip())
            if (not 35 <= len(text) <= 310 or text[-1] not in ".!?" or text in candidates
                    or _SKIP.search(text) or "|" in text or "<" in text):
                continue
            terms = sorted(set(_WORD.findall(text.lower())) - _COMMON)
            if len(terms) < 4:
                continue
            relevance = (4 * bool(_CHANGE.search(text)) + 3 * bool(_BUSINESS.search(text))
                         + 2 * bool(_CAUSE.search(text)) + len(_HEADINGS) - rank)
            candidates[text] = (terms, relevance, index)
            counts.update(terms)
    if not candidates:
        return "발췌 보류 · 본문에서 온전한 설명 문장을 찾지 못했습니다.", ""
    # Binary term frequencies. The centroid's norm is constant for this filing.
    n = len(candidates)
    weights = {term: (1 + log((n + 1) / (freq + 1))) ** 2 for term, freq in counts.items()}

    def score(text):
        terms, relevance, _ = candidates[text]
        dot = sum(weights[t] * counts[t] for t in terms)
        norm = sqrt(sum(weights[t] for t in terms))
        return relevance + dot / (n * norm)

    quote = max(candidates, key=score)
    index = candidates[quote][2]
    section = sections[index - 1]
    heading = section.get("title", "")
    return quote, f"원문 {section.get('section_id') or index} · {heading}".rstrip(" ·")


_LABELS = {"operating_income": "영업이익", "net_income": "순이익", "revenue": "매출",
           "operating_cash_flow": "영업활동 현금흐름", "gross_profit": "매출총이익",
           "assets": "자산총계"}
_DURATIONS = {"quarter": (84, 98), "six_month": (175, 189), "nine_month": (266, 280),
              "annual": (357, 371), "instant": (1, 1)}


def _current(doc, filed):
    """A conflicting value or basis disqualifies the metric for that period."""
    values = {}
    if not (doc.get("issuer_id") and doc.get("accession") and doc.get("form") and filed):
        return values
    for fact in doc.get("facts", ()):
        metric, kind = fact.get("metric"), fact.get("period_kind")
        if fact.get("current_period") is not True or metric not in _LABELS or kind not in _DURATIONS:
            continue
        try:
            start, end = date.fromisoformat(fact["period_start"]), date.fromisoformat(fact["period_end"])
            value = Decimal(str(fact["value"]))
        except (KeyError, ValueError, TypeError, InvalidOperation):
            continue
        low, high = _DURATIONS[kind]
        if (end > filed or not low <= (end - start).days + 1 <= high
                or (kind == "instant") != (metric == "assets") or not value.is_finite()
                or not fact.get("concept") or not re.fullmatch("[A-Z]{3}", fact.get("unit") or "")):
            continue
        identity = (doc["issuer_id"], doc["form"].removesuffix("/A"), metric, kind)
        key = identity, start, end
        entry = (fact["concept"], fact["unit"], fact.get("taxonomy"), fact.get("fs_div"), value)
        if values.setdefault(key, entry) != entry:
            values[key] = None
    return values


def _year_apart(old, new):
    # Calendar dates (including leap February) or a 52-week fiscal calendar.
    return ((new - old).days == 364 or (new.year == old.year + 1 and new.month == old.month
            and (old.day == new.day or (old.month == 2 and {old.day, new.day} == {28, 29}))))


def _period(start, end):
    return str(end) if start == end else f"{start}~{end}"


def _change(current, history):
    choices = []
    for (identity, start, end), entry in current.items():
        if not entry:
            continue
        matches = [(a, b, prior) for (a, b), prior in history[identity].items()
                   if _year_apart(a, start) and _year_apart(b, end)
                   and abs(((end - start) - (b - a)).days) <= 1]
        if len(matches) != 1:
            continue
        a, b, prior = matches[0]
        if not prior:
            continue
        previous, accession, filed = prior
        if previous[:-1] != entry[:-1]:
            continue
        metric, old, new = identity[2], previous[-1], entry[-1]
        flipped = old * new < 0
        ratio = (new - old) / old * 100 if old > 0 and new >= 0 else None
        strength = abs(new - old) / max(abs(old), abs(new)) if new or old else Decimal(0)
        label = _LABELS[metric]
        if flipped:
            label += " 부호 전환"
        elif ratio and abs(ratio) >= Decimal("0.05"):
            label += f" {ratio:+,.1f}%"
        elif new == old:
            label += " 동일"
        elif ratio is None:
            label += " 증가" if new > old else " 감소"
        title = f"전년 동기 {label} · {_period(a, b)} {old:,} → {_period(start, end)} {new:,} {entry[1]}"
        source = f"비교 공시 {filed} {accession} · {entry[0]}"
        choices.append(((flipped, strength), title, source))
    if not choices:
        return "전년 동기 비교 보류 · 같은 계정·단위·기간의 선행 공시를 확인할 수 없습니다.", ""
    _, change, source = max(choices, key=lambda item: item[0])
    return change, source


def analyze(documents: list[dict]) -> None:
    """Add local review candidates. A filing date does not establish intraday order."""
    history = defaultdict(dict)
    def filing_date(doc):
        try:
            return date.fromisoformat(doc["filed"])
        except (ValueError, TypeError, KeyError):
            return date.min

    ordered = sorted(documents, key=filing_date)
    with localcontext() as context:
        context.prec = 50
        for filed, group in groupby(ordered, key=filing_date):
            day = filed.isoformat() if filed != date.min else ""
            pending = {}
            for doc in group:
                values = _current(doc, filed)
                if doc.get("sections"):
                    quote, location = _excerpt(doc["sections"])
                    change, reference = _change(values, history)
                    source = " · ".join(filter(None, [day, doc.get("accession"), location, reference]))
                    doc["insight"] = {
                        "summary": quote, "anomaly": change, "source": source or "공시 식별 정보 미확인",
                        "review": ("검토 대기 · 변동 원인과 회계정책 변경 여부를 원문에서 확인하세요."
                                   if reference else "검토 대기 · 전년 동기 공시와 회계 기준을 확인하세요."),
                        "method": "공시별 TF-IDF 문장 선별 · 전년 동기 부호 전환과 상대 변동 우선",
                    }
                for key, value in values.items():
                    pending[key] = ((value, doc["accession"], filed)
                                    if value and key not in pending else None)
            # Replace an earlier observation only once the later filing day has passed.
            for (identity, start, end), record in pending.items():
                history[identity][start, end] = record
