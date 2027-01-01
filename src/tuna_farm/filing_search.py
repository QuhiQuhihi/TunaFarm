"""Private FINOS view of the local, read-only filing search."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import BoundedSemaphore
from urllib.parse import parse_qs, urlsplit

from .history_finos import _field
from .history_render import _e, _page, _section, _table
from .issuer_metrics import ISSUERS

_RUN = Path(__file__).resolve().parents[2] / "integrations/filings/run.py"
_SLOTS = BoundedSemaphore(2)
_STATUS = {
    "loaded_with_gaps": "수집 종료 · 검증 보류 자료 있음",
    "loading": "수집 중", "loaded": "이번 수집 완료", "incomplete": "일부 자료 미수집",
    "sample": "표본 수집", "low_disk": "저장 공간 부족으로 중단", "db_error": "저장 오류로 중단",
}
_METRICS = {
    "any": "본문 우선 · 수치 없어도 검색", "operating_income": "영업이익", "revenue": "매출액",
    "net_income": "순이익", "gross_profit": "매출총이익", "assets": "자산총계",
    "operating_cash_flow": "영업활동현금흐름", "ppe_cash_paid": "유형자산 취득 지출",
    "eps_basic": "기본 주당이익", "eps_diluted": "희석 주당이익",
}
_PERIODS = {"all": "전체", "annual": "연간", "quarter": "단일 분기",
            "six_month": "6개월 누계", "nine_month": "9개월 누계", "instant": "기말"}
_MODES = {"retrospective": "제출일 기준 사후 조회", "point_in_time": "연구용 시점 조회"}
_SCOPES = {"body": "본문", "accounting": "감사·주석", "audit": "감사인 의견",
           "notes": "재무제표 주석", "boilerplate": "반복 법정 문구"}
_STATEMENTS = {"CFS": "연결", "OFS": "별도·개별", "unknown": "연결·별도 구분 미확인"}
_PIT_NOTICE = ("기준일 0시(KST) 전에 로컬 저장을 확인한 공시만 조회합니다. 당일 제출분과 사후 해설, "
               "이전 공시와의 비교는 제외합니다. 최초 공개 시각은 별도로 확인하세요.")
# Issuer names, not share-class or exchange labels. A symbol alone may be reused.
_NAMES = {
    "0000320193": "애플", "0000789019": "마이크로소프트", "0001045810": "엔비디아",
    "0001652044": "알파벳", "0001318605": "테슬라", "0001326801": "메타 플랫폼스",
    "0001018724": "아마존닷컴", "0000002488": "어드밴스드 마이크로 디바이시스",
    "0001321655": "팔란티어 테크놀로지스", "0001561550": "데이터독", "0000796343": "어도비",
    **{issuer[0]: issuer[3] for issuer in ISSUERS.values()},
}


def parameters():
    return [
        _field("filing_text", "공시 검색어", description="공개 공시에서 찾을 문구를 입력하세요. 종목 코드만 입력해도 됩니다."),
        _field("filing_symbol", "종목 코드", description="국내 종목 코드 또는 미국 티커를 입력하세요."),
        _field("filing_unit", "통화", "auto", [("auto", "자동"), ("KRW", "원 · KRW"), ("USD", "달러 · USD")]),
        _field("filing_metric", "재무 항목", "any", _METRICS.items()),
        _field("filing_period", "보고 기간", "all", _PERIODS.items()),
        _field("filing_minimum", "최소 금액 · 이상", description="환산하지 않은 원 단위 또는 달러 단위로 입력하세요."),
        _field("filing_through", "기준일", description="YYYY-MM-DD로 입력하세요. 사후 조회는 당일을 포함하며 연구용 시점 조회는 당일 0시(KST) 전까지입니다."),
        _field("filing_limit", "표시 건수", "5", [(str(n), f"{n}건") for n in (5, 10, 20, 50)]),
        _field("filing_mode", "조회 방식", "retrospective", _MODES.items(),
               description="사후 조회는 기준일 당일 제출분까지 포함합니다. 연구용 시점 조회는 " + _PIT_NOTICE),
        _field("filing_scope", "검색 범위", "body", _SCOPES.items(),
               description="감사인 의견과 재무제표 주석, 반복 법정 문구는 본문과 구분해 검색합니다."),
    ]


def _progress():
    """Read the current aggregate only. Do not render job errors, listings or paths."""
    unavailable = '<p class="notice">시장 확대분의 수집 현황을 확인할 수 없습니다. 기존 자료는 검색할 수 있습니다.</p>'
    try:
        root = Path(os.environ["LOCALAPPDATA"]) / "Tuna Farm" / "Filings" / "market"
        path = root / "progress.json"
        if path.is_symlink() or root.is_symlink() or root.is_junction() or not path.is_file():
            return unavailable
        with path.open("rb") as file:
            data = json.loads(file.read(8 * 1024**2))
        phase = _STATUS.get(data["phase"], "상태 미확인")
        stamp = datetime.fromisoformat(data["updated"])
        start, end = (date.fromisoformat(data[k]) for k in ("start", "end"))
        total = data["total"]
        if not stamp.tzinfo or start > end or type(total) is not int or not 0 < total < 10**9:
            return unavailable
        stamp = stamp.astimezone(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M:%S KST")
        rows, loaded = [], 0
        for key, label in (("kr", "국내 · DART"), ("us", "미국 · SEC")):
            m = data["counts"][key]
            values = [m[k] for k in ("issuers", "with_text", "with_joint", "filings", "text", "joint")]
            if any(type(v) is not int or not 0 <= v < 10**12 for v in values):
                return unavailable
            issuers, with_text, with_joint, filings, text, joint = values
            if not (with_joint <= with_text <= issuers and joint <= text <= filings
                    and with_joint <= joint and with_text <= text):
                return unavailable
            loaded += issuers
            rows.append([label, *(f"{v:,}" for v in values)])
        if loaded > total:
            return unavailable
    except (OSError, KeyError, ValueError, TypeError, OverflowError, RecursionError):
        return unavailable
    return (_section(f"시장 확대분 · {phase}", f"집계 {stamp}")
            + f'<p>수집 대상 {total:,}개사 중 <b class="accent">{loaded:,}개사</b>를 반영했습니다. '
              f'제출일 범위는 {start} ~ {end}입니다.</p>'
            + _table(["시장", "반영 기업", "본문 확보 기업", "본문·수치 확보 기업",
                      "반영 공시", "본문 확보 공시", "본문·수치 확보 공시"], rows)
            + '<p class="caption">시장 확대분만 집계하며 기존 표본은 별도로 더하지 않습니다. 전체 상장사가 모두 수록되지는 않았습니다. '
              '본문·수치 확보는 같은 공시에 본문과 당기 수치가 모두 있는 경우입니다. 새로고침하면 최신 집계가 표시됩니다.</p>')


def _options(params):
    fields = {f["paramName"]: f["value"] for f in parameters()}
    if params.keys() - fields.keys() - {"theme"}:
        raise ValueError
    o = {k.removeprefix("filing_"): params.get(k, value).strip() for k, value in fields.items()}
    symbol = o["symbol"].upper()
    if (symbol and not re.fullmatch(r"[0-9][A-Z0-9]{5}|[A-Z][A-Z0-9._$/-]{0,29}", symbol)
            or len(o["text"]) > 256 or not o["text"].isprintable()
            or o["metric"] not in _METRICS or o["period"] not in _PERIODS
            or o["mode"] not in _MODES or o["scope"] not in _SCOPES
            or o["unit"] not in ("KRW", "USD", "auto") or o["limit"] not in ("5", "10", "20", "50")):
        raise ValueError
    o["symbol"] = symbol
    if o["unit"] == "auto":
        kr = symbol[0].isdigit() if symbol else bool(re.search("[가-힣]", o["text"]))
        o["unit"] = "KRW" if kr else "USD"
    if o["metric"].startswith("eps_"):
        o["unit"] += "/shares"
    if o["through"] and date.fromisoformat(o["through"]).isoformat() != o["through"]:
        raise ValueError
    if o["minimum"]:
        if len(o["minimum"]) > 40 or not re.fullmatch(
                r"[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?", o["minimum"]):
            raise ValueError
        o["minimum"] = o["minimum"].replace(",", "")
    return o


def _search(opts):
    args = [sys.executable, "-I", "-B", "-X", "utf8", str(_RUN), "search"]
    for key, value in opts.items():
        if key == "mode":
            if value == "point_in_time":
                args.append("--point-in-time")
            continue
        if key == "period" and value == "all":
            continue
        if value or key == "text":
            args.append(f"--{key}={value}")
    # The local Docker tool needs neither the workspace key nor a model account.
    keep = {"SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "TEMP", "TMP", "LOCALAPPDATA", "APPDATA",
            "USERPROFILE", "HOME", "PROGRAMDATA", "PROGRAMFILES", "COMSPEC"}
    env = {key: value for key, value in os.environ.items() if key.upper() in keep}
    if not _SLOTS.acquire(timeout=3):
        raise TimeoutError
    try:
        result = subprocess.run(args, cwd=_RUN.parent, env=env, capture_output=True, timeout=45,
                                check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return json.loads(result.stdout, parse_float=Decimal)
    finally:
        _SLOTS.release()


def _valid_link(url, fact):
    """Only link to the same accession at the regulator."""
    if not url:
        return False
    parsed = urlsplit(url)
    acc = fact["accession"]
    valid = False
    if fact["regulator"] == "DART" and re.fullmatch("[0-9]{14}", acc):
        query = parse_qs(parsed.query, keep_blank_values=True)
        valid = (parsed.netloc == "dart.fss.or.kr" and parsed.path in ("/report/viewer.do", "/dsaf001/main.do")
                 and query.get("rcpNo") == [acc]
                 and query.keys() <= {"rcpNo", "dcmNo", "eleId", "offset", "length", "dtd", "displayImage"})
    elif fact["regulator"] == "SEC" and re.fullmatch("[0-9]{10}-[0-9]{2}-[0-9]{6}", acc):
        prefix = f"/Archives/edgar/data/{int(fact['issuer_id'])}/{acc.replace('-', '')}/"
        valid = (parsed.netloc == "www.sec.gov" and parsed.path.startswith(prefix) and not parsed.query
                 and re.fullmatch(r"[A-Za-z0-9_.-]+\.html?", parsed.path[len(prefix):]))
    return parsed.scheme == "https" and bool(valid) and not parsed.fragment and url.isprintable()


def _link(url, fact, label):
    if not url:
        return ""
    if not _valid_link(url, fact):
        return '<span class="warn">원문 주소 확인 필요</span>'
    return f'<a href="{_e(url)}" target="_blank" rel="noopener noreferrer">{label}</a>'


def _credit(fact):
    credit = _e(fact.get("attribution") or "")
    if fact.get("raw_kind") in ("dartlab_panel", "dartlab_docs"):
        url = (fact.get("mirror_url") or "").replace("/dartlab-data/resolve/", "/dartlab-data/blob/", 1)
        market = "dart" if fact["regulator"] == "DART" else "edgar"
        match = re.fullmatch(r"https://huggingface\.co/datasets/eddmpython/dartlab-data/blob/"
                             r"[0-9a-f]{40}/(dart|edgar)/(panel|docs)/([A-Za-z0-9_.-]+)\.parquet", url)
        kind = "docs" if fact["raw_kind"] == "dartlab_docs" else "panel"
        if match and match.groups() == (market, kind, fact["symbol"]):
            credit += f' · <a href="{_e(url)}" target="_blank" rel="noopener noreferrer">추출본 버전</a>'
    return f'<p class="caption">{credit}</p>' if credit else ""


def _earlier_submission(hit, fact, key):
    accession, filed = hit.get(key), hit.get(key + "_filed")
    if not accession or accession == fact["accession"] or not filed:
        return None
    try:
        earlier = date.fromisoformat(filed)
    except (ValueError, TypeError):
        return None
    if earlier.isoformat() == filed and filed < fact["filed"]:
        return filed, accession
    return None


def _observed_at(value):
    try:
        observed = datetime.fromisoformat(value)
        if observed.utcoffset() is not None:
            return observed.astimezone(timezone(timedelta(hours=9)))
    except (TypeError, ValueError, OverflowError):
        return None
    return None


def _version(hit, fact, historical):
    amended = hit.get("amendment")
    if amended is None and fact["form"].endswith("/A"):
        amended = True
    label = "정정 공시" if amended is True else "정정 표시 없음" if amended is False else "정정 여부 미확인"
    parts = [f"<b>{label}</b>"]
    if not historical:
        original = _earlier_submission(hit, fact, "original")
        previous = _earlier_submission(hit, fact, "previous")
        if original:
            parts.append(f'최초 제출본 대조 {_e(original[0])} · 접수번호 {_e(original[1])}')
        if previous and (not original or previous[0] > original[0] and previous[1] != original[1]):
            title = "직전 제출본" if original else "직전 후보"
            parts.append(f'{title} {_e(previous[0])} · 접수번호 {_e(previous[1])}')
        elif hit.get("previous") and (not previous or previous != original):
            parts.append("직전 제출일 확인 필요")
        if hit.get("version_note") and (original or not (hit.get("original") or hit.get("original_filed"))):
            parts.append(_e(hit["version_note"]))
    return '<p class="caption">' + " · ".join(parts) + "</p>"


def _accounting(info, fact, historical, scope):
    """Keep the previous filing and its source separate from this filing's excerpt."""
    allowed = ("audit", "notes") if scope == "accounting" else (scope,)
    if not isinstance(info, dict) or info.get("kind") not in allowed:
        raise ValueError
    fields = [_SCOPES[info["kind"]], _e(_STATEMENTS.get(info.get("scope"), info.get("scope")))]
    if info.get("topic"):
        fields.append(_e(info["topic"]))
    out = '<p><b>' + " · ".join(fields) + "</b></p>"
    if historical:
        return out
    previous, filed = info.get("previous"), info.get("previous_filed")
    if not (previous and filed and previous != fact["accession"]
            and date.fromisoformat(filed) < date.fromisoformat(fact["filed"])):
        return out + '<p class="caption">비교 보류 · 앞선 공시의 같은 항목을 확인하지 못했습니다.</p>'
    prior = dict(fact, accession=previous)
    if not _valid_link(info.get("previous_url"), prior):
        return out + '<p class="caption">비교 보류 · 이전 접수번호와 원문 링크를 확인하세요.</p>'
    link = _link(info["previous_url"], prior, "이전 공시 원문")
    out += (f'<p class="caption">문구 비교 · <b>{_e(info.get("change") or "비교 보류")}</b> · '
            f'이전 제출 {_e(filed)} · 접수번호 {_e(previous)} · {link}</p>')
    if info.get("previous_excerpt"):
        out += f'<details><summary>이전 문구</summary><p>{_e(info["previous_excerpt"])}</p></details>'
    return out


