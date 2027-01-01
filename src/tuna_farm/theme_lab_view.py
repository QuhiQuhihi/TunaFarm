"""Read-only investigations in FINOS. Serve only in the local team workspace."""

from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from . import theme_evidence, theme_lab
from .history_render import _details, _e, _page, _section
from .idea_inbox import _private_path

_STYLE = """<style>
.tf .lab{margin:16px 0 20px;text-align:left}
.tf .lab .brief{display:block;color:var(--quiet);font-weight:400;font-size:13px;margin-top:4px}
.tf .lab .rowtitle{font-size:15px;line-height:1.55;display:block;flex:1}
.tf .lab .tag{margin-left:auto}.tf .lab .rowtitle code{color:var(--blue);margin-right:10px}
.tf .lab .tally{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0 12px}
.tf .lab .tally span{padding:5px 10px;border:1px solid var(--line);border-radius:6px;background:var(--bg)}
.tf .lab .tally b{font-size:17px;margin-left:10px}
.tf .lab .insight{background:var(--hint);border-left:3px solid var(--blue);padding:12px 15px;margin:10px 0}
.tf .lab p{margin:5px 0}.tf .lab .insight strong{font-size:16px}
.tf .lab .test{display:grid;grid-template-columns:6em 1fr;padding:6px 0;gap:6px}
.tf .lab .test b{color:var(--quiet);font-size:13px}
.tf .lab .numbers{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(185px,100%),1fr));gap:8px;margin:12px 0}
.tf .lab .numbers>div{padding:10px 12px;border:1px solid var(--line);border-radius:7px;background:var(--bg)}
.tf .lab .numbers strong{display:block;font-size:20px;letter-spacing:-.3px;color:var(--ink)}
.tf .lab .numbers small{display:block;font-size:12px}
.tf .lab .source{border-left:2px solid var(--line);padding:3px 12px;margin:14px 0}
.tf .lab .source small{display:block;font-size:12.5px}
.tf .lab .source a{font-weight:600}.tf .lab .source .mono{font-size:11px;color:var(--quiet)}
.tf .lab .source+.source{margin-top:18px}.tf .lab .verification{color:var(--quiet);font-size:12px;margin:6px 0 12px}
.tf .lab .decide{display:flex;justify-content:space-between;align-items:center;gap:10px}
.tf .lab .decide h3{margin:0}
@media(max-width:490px){.tf .lab .test{display:block}.tf .lab .test b{display:block}.tf .lab .rowtitle{font-size:14px}}
</style>"""
_COLORS = {
    "근거 확보": "accent",
    "반증 발견": "hold",
    "추가 검증": "warn",
    "범위 밖": "muted",
    "대조 보류": "hold",
}
_PROOF = {
    "edgar": "SEC 접수 정보와 본문 검색 대조",
    "original": "원문 문구 대조",
    "basket": "설정·환매 바스켓 대조",
    "incomplete-list": "명부 완전성 확인 필요",
    "name-hit": "명부 검색 결과 재검토",
    "index-miss": "SEC 본문 검색 불일치",
    "unavailable": "원문 접근 보류",
    "date-mismatch": "시점 불일치",
    "not-found": "문구 불일치",
}
_MATH = {
    "sum": "합계",
    "mean": "단순평균",
    "share": "앞 항목 합계 ÷ 마지막 항목 × 100",
    "growth": "(현재 ÷ 이전 − 1) × 100",
    "delta": "현재 − 이전",
    "revision": "(새 중간값 ÷ 이전 중간값 − 1) × 100 · 복수 기업은 단순평균",
}


def _state(doc):
    if not doc:
        return "조사 대기"
    return doc["state"] if doc["complete"] else "대조 보류"


def _finding(job, doc):
    if not job["topic"]:
        return "공개 용어를 식별하지 못했습니다. 연구 담당자가 공개 산업명과 연결한 뒤 검색합니다."
    if not doc:
        return "우선 확인할 항목　" + " · ".join(job["axes"])
    if not doc["complete"]:
        return "근거를 모두 대조하지 못해 결론과 계산을 보류했습니다. 자료별 확인 상태를 살펴보세요."
    return doc["finding"]


def _badge(state):
    return f'<span class="tag {_COLORS.get(state, "blue")}">{_e(state)}</span>'


def _item(title, body):
    return f'<div class="test"><b>{_e(title)}</b><span>{_e(body)}</span></div>'


