"""Private FINOS projection of the public evidence. Never starts a search on a page request."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from .history_render import _details, _e, _section, _table
from .issuer_metrics import ISSUERS, LABELS
from .issuer_search import secure_link
from .issuer_watch import _GROUP, CUTOFF, picked, published

_KST = timezone(timedelta(hours=9))
_STYLE = """<style>
.tf .signals{margin:16px 0 20px}
.tf .snapshots{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.tf .snapshots.all{grid-template-columns:repeat(4,minmax(0,1fr))}
.tf .reading{background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:12px 14px}
.tf .reading strong{font-size:clamp(20px,2vw,25px);letter-spacing:-.5px;line-height:1.5;display:block}
.tf .reading small{display:block}.tf .reading .kicker{margin-bottom:5px}
.tf .signals .scope{font-size:12px;text-align:left;color:var(--quiet)}
.tf .signals .scroll td{text-align:left;max-width:365px}
.tf .signals .scroll th{text-align:left}.tf .signals .num{white-space:nowrap}
.tf .signals td a{display:inline-block}.tf .signals .snapshots strong span{font-size:13px;color:var(--quiet);font-weight:500;letter-spacing:0}
.tf .signals .trail{font-size:12.5px;color:var(--quiet);margin:8px 0}.tf .signals small{line-height:1.55}
@media(max-width:1050px){.tf .snapshots.all{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:550px){.tf .snapshots.all,.tf .snapshots{grid-template-columns:1fr}}
</style>"""
_SCOPE = {
    "MOD": "외부 고객 매출 기준. AI 전용 매출은 확인되지 않았습니다.",
    "AAON": "AAON과 BASX 브랜드 합계. 데이터센터 전용 잔고는 미확인입니다.",
    "VRT": "수주 증가율로 잔고 금액을 추산하지 않습니다.",
    "NICE": "고객경험 AI와 셀프서비스를 합친 연간 반복매출입니다.",
    "PATH": "12개월 전 고객 집단의 ARR 기준입니다. AI 고객만 따로 집계하지 않았습니다.",
    "SNOW": "같은 고객의 최근 12개월 제품 매출을 앞선 12개월과 비교합니다.",
    "CRM": "2026년 7월 말부터 슬랙봇과 헤드리스 360을 포함합니다. 데이터 360 합산액과 구분합니다.",
    "NOW": "계약 갱신율과 연간 계약액으로 순매출유지율을 대신하지 않습니다.",
}
_STATUS = {
    "missing": "수치 미확인",
    "conflict": "수치 대조 필요",
    "search_error": "공시 검색 실패",
    "unconfirmed": "공시 일치 보류",
}


def _link(s, url, caption, page=None):
    if not secure_link(s, url):
        raise ValueError("원문 주소 확인")
    target = url + ("#page=" + str(int(page)) if page else "")
    return (
        f'<a href="{_e(target)}" target="_blank" rel="noopener noreferrer" '
        f'referrerpolicy="no-referrer">{_e(caption)}</a>'
    )


def _val(m, *, brief=False):
    v = Decimal(m["value"])
    unit = m["unit"]
    if unit == "%":
        return f"{v}%"
    if unit == "k" and not brief:
        return f"{v:,}천 달러"
    amount = v * {"k": Decimal(".00001"), "m": Decimal(".01"), "bn": 10}[unit]
    return (
        f"{amount:,.2f}".rstrip("0").rstrip(".")
        + "억 달러"
        + (" 초과" if m["op"] == ">" else "")
    )


def _ok(row):
    return row and row["status"] == "ok"


def _card(items, symbol, code=None):
    item = items[symbol]
    cur = picked(item)
    old = picked(item, before=True)
    name = ISSUERS[symbol][3]
    label = LABELS[ISSUERS[symbol][4]]
    title = (code + "　" if code else "") + label
    value = (
        _val(cur.get("precise", cur)["measure"], brief=True)
        if _ok(cur)
        else "확인 보류"
    )
    note = _e(cur["end"]) if cur else "기준일 미확인"
    previous = ""
    if _ok(old) and cur and old["end"] < cur["end"]:
        initial = old.get("precise", old)
        previous = f"<small>{_e(old['end'])}　{_val(initial['measure'], brief=True)}"
        if old.get("amendment"):
            previous += " · 정정 전"
        elif (
            _ok(cur)
            and old["measure"]["unit"] == cur["measure"]["unit"]
            and symbol in ("MOD", "NICE", "PATH")
        ):
            change = Decimal(cur["measure"]["value"]) - Decimal(old["measure"]["value"])
            delta = f"{change * 100:+,}만 달러" if symbol == "NICE" else f"{change:+}%p"
            value += f" <span>　{delta}</span>"
        previous += "</small>"
    basis = " · 외부 매출" if symbol == "MOD" else ""
    ticker = "" if name == symbol else symbol
    return (
        f'<div class="reading"><div class="kicker">{title}</div>'
        f'<b>{name}</b>　<small style="display:inline">{ticker}{basis}</small>'
        f"<strong>{value}</strong><small>{note} · 최근 발표 기준</small>{previous}</div>"
    )


def _cell(s, row):
    if not row:
        return '<span class="warn">발표 확인 필요</span>'
    source = row.get("precise", row)
    value = (
        '<b class="num">' + _val(source["measure"], brief=True) + "</b>"
        if _ok(row)
        else '<span class="warn">' + _STATUS.get(row["status"], "검증 대기") + "</span>"
    )
    return (
        value
        + "<small>"
        + _e(row["end"])
        + " 기준</small>"
        + _link(s, source["source"]["url"], row["filed"], source.get("page"))
    )


def _proof(s, r):
    title = _link(s, r["source"]["url"], r["filed"] + " 원문", r.get("page"))
    if not _ok(r):
        note = _STATUS.get(r["status"], "대조 보류")
        if r.get("matches") and r["status"] == "missing":
            note += " · 검색어가 있어도 해당 금액은 확인되지 않음"
        followup = r.get("followup")
        if followup:
            when = datetime.fromisoformat(followup["checked"]).astimezone(_KST).date()
            note += "<br>" + _link(
                s, followup["url"], followup["filed"] + " 분기보고서"
            )
            note += f" · {when} 웹 재조사 · “{_e(followup['term'])}” "
            note += "언급만 확인" if followup["found"] else "문구 미확인"
        return title + " · " + note
    m = r["measure"]
    f = r["filing"]
    doc = _link(s, f["url"], f["form"] + " " + f["accession"])
    explanation = _e(m["section"])
    if s == "MOD":
        a, b, c, total = m["inputs"]
        explanation += (
            f" · 외부 매출 {_e(a)} + {_e(b)} + {_e(c)} = {_e(total)}백만 달러"
            f" · {_e(a)} ÷ {_e(total)} × 100"
        )
        if r.get("checked_total"):
            explanation += " · 연결 매출 대조 완료"
    elif s == "AAON" and m["inputs"]:
        a, b = m["inputs"]
        explanation += f" · ({a:,} + {b:,})천 달러"
    result = f"{title}　{doc}<br>{explanation}　<b>{_val(m)}</b>"
    if r.get("cloud"):
        pdf = r["slides"]
        result += "<br>" + _link(s, pdf["source"]["url"], "발표자료 7쪽", 7)
        result += f" · AI ARR 일치 · 최근 12개월 클라우드 NRR <b>{_val(r['cloud'])}</b> · 자료 최초 게시일 미확인"
    if r.get("slide_error") or r.get("precision_error") or r.get("revision_check"):
        result += '<br><span class="warn">추가 원문 확인 필요</span>'
    return result


def _evidence(items, codes):
    lines = []
    for code in codes:
        for s in _GROUP[code]:
            item = items[s]
            for r in item["rows"]:
                refs = [_proof(s, r)]
                if _ok(r) and "precise" in r:
                    refs.append("웹에서 찾은 최초 보고서　" + _proof(s, r["precise"]))
                if r.get("amendment"):
                    refs.append("사후 정정　" + _proof(s, r["amendment"]))
                lines.append(
                    (
                        ISSUERS[s][3] + "<small>" + _e(r["end"]) + "</small>",
                        "<br>".join(refs),
                        "<small>" + _e(r["source"]["sha256"][:12]) + "</small>",
                    )
                )
    note = (
        "<p>분기 실적에 없는 지표를 기업 웹사이트에서 찾습니다. 발표 기업과 분기, 단위, 정의를 확인하고 "
        "미국 증권거래위원회(SEC) 전문검색에서 같은 발행사·발표일·서식의 수치 또는 문구를 대조합니다.</p>"
        "<p>실적 발표와 제출 첨부는 같은 회사의 자료입니다. 두 경로의 일치 여부를 확인했습니다. "
        "공개일은 현지 날짜 기준이며 장중 이용 가능 시각은 확인되지 않았습니다.</p>"
    )
    return _details(
        "기업 원문과 SEC 공시 대조　·　산식과 정정 이력",
        note
        + _table(["기업 · 기준일", "발표일 · 원문 · 확인 근거", "원문 버전"], lines),
    )


def _view(doc, code):
    items = doc["items"]
    codes = [code] if code else list(_GROUP)
    syms = [s for c in codes for s in _GROUP[c]]
    stamp = (
        datetime.fromisoformat(doc["updated"])
        .astimezone(_KST)
        .strftime("%Y-%m-%d %H:%M KST")
    )
    out = (
        _STYLE
        + '<section class="signals">'
        + _section("웹에서 확인한 사업 지표", _e(stamp) + " 조사")
    )
    if doc["stale"]:
        out += '<p class="notice alert">갱신이 지연됐습니다. 아래는 이전 조사 기록입니다.</p>'
    out += '<div class="snapshots' + ("" if code else " all") + '">'
    for c in codes:
        for s in ("MOD", "AAON") if c == "T01" else ("NICE", "PATH"):
            out += _card(items, s, None if code else c)
    out += "</div>"
    if not code:
        out += (
            '<p class="caption">T01은 데이터센터 전체 매출과 전사 수주잔고를 구분합니다. '
            "T02는 회사마다 다른 AI 매출과 기존 고객 유지율의 범위를 확인합니다. 테마 번호를 입력하면 산식과 원문이 열립니다.</p>"
        )
    else:
        if code == "T01":
            note = "모딘의 데이터센터 사업에는 AI 이외 용도도 포함될 수 있습니다. AAON의 수주잔고는 전사 기준입니다."
            old = picked(items["AAON"], before=True)
            if _ok(old) and old.get("amendment") and old.get("precise"):
                amendment = old["amendment"]
                note += (
                    " AAON은 "
                    + _e(old["end"])
                    + " 잔고를 "
                    + _val(old["precise"]["measure"], brief=True)
                    + "에서 "
                    + _val(amendment["measure"], brief=True)
                    + "로 정정했습니다. ("
                    + _e(amendment["filed"])
                    + ")"
                )
        else:
            note = "AI ARR은 AI 관련 연간 반복매출입니다. NRR은 기존 고객의 지출 변화를 보여줍니다. 회사별 집계 범위가 다릅니다."
            path = picked(items["PATH"])
            if (
                _ok(path)
                and int(path["measure"]["value"]) >= 105
                and not _ok(picked(items["NOW"]))
            ):
                note += " 유아이패스는 원안의 105% 조건을 충족했습니다. 대형 2사의 좌석 수·유지율 근거는 더 필요합니다."
        out += '<p class="notice">' + note + "</p>"
        matrix = []
        for s in syms:
            row = picked(items[s])
            scope = _SCOPE[s]
            if s == "NICE" and _ok(row) and row.get("cloud"):
                scope += " 최근 12개월 클라우드 NRR은 " + _val(row["cloud"]) + "입니다."
            if row and row.get("followup"):
                scope += " " + _link(s, row["followup"]["url"], "분기보고서 확인")
            matrix.append(
                (
                    f"<b>{ISSUERS[s][3]}</b> <small>{s} · {LABELS[ISSUERS[s][4]]}</small>",
                    _cell(s, picked(items[s], before=True)),
                    _cell(s, row),
                    '<div class="scope">' + scope + "</div>",
                )
            )
        out += _table(
            ["기업 · 지표", "발굴 전 발표", "최근 조사 분기", "해석 범위"],
            matrix,
        )
        out += '<p class="caption">2026-10-13 전까지의 발표와 최근 조사 분기를 비교했습니다. 밑줄 친 날짜를 누르면 발표 원문이 열립니다.</p>'
    gaps = [ISSUERS[s][3] for s in syms if not _ok(picked(items[s]))]
    out += '<p class="caption">조사 예시 ' + str(len(syms)) + "개사"
    if gaps:
        out += (
            "　·　최근 수치 미확인　"
            + " · ".join(gaps)
            + "　·　직전 값은 이월하지 않습니다."
        )
    out += "</p>"
    followup_count = sum(
        bool(r.get("followup") or r.get("precise") or r.get("discovered"))
        for s in syms
        for r in items[s]["rows"]
    )
    out += (
        '<div class="trail">기업 실적 발표 '
        + str(sum(len(items[s]["rows"]) for s in syms))
        + "건 검색　→　SEC 공시 대조　→　웹 추가 조사 "
        + str(followup_count)
        + "건</div>"
    )
    for s in syms:
        if items[s]["issues"]:
            out += (
                '<p class="warn">'
                + ISSUERS[s][3]
                + "　"
                + _e(" · ".join(items[s]["issues"]))
                + "</p>"
            )
    return out + _evidence(items, codes) + "</section>"


def render(desk, batch, case=None):
    code = case["code"] if case else None
    if (
        getattr(desk, "personal", True)
        or not getattr(desk, "team_home", None)
        or (code and code not in _GROUP)
    ):
        return ""
    try:
        root = Path(desk.team_home).resolve() / "feeds" / "web-evidence"
        doc = published(root)
        if not doc:
            return ""
        for key in [code] if code else _GROUP:
            theme = next(c for c in batch["cases"] if c["code"] == key)
            members = {
                row["symbol"] for row in theme["observations"]["owns"]["members"]
            }
            if not set(_GROUP[key]).issubset(members) or doc["cutoff"] != CUTOFF:
                raise ValueError("연구 대상 대조 필요")
        return _view(doc, code)
    except (
        ValueError,
        KeyError,
        OSError,
        TypeError,
        IndexError,
        StopIteration,
        ArithmeticError,
    ):
        return '<p class="notice alert">사업 지표의 대상 기업이나 원문 버전을 대조할 수 없어 표시를 보류합니다.</p>'