def _result(hit, opts):
    facts = hit["facts"]
    f = facts[0]
    symbol, name = f["symbol"], f["issuer_name"]
    alias = bool(opts["symbol"] and opts["symbol"] != symbol)
    issuer_key = {"SEC": ("CIK", r"[0-9]{10}"), "DART": ("고유번호", r"[0-9]{8}")}[f["regulator"]]
    if alias and (opts["symbol"] != f.get("matched_symbol") or opts["metric"].startswith("eps_")
                  or not re.fullmatch(issuer_key[1], f["issuer_id"])):
        raise ValueError
    historical = opts["mode"] == "point_in_time"
    if (date.fromisoformat(f["filed"]).isoformat() != f["filed"]
            or opts["through"] and f["filed"] > opts["through"]
            or historical and f["filed"] >= opts["through"]):
        raise ValueError
    if f["regulator"] == "SEC":
        name = _NAMES.get(f["issuer_id"], name)
    heading = _e(name) + (f' <small>({_e(symbol)})</small>' if name != symbol else "")
    out = _section(heading, f'{_e(f["regulator"])} · {_e(f["form"])} · 제출 {_e(f["filed"])}')
    out += '<article class="panel">'
    out += _version(hit, f, historical)
    if historical and (observed := _observed_at(f.get("observed_at"))):
        if observed.date().isoformat() >= opts["through"]:
            raise ValueError("기준 시각 이후 보관된 자료입니다.")
        out += f'<p class="caption">자료판 보관 확인 {observed:%Y-%m-%d %H:%M:%S} KST</p>'
    if alias:
        out += (f'<p class="caption">조회 코드 {_e(opts["symbol"])} · 대표 코드 {_e(symbol)} · '
                f'공시 제출인 {issuer_key[0]} {_e(f["issuer_id"])} · 종류주별 주당이익은 원문에서 확인하세요.</p>')
    rows = []
    for v in facts:
        if (any(v[k] != f[k] for k in ("accession", "issuer_id", "symbol", "filed"))
                or v.get("release_id") != f.get("release_id")):
            raise ValueError
        if v.get("amount") is None and opts["metric"] == "any":
            continue
        value = Decimal(str(v["amount"]))
        kind = v["period_kind"]
        if (not value.is_finite() or v.get("current_period") is False
                or not (date.fromisoformat(v["period_start"]) <= date.fromisoformat(v["period_end"])
                        <= date.fromisoformat(v["filed"]))
                or opts["metric"] not in ("any", v["metric"])
                or opts["period"] not in ("all", kind) or opts["unit"] != v["unit"]
                or opts["minimum"] and value < Decimal(opts["minimum"])):
            raise ValueError
        period = _e(v["period_end"]) if kind == "instant" else f'{_e(v["period_start"])} ~ {_e(v["period_end"])}'
        rows.append([_e(_METRICS.get(v["metric"], v["metric"])), _e(_PERIODS.get(kind, kind)),
                     period, f'<b>{value:,f}</b> {_e(v["unit"])}', _link(v.get("fact_url"), f, "수치 근거")])
    if rows:
        out += _table(["공시 항목", "구분", "보고 기간", "공시 수치", "출처"], rows)
    if opts["scope"] != "body":
        out += _accounting(hit["accounting"], f, historical, opts["scope"])
    brief = {} if historical or opts["scope"] != "body" else hit.get("insight") or {}
    if brief.get("summary"):
        method = brief.get("method") or ""
        label = ("Codex 개별 해설" if method.startswith("Codex") else
                 "자동 발췌" if "TF-IDF" in method else "요약 초안")
        out += f'<div class="notice"><b>{label} · 검토 대기</b><p>{_e(brief["summary"])}</p>'
        for key, label in (("anomaly", "특이사항"), ("review", "확인할 점")):
            if brief.get(key):
                out += f'<p><b>{label}</b> {_e(brief[key])}</p>'
        info = " · ".join(_e(brief[k]) for k in ("method", "source") if brief.get(k))
        out += f'<small>{info}</small></div>'
    if hit.get("section") is not None or hit.get("excerpt"):
        out += f'<p class="caption">{_e(hit.get("title") or "공시 본문")}</p>'
    if hit.get("excerpt"):
        excerpt = re.sub(r"〖([^〗]+)〗", r'<b class="accent">\1</b>', _e(hit["excerpt"]))
        out += f'<p>{excerpt}</p>'
    link = _link(hit.get("url") or f.get("original_url") or f.get("fact_url"), f, "공시 원문")
    out += f'<div class="foot"><span>접수번호 {_e(f["accession"])}</span>{link}</div>'
    out += _credit(f)
    if f.get("release_id"):
        out += f'<details><summary>자료 버전</summary><code>{_e(f["release_id"])}</code>'
        if hit.get("raw_sha256"):
            out += f'<p>원본 SHA-256 <code>{_e(hit["raw_sha256"])}</code></p>'
        out += "</details>"
    return out + "</article>"


