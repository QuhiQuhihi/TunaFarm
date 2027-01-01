"""Private evidence for a named theme, separate from the historical proposal and rating."""

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .display_names import display_name
from .history_render import _details, _e, _section, _table
from .idea_inbox import _private_path
from .theme_universe import read

_NAMES = {
    "kr_financials": "DART",
    "us_financials": "SEC",
    "us_supplement": "6-K 첨부",
    "universe": "시장 지도·시세",
    "us_peers": "미국 ETF",
    "kr_peers": "국내 ETF",
}
_HOSTS = {
    "www.sec.gov",
    "dart.fss.or.kr",
    "www.samsungfund.com",
    "www.soletf.com",
    "www.funetf.co.kr",
    "investments.miraeasset.com",
    "app.notion.com",
    "www.eqs-news.com",
}
_KST = timezone(timedelta(hours=9))


def _link(url, text):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc not in _HOSTS:
        return _e(text)
    return f'<a href="{_e(url)}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">{_e(text)}</a>'


def _value(amount, unit=1, digits=2):
    return f"{amount / unit:,.{digits}f}" if amount is not None else "—"


def _summary(item):
    candidates = [x for x in item["roster"] if x["role"] == "candidate"]
    checks = sum(bool((x["statement"] or {}).get("q")) for x in candidates)
    return f"팀 후보 {len(candidates)}개 · 분기 실적 {checks}개 · 국내 ETF {len(item['kr'])}개 · 해외 보유 공시 {len(item['us_dates'])}건"


def _roster(item):
    source = _link(item["source_url"], item["source_date"] + " 시장 지도")
    note = {
        "local": "로컬 보관본 · 노션 변경 자동 조회 미연결",
        "unchanged": "노션 변경 없음",
        "pending": "노션 새 버전 보관 · 연구원 대조 필요",
        "unverified": "노션 변경 확인 실패",
    }[item["notion"]]
    rows = []
    for country, days in item["observations"].items():
        if not days:
            continue
        count = len(days[-1]["observed"]) + len(days[-1]["missing"])
        rows.append(
            (
                "한국" if country == "KR" else "미국",
                f"{count}개",
                _e(days[0]["date"]),
                _e(days[-1]["date"]),
                f"{sum(not d['missing'] for d in days)}/{len(days)}일",
            )
        )
    out = (
        f"<p>{source}　{note}</p>"
        + "<p>원안 다음 거래일부터 상장 ID별 시세를 대조했습니다. 원안 이전의 편입과 이후 교체는 확인되지 않았습니다.</p>"
        + "<p>시세는 새 시장 파일이 도착해 검증을 마치면 갱신됩니다. 아래 마지막 관측일을 확인하세요.</p>"
        + _table(
            ["상장 시장", "원안", "관측 시작", "최근 관측", "전 종목 시세 확인"], rows
        )
    )
    return _details("시점별 종목군 · 팀 원안 1회와 거래일별 확인 범위", out)