def _numbers(calcs):
    if not calcs:
        return ""
    cells = notes = ""
    for c in calcs:
        name = _e(c["name"])
        unit = _e(c["unit"])
        value = f"{Decimal(c['result']):,.2f}"
        cells += f"<div><small>{name}</small><strong>{value} {unit}</strong></div>"
        refs = ", ".join(str(i) for i in c["refs"])
        notes += f"<p><b>{name}</b>　<small>자료 {refs}</small><br>{_e(_MATH[c['op']])}<br><code>{_e(' → '.join(c['values']))}</code></p>"
    return '<div class="numbers">' + cells + "</div>" + _details("산식과 입력값", notes)


def _source(i, s, job):
    proof = s["proof"]
    check = proof["check"]
    day = s.get("filed")
    when = "공개일 미확인"
    if day:
        when = (
            "기준일 전 공개"
            if day < job["as_of"]
            else "기준일 이후 공개"
            if day > job["as_of"]
            else "기준일 당일 · 선후 미확인"
        )
        when += " " + day
    label = _e(s["label"])
    if theme_evidence.safe(s["url"]):
        label = f'<a target="_blank" rel="noreferrer noopener" referrerpolicy="no-referrer" href="{_e(s["url"])}">{label} ↗</a>'
    ref = " · ".join(r["sha256"][:10] for r in proof.get("refs", []))
    when = (
        ("요청일 " if check == "basket" else "관찰 기준 ") + s["asof"] + "　·　" + when
    )
    finding = (
        _e(s["fact"])
        if check in theme_lab._ALLOWED
        else "대조 실패로 이 자료의 해석을 보류합니다."
    )
    if proof.get("names"):
        finding += f"<br>명부 {proof['examined']:,}행 중 {proof['matches']:,}행 일치 · {_e(', '.join(proof['names']))}"
    return (
        f'<div class="source"><b>{i}　</b>{label}<small>{_e(when)}</small><p>{finding}</p>'
        f"<small>{_e(s['locator'])}　·　{_e(_PROOF.get(check, '미확인'))}</small>"
        f"<small>대조 문구　{_e(' · '.join(s['anchors']))}</small>"
        f'<span class="mono">{_e(proof.get("accession", ""))}　SHA-256 {_e(ref or "—")}</span></div>'
    )


def _detail(job, doc, *, selected=False):
    state = _state(doc)
    out = f"<small>테마 기준일 {_e(job['as_of'])}　·　노션 자료 <code class='ref-id'>N-{_e(job['version'][:10])}</code></small>"
    if not doc:
        return (
            out
            + _item("조사할 질문", job["issue"])
            + _item("조사 상태", _finding(job, doc))
        )
    overdue = date.fromisoformat(doc["due"]) <= date.today()
    out += f"　<small>조사 {_e(doc['observed'])}　·　{'재조사 기한 도래' if overdue else '다음 확인'} {_e(doc['due'])}</small>"
    out += f'<div class="decide"><h3>{_e(doc["question"])}</h3>{_badge(state) if selected else ""}</div>'
    if selected:
        out += f'<div class="insight"><strong>{_e(_finding(job, doc))}</strong></div>'
    out += _item("선정 이유", doc["reason"])
    if doc["complete"]:
        out += (
            _numbers(doc["calculations"])
            + _item("반론과 한계", doc["counter"])
            + _item("다음 확인", doc["next"])
            + _item("판매 수요", doc["demand"])
        )
    else:
        out += _item("다음 확인", doc["next"])
    sources = doc["sources"]
    known = sum(
        bool(
            s.get("filed")
            and s["filed"] < job["as_of"]
            and s["proof"]["check"] in theme_lab._ALLOWED
        )
        for s in sources
    )
    refs = "".join(_source(i, s, job) for i, s in enumerate(sources, 1))
    out += _details(
        f"원문 {len(sources)}건과 대조 내역　·　기준일 전 공개 {known}건",
        refs,
        expanded=not doc["complete"],
    )
    return out + (
        '<p class="verification">에이전트의 조사 초안입니다. 원문 문구와 산식 입력값을 대조했습니다. '
        "문맥과 사업 범위는 담당자 검토가 필요합니다. 기준일 이후 자료는 사후 관찰에만 사용합니다.</p>"
        if doc["complete"]
        else ""
    )