def render(desk, params):
    if getattr(desk, "personal", True) or not getattr(desk, "team_home", None):
        raise ValueError
    theme = params.get("theme")

    def notice(message):
        return _page(f'<div class="notice alert" role="alert">조회 보류 · {message}</div>', theme)

    try:
        opts = _options(params)
    except ValueError:
        return notice("조회 방식과 검색 범위, 종목 코드, 통화, 금액, 기준일(YYYY-MM-DD)을 확인하세요. 검색 문구는 256자까지 입력할 수 있습니다.")
    if not (opts["text"] or opts["symbol"]):
        return _page(
            '<div class="kicker">DART · SEC</div><h1>공시 본문과 재무 수치를 함께 검색하세요</h1>'
            '<p class="caption">위쪽 검색어 또는 종목 코드에 공개 정보만 입력하세요. 통화는 종목 코드와 검색어에 따라 자동 선택됩니다.</p>'
            + _progress()
            + _section("검색 예시")
            + '<div class="duo"><section class="panel"><h2>국내 공시</h2>'
            '<p>본문에서 <b>클라우드</b>를 찾고 재무 항목을 <b>매출액</b>으로 선택하세요.</p></section>'
            '<section class="panel"><h2>미국 공시</h2><p><b>data center</b>를 검색하거나 미국 티커를 입력하세요.</p>'
            '</section></div><p class="notice"><b>자동 발췌</b>는 공시에서 고른 문장과 비교 가능한 재무 수치의 변동을 보여 줍니다. '
            '<b>Codex 개별 해설</b>은 일부 공시의 공개 문단을 해석한 초안입니다. 두 결과 모두 원문 대조와 검토가 필요합니다.</p>'
            + _section("조회 기준")
            + '<p><b>사후 조회</b>는 기준일 당일 제출분까지 포함합니다. 기준일을 비우면 수집된 모든 기간을 검색합니다. '
            '정정 공시는 접수번호별로 구분합니다.</p>'
            f'<p><b>연구용 시점 조회</b>는 {_PIT_NOTICE} 기준 시각이 지나지 않았거나 저장 기록이 없으면 조회를 보류합니다.</p>'
            '<p class="caption">단순 시장 공지는 제외합니다. 검색 범위를 바꾸면 감사인 의견과 재무제표 주석, '
            '반복 법정 문구를 본문과 구분해 볼 수 있습니다.</p>', theme)
    historical = opts["mode"] == "point_in_time"
    if historical and not opts["through"]:
        return notice("연구용 시점 조회에는 기준일(YYYY-MM-DD)이 필요합니다. " + _PIT_NOTICE)
    if opts["metric"] == "any" and (opts["period"] != "all" or opts["minimum"]):
        return notice("보고 기간이나 최소 금액을 적용하려면 재무 항목을 선택하세요.")
    if opts["period"] != "all" and (opts["metric"] == "assets") != (opts["period"] == "instant"):
        return notice("자산총계는 기말 수치입니다. 재무 항목에 맞는 보고 기간을 선택하세요.")
    try:
        data = _search(opts)
        if data.get("withheld"):
            cutoff = f'{opts["through"]} 0시(KST) 전 · ' if historical else ""
            reason = _e(data.get("basis") or "선택한 기준으로 이용 가능한 공시를 확인하지 못했습니다.")
            return notice(f'{_MODES[opts["mode"]]} · {cutoff}{reason}')
        results = data["matches"]
        market = (("DART" if opts["unit"] == "KRW" else "SEC") if opts["metric"] == "any"
                  else opts["unit"])
        metric = "재무 항목 제한 없음" if opts["metric"] == "any" else _METRICS[opts["metric"]]
        summary = " · ".join(_e(x) for x in (opts["symbol"], opts["text"], _SCOPES[opts["scope"]],
                                              metric, market, _PERIODS[opts["period"]],
                                              _MODES[opts["mode"]]) if x)
        if opts["minimum"]:
            summary += f' · {Decimal(opts["minimum"]):,f} 이상'
        if opts["through"]:
            summary += f' · {opts["through"]}' + (" 0시(KST) 전" if historical else " 제출분까지")
        out = _section(summary, f'{len(results)}건 표시 · 최대 {opts["limit"]}건')
        basis = data.get("basis") or "최초 공개 시각 미확인"
        if opts["metric"].startswith("eps_") and (
                not results and "주당이익" in basis and "보류" in basis
                or any(opts["symbol"] and hit["facts"][0]["symbol"] != opts["symbol"] for hit in results)):
            return notice(f"{_e(basis)} · 조회한 종류주의 주당이익을 구분할 수 없습니다. 원문에서 주식 종류를 확인하세요.")
        out += f'<p class="caption">{_e(basis)} · 수집된 자료만 검색합니다. 미수집 자료는 검색 결과에서 빠집니다.</p>'
        if historical:
            out += f'<p class="notice">{_PIT_NOTICE}</p>'
        elif opts["scope"] != "body":
            out += '<p class="notice">문구가 달라진 경우에는 두 원문에서 감사 의견이나 회계 처리도 바뀌었는지 확인하세요.</p>'
        if not results:
            out += '<div class="empty">조건을 모두 충족하는 공시를 찾지 못했습니다. 검색어와 통화, 보고 기간을 확인하세요.</div>'
        out += "".join(_result(hit, opts) for hit in results)
        if data.get("release") and not any(hit["facts"][0].get("release_id") for hit in results):
            out += f'<div class="foot">자료 버전 <code>{_e(data["release"])}</code></div>'
        return _page(out, theme)
    except (OSError, subprocess.SubprocessError, ValueError, InvalidOperation, KeyError, TypeError, IndexError):
        return notice("공시 DB 연결이나 검색 결과를 확인하지 못했습니다. Docker 공시 서비스와 자료 버전을 확인하세요.")