def _earnings(item, batch):
    out = (
        "<p>공시된 단일 분기 기준입니다. 같은 기업이라도 결산월과 공시일이 다릅니다. "
        "미확인 항목은 —로 표시하고 매출 정의에 따라 금액이 다르면 따로 표시합니다. 연결 실적으로 테마 매출을 추정하지 않습니다.</p>"
    )
    for role, group, currency, scale, label in (
        ("candidate", "미국", "USD", 1e6, "백만 달러"),
        ("candidate", "한국", "KRW", 1e8, "억 원"),
        ("comparison", "제외 비교군", "USD", 1e6, "백만 달러"),
    ):
        rows, earlier = [], []
        for r in item["roster"]:
            if r["role"] != role or r["country"] != (
                "KR" if currency == "KRW" else "US"
            ):
                continue
            sym = r["symbol"]
            meta = batch["instruments"][sym]
            report = r["statement"] or {}
            name = (
                report.get("name")
                if currency == "KRW"
                else display_name(meta["name"], r["identifier"])
            )
            security = f"{_e(name or meta['name'])} <small>{_e(sym)}</small><br><small>{_e(r['layer'])}</small>"
            prior = r.get("before")
            if (
                prior
                and prior["unit"] == currency
                and prior["filed"] < item["source_date"]
            ):
                earlier.append(
                    (
                        security,
                        _e(prior["end"]),
                        _value(prior["revenue"], scale),
                        _value(prior["operating_income"], scale),
                        _link(prior["source_url"], prior["filed"]),
                    )
                )
            else:
                earlier.append((security, "확인 보류", "—", "—", "—"))
            q = report.get("q")
            if not q or q["unit"] != currency:
                rows.append((security, "확인 보류", "—", "—", "—", "—"))
                continue
            flag = " · 재확인" if report["status"] != "ok" else ""
            rows.append(
                (
                    security,
                    _e(q["end"]),
                    _value(q["revenue"], scale)
                    if "revenue" not in q["conflicts"]
                    else "정의 상이",
                    _value(q["operating_income"], scale),
                    _link(q["source_url"], q["filed"])
                    + "<br><small>"
                    + _e(report["source"] + flag)
                    + "</small>",
                    report["periods"],
                )
            )
        if rows:
            out += f"<h3>{group} · {label}</h3>" + _table(
                [
                    "기업과 역할",
                    "분기 말",
                    "매출",
                    "영업이익",
                    "공시 원문",
                    "수집 분기 수",
                ],
                rows,
            )
            out += _details(
                _e(item["source_date"]) + " 시장 지도 작성 전 공시 · " + group,
                "<p>작성 당일과 이후 공시를 제외한 최근 단일 분기입니다. 금액 단위는 "
                + label
                + "입니다.</p>"
                + _table(
                    ["기업과 역할", "분기 말", "매출", "영업이익", "제출일과 원문"],
                    earlier,
                ),
            )
    out += (
        "<p>미국은 SEC 공시, 국내는 DART 연결 손익계산서입니다. 공개 시각이 확정되지 않아 당시 거래 가능 여부는 보류합니다. "
        "연간 실적에서 4분기를 역산하지 않습니다.</p>"
    )
    if any((r["statement"] or {}).get("source") == "SEC 6-K" for r in item["roster"]):
        out += "<p>나이스(NICE)는 6-K 첨부 표에서 확인했습니다. 새 첨부 표의 분기 수치는 별도 대조가 필요합니다.</p>"
    return _details("기업별 실적 · 최근 단일 분기와 공시 원문", out)


def _domestic(item):
    rows = []
    panels = ""
    for code, f in item["kr"].items():
        last = f["last"]
        if not last:
            rows.append((_e(f["name"]), "보류", "—", "—", "—", "—"))
            continue
        dates = f["dates"]
        counts = f["count"]
        rows.append(
            (
                _link(f["url"], f["name"]) + f" <small>{_e(code)}</small>",
                _e(last["date"]),
                _value(last["nav"]),
                _value(last["market_price"], digits=0),
                _value(last["aum_krw"], 1e8),
                f"{len(dates)}회",
            )
        )
        details = (
            f"<p>{_e(f['start'])}부터 기준가 {counts['nav']}건 · 종가 {counts['market_price']}건 · "
            f"순자산 {counts['aum_krw']}건 · 공시 좌수 {counts['units']}건</p>"
            + "".join("<p>" + _e(issue) + "</p>" for issue in f["issues"])
        )
        latest = f["latest"]
        if latest:
            basis = (
                "조회 요청일" if latest["date_basis"] == "requested" else "원문 기준일"
            )
            details += f"<p>{basis} {_e(latest['date'])} · 설정·환매 바스켓</p>"
            entries = [
                (
                    _e(
                        display_name(
                            r["name"], r["security_id"].removesuffix(" EQUITY")
                        )
                    ),
                    _e(r["security_id"]),
                    _value(r["quantity"], digits=4),
                    _value(r["weight_pct"]),
                )
                for r in latest["rows"]
            ]
            details += _table(["공시 항목", "원문 식별자", "수량", "비중(%)"], entries)
            details += _details(
                "수집한 날짜와 항목 수",
                _table(
                    ["날짜", "근거", "항목 수"],
                    [
                        (
                            _e(d["date"]),
                            "요청일" if d["basis"] == "requested" else "원문",
                            d["rows"],
                        )
                        for d in reversed(dates)
                    ],
                ),
            )
        panels += _details(_e(f["name"]) + " · 구성과 누락", details)
    return _details(
        "국내 경쟁 ETF · 기준가와 설정·환매 바스켓",
        "<p>설정·환매 바스켓과 펀드 보유 내역은 다릅니다. 비중 합계는 조정하지 않았습니다.</p>"
        + _table(
            ["타사 ETF", "관측일", "기준가(원)", "종가(원)", "순자산(억 원)", "바스켓"],
            rows,
        )
        + panels,
    )