def _panel(root, jobs, code=None):
    rows = []
    for j in jobs:
        if not code or j["code"] == code:
            rows.append((j, theme_lab.result(root, j)))
    if not rows:
        return ""
    out = _STYLE + '<section class="lab">'
    if code:
        j, doc = rows[0]
        if not j["original"]:
            out += _section(f"{_e(j['code'])}　{_e(j['title'])}", "새 원본 · 검토 전")
            out += '<p class="notice">노션 자료 번호를 복사해 아이디어 작성에 넣으면 이 버전을 인용할 수 있습니다. 제안과 실험은 담당자가 직접 저장합니다.</p>'
        out += _section("에이전트 조사", "공개 근거 · 검토 초안") + _detail(
            j, doc, selected=True
        )
    else:
        counts = Counter(_state(d) for j, d in rows)
        out += _section("테마별 에이전트 조사", f"{len(rows)}건 · 담당자 검토 전")
        if (root / "intake.json").is_file():
            info = theme_lab.read(root / "intake.json")
            label = {
                "local": "로컬에 저장된 노션 원본 사용 · 자동 수집 연결 대기",
                "failed": "노션 조회 실패 · 직전 원본 사용",
                "synced": "노션 수집 완료",
            }[info["state"]]
            local = datetime.fromisoformat(info["at"]).astimezone(
                timezone(timedelta(hours=9))
            )
            out += (
                f"<small>{_e(label)}　·　수집 점검 {local:%Y-%m-%d %H:%M} KST</small>"
            )
        out += (
            '<div class="tally">'
            + "".join(
                f'<span class="{_COLORS.get(s, "blue")}">{s}<b>{counts[s]}</b></span>'
                for s in (*theme_lab.STATES, "대조 보류", "조사 대기")
                if counts[s]
            )
            + "</div>"
        )
        out += '<p class="verification">각 행을 열어 검증 질문과 반론, 산식, 원문을 확인하세요. 판단은 해당 질문에 한정합니다. 출시 여부와 판매 수요는 별도로 검토합니다.</p>'
        for j, doc in rows:
            title = (
                f'<span class="rowtitle"><code>{_e(j["code"])}</code>{_e(j["title"])}'
                f'<span class="brief">{_e(_finding(j, doc))}</span></span>'
                + _badge(_state(doc))
            )
            out += _details(title, _detail(j, doc))
    return out + "</section>"


def render(desk, batch, code=None):
    if getattr(desk, "personal", True) or not getattr(desk, "team_home", None):
        return ""
    try:
        root = theme_lab.home(desk.team_home)
        data = theme_lab.tasks(root)
        if not data["jobs"]:
            return ""
        if data["batch"] != (batch["id"] if batch else ""):
            raise ValueError("원본 불일치")
        return _panel(root, data["jobs"], code)
    except (ValueError, KeyError, TypeError, IndexError, OSError):
        return '<p class="notice alert">에이전트 조사 보류 · 테마 원본 버전과 대조 기록을 다시 확인하세요.</p>'


def export(root):
    data = theme_lab.tasks(root)
    body = _panel(root, data["jobs"])
    title = '<div class="kicker">TUNA FARM RESEARCH　 /　신상품 개발</div><h1>테마 검증 노트</h1>'
    tools = """<style>.tf{max-width:1040px;margin:auto;padding:32px 5%}
    .tf nav{display:flex;flex-wrap:wrap;gap:10px;margin-top:16px}
    .tf nav>*{border:1px solid var(--line);padding:10px 12px;background:var(--panel);color:var(--ink);border-radius:6px;font:inherit}
    .tf nav input{flex:auto;min-width:0}.tf nav button{cursor:pointer}
    @media print{nav{display:none!important}}</style>
    <nav><input type="search" placeholder="테마, 기업, 지표 검색" aria-label="검색">
    <select aria-label="판단별 보기"><option value="">모든 판단</option></select>
    <button type="button">모두 펼치기</button></nav><p class="caption" aria-live="polite"></p>"""
    script = """<script>
    const cards=[...document.querySelectorAll('.lab>details')], filter=document.querySelector('select'),
    search=document.querySelector('input'), expand=document.querySelector('button');
    const badge=c=>c.querySelector('summary .tag').textContent;
    for (const t of new Set(cards.map(badge))) filter.add(new Option(t,t));
    function show(){
      let n=0;
      for (const c of cards){
        c.hidden=!!((filter.value && badge(c)!==filter.value) ||
          !c.textContent.toLowerCase().includes(search.value.trim().toLowerCase()));
        if(!c.hidden)n++;
      }
      document.querySelector('nav+p').textContent=n+'건 표시';
    }
    filter.onchange=search.oninput=show;
    expand.onclick=()=>{const open=expand.textContent==='모두 펼치기';
      for(const c of cards)if(!c.hidden)c.open=open;
      expand.textContent=open?'모두 접기':'모두 펼치기';
    };show();</script>"""
    html = _page(title + tools + body + script, "light", standalone=True)
    dest = _private_path(root / "report.html")
    tmp = _private_path(root / "report.part")
    tmp.write_text(html, encoding="utf-8")
    tmp.replace(dest)
