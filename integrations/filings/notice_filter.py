"""Identify narrowly defined KRX market operations by complete title or KIND form.

Pass only document titles and official form identifiers. Financial statement
notes, section headings and body text are not evidence for this classification.
"""
import re
from unicodedata import normalize


# Only individually verified KIND forms. Evidence is listed in notice_check.py.
FORMS = {
    "99313": "sidecar",
    "99404": "sidecar",
    "99405": "sidecar",
    "74025": "futures_price_limit",
    "74026": "futures_price_limit",
    "74027": "futures_price_limit",
    "74028": "futures_price_limit",
    "74029": "futures_price_limit",
    "74030": "futures_price_limit",
    "74031": "futures_price_limit",
    "74032": "futures_price_limit",
    "70873": "futures_contract_adjustment",
    "70874": "futures_contract_adjustment",
}

_MARKET = r"(?:유가증권시장|코스닥시장|코스피시장|코스닥|코스피|KRX)?"
_SIDE = r"사이드카(?:\(SIDECAR\))?"
_PROGRAM = r"프로그램(?:매매|매수|매도)호가(?:일시)?효력정지"
_FUTURE = (r"(?:파생상품시장)?(?:개별주식|주식|주가지수|지수|코스피200|코스닥150|KOSPI200|KOSDAQ150)?"
           r"선물(?:[·/](?:주식)?옵션)?(?:시장)?")
_CHANGE = r"(?:변경|조정|확대|축소|상향|하향|적용|제한|해제|도달)(?:안내|예고|공지)?|안내|공지"
_TITLES = (
    ("sidecar", re.compile(_MARKET + rf"(?:매수|매도)?{_SIDE}(?:발동|해제|발동해제)(?:안내|공지)?")),
    ("sidecar", re.compile(_MARKET + _PROGRAM + rf"(?:해제)?\({_SIDE}(?:발동|해제)?\)")),
    ("sidecar", re.compile(_MARKET + _PROGRAM + rf"\({_SIDE}\)(?:발동|해제)")),
    ("futures_price_limit", re.compile(
        _FUTURE + rf"(?:[23]단계)?가격제한폭(?:확대요건도달|{_CHANGE})(?:\((?:상승|하락)\))?")),
    ("futures_trading_limit", re.compile(
        _FUTURE + rf"(?:거래한도(?:수량)?|호가한도수량|거래수량한도)(?:{_CHANGE})")),
    ("futures_open_interest", re.compile(
        _FUTURE + rf"미결제약정(?:수량)?(?:보유)?(?:한도|제한)?(?:{_CHANGE})")),
)


def _clean(text):
    value = normalize("NFKC", text or "").upper()
    return re.sub(r"\s+", "", value).replace("ᆞ", "·").replace("・", "·")


def _title_reason(text):
    for reason, pattern in _TITLES:
        if pattern.fullmatch(text):
            return reason
    return None


def exclusion_reason(title: str, form: str = "") -> str | None:
    """Return a stable reason or preserve the filing on any contradictory evidence."""
    title, form = _clean(title), _clean(form)
    if "정정" in title or "정정" in form:
        return None
    # KIND displays some page titles as CODE_title. Match the code independently.
    match = re.fullmatch(r"([0-9]{5})_(.+)", title)
    if match:
        if form and form != match[1]:
            return None
        form, title = match.groups()
    code = FORMS.get(form)
    if not title:
        return code or _title_reason(form)
    if code == "futures_contract_adjustment":
        if (form == "70873" and title in ("주식선물·옵션투자유의안내", "주식선물·주식옵션투자유의안내")
                or form == "70874" and title == "주식선물투자유의안내"):
            return code
        return None
    reason = _title_reason(title)
    if not form or form == title:
        return reason
    # A corporate form takes precedence over a coincidentally similar title.
    return reason if reason and reason == (code or _title_reason(form)) else None