def _overseas(item, case):
    price = item["us_last"]
    out = (
        f"<p>현지 종가 {_value(price['close'])}달러 · {_e(price['date'])} · 시세 {item['us_price_count']}건</p>"
        if price
        else "<p>시세 확인 보류</p>"
    )
    out += (
        "<p>SEC N-PORT 공개 자료를 제출 기록과 대조했습니다. 기준일과 제출일은 다릅니다. "
        "원본과 정정본을 각각 보존하고, 공시 이후의 구성은 추정하지 않습니다.</p>"
    )
    for m in item["missing"]:
        out += (
            '<p class="notice alert">'
            + _link(m["url"], m["as_of"] + " 공시 접수 확인")
            + " · 보유 내역 미수집</p>"
        )
    out += _table(
        ["보유 기준일", "제출일", "유형", "공시 항목", "원문"],
        [
            (
                _e(r["as_of"]),
                _e(r["filed_on"]),
                _e(r["form"]),
                r["count"],
                _link(r["url"], r["accession"]),
            )
            for r in reversed(item["us_dates"])
        ],
    )
    latest = item["us_latest"]
    if latest:
        rows = [
            (
                _e(r["name"]),
                _e(r["isin"]),
                _e(r["asset_class"]),
                _value(r["weight_pct"], digits=3),
            )
            for r in sorted(latest["rows"], key=lambda row: -row["weight_pct"])
        ]
        out += _details(
            _e(latest["as_of"]) + " · 최근 확보한 보유 내역",
            "<p>"
            + _e(latest["source"])
            + "</p>"
            + _table(["원문 이름", "ISIN", "구분", "공시 비중(%)"], rows),
        )
    return _details(
        "해외 레퍼런스 · " + _e(case["us_name"]) + " " + _e(item["us"]), out
    )


def render(desk, batch, case=None):
    if (
        getattr(desk, "personal", True)
        or not getattr(desk, "team_home", None)
        or (case and case["code"] not in ("T01", "T02"))
    ):
        return ""
    try:
        root = Path(desk.team_home).resolve() / "feeds"
        pointer = root / "published.json"
        if not pointer.exists():
            return ""
        version = read(pointer)["version"]
        if not re.fullmatch("[a-f0-9]{64}", version):
            raise ValueError
        file = _private_path(root / "views" / (version + ".json"))
        if not file.is_relative_to(root):
            raise ValueError
        payload = file.read_bytes()
        if hashlib.sha256(payload).hexdigest() != version:
            raise ValueError
        data = json.loads(payload)
        if data["batch"] != batch["id"]:
            raise ValueError
        stamp = datetime.fromisoformat(data["updated_at"]).astimezone(_KST)
        out = _section(
            "수집 현황", stamp.strftime("%Y-%m-%d %H:%M KST") + " · 마지막 반영"
        )
        status = read(root / "run.json") if (root / "run.json").exists() else {}
        bad = [
            _NAMES.get(k, "원본")
            for k, v in status.get("sources", {}).items()
            if v["status"] != "ok"
        ]
        if (
            bad
            or status.get("published") is False
            or datetime.now(_KST) - stamp > timedelta(hours=36)
        ):
            out += (
                '<p class="notice alert">갱신 확인 필요 · '
                + _e(", ".join(bad) or "시각 또는 검증 결과")
                + " · 이전 자료가 포함될 수 있습니다.</p>"
            )
        if case is None:
            return out + "".join(
                f"<p><b>{_e(c['code'])}　{_e(c['title'])}</b>　{_summary(data['cases'][c['code']])}</p>"
                for c in batch["cases"]
                if c["code"] in data["cases"]
            )
        item = data["cases"][case["code"]]
        out += f"<p>{_summary(item)}</p>"
        out += (
            _roster(item)
            + _earnings(item, batch)
            + _domestic(item)
            + _overseas(item, case)
        )
        return (
            out
            + '<p class="caption">아래는 저장된 검토본입니다. 새 자료로 원안이나 점수를 자동 수정하지 않습니다.</p>'
        )
    except (OSError, KeyError, TypeError, IndexError, ValueError):
        return '<p class="notice alert">수집본과 검토 버전을 대조할 수 없어 최신 자료 표시를 보류합니다.</p>'
