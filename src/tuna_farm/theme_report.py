"""A portable, private research report. No external resources, persistence or remote navigation."""

from base64 import b64encode
from collections import Counter
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from html.parser import HTMLParser

from .history_render import _CSS, _details, _e, _line
from .proposal_score import CRITERIA

_STAGES = (("strategy", "전략 연구"), ("validation", "전략 검증"),
           ("incubation", "모의 운용"), ("verdict", "검토와 결과"))
_WEIGHTS = tuple((title, weight) for _, title, weight in CRITERIA)

_STYLE = """
body:has(.tf.light){background:#f3f6f6}
[hidden]{display:none!important}
.tf.light{--ink:#122d3b;--quiet:#4d6572;--line:#d7e2e3;--accent:#00695e;--blue:#145a80;
--hint:#edf7f5;--panel:#f4f8f8;--warn:#94520c;--hold:#a33c39;background:transparent;padding:0;
font:15px/1.66 "Malgun Gothic","Apple SD Gothic Neo",system-ui,sans-serif;letter-spacing:-.025em;
font-variant-numeric:tabular-nums}
.inner{width:min(1240px,92%);margin:auto}
.mast{background:#0b2b3d;color:white}.mast .inner,.tools,.filters,.pager,.tabs,.actions,.brand,.origin{
display:flex;flex-wrap:wrap;align-items:center;gap:10px}
.mast .inner,.tools,.pager{justify-content:space-between}
.mast .inner{min-height:68px;padding-block:10px}.brand{font-size:21px;font-weight:750;letter-spacing:-.7px}
.brand span{font-size:14px;font-weight:500;color:#c4dbdf;border-left:1px solid #59747e;padding-left:16px;margin-left:6px}
.origin{color:#c9dcdf;font-size:13px;gap:18px}.origin button{color:#fff;background:#184558;border-color:#587583}
.tf button,.tf input,.tf select{font:inherit;font-size:14px;letter-spacing:inherit;padding:8px 13px;line-height:1.5;
border:1px solid #c5d5d9;border-radius:7px;max-width:100%;color:inherit;background:white}
.tf button,.tf select{cursor:pointer}.tf button{font-weight:650}.tf button:hover{background:var(--hint);color:var(--accent)}
.tf button:disabled{opacity:.45;cursor:default}.tf .origin button{background:#184558;color:white;border-color:#587583}
.tf .origin button:hover{background:#226172}
.tf button[aria-pressed=true]{color:white;background:var(--accent);border-color:var(--accent)}
.headline{margin:32px 0 25px}.tf .headline>h1,.tf .headline>h2{font-size:clamp(24px,3vw,34px);font-weight:750;
line-height:1.4;letter-spacing:-1.2px;outline:none}.headline>p{margin-top:8px;color:var(--quiet);max-width:88ch}
.tf .kicker{font-size:13px;letter-spacing:0;margin-bottom:6px}.tf .headline .answer{font-size:17px;color:var(--ink)}
.plain{font-size:13px;color:var(--quiet)}.tools{margin-bottom:13px}.filters,.actions{gap:6px}
.tf input[type=search]{width:255px}.tf .reset{border-color:transparent;background:none;color:var(--blue)}
.paper{background:#fff;border-radius:13px;border:1px solid var(--line);min-width:0;overflow:hidden}
.tf .sheet{white-space:normal;text-align:left;font-size:14px;line-height:1.6}
.tf .sheet td,.tf .sheet th{padding:15px 16px}.sheet th{white-space:nowrap}
.tf .sheet th:first-child{width:25%}.sheet th:nth-child(2){width:30%}
.tf .sheet th:nth-child(3){width:145px}
.preview{margin-bottom:18px}.preview summary{font-size:14px}
.weights{display:grid;grid-template-columns:repeat(auto-fit,minmax(115px,1fr));gap:8px;margin:12px 0}
.weights>div{background:#fff;padding:12px 15px;border-radius:8px;border:1px solid var(--line)}
.weights b{display:block;color:var(--accent);font-size:18px}
.tf .sheet .open{border:none;background:none;padding:0;font-size:16px;text-align:left;color:var(--blue)}
.tf .sheet .open:hover{text-decoration:underline;text-underline-offset:3px}
.tf .sheet small{margin-top:4px;color:var(--quiet);font-size:13px}
.tf .sheet tbody tr:last-child td{border-bottom:0}
.pill{display:inline-block;padding:3px 9px;color:var(--accent);background:#e3f4ef;border-radius:5px;
font-size:13px;font-weight:650;white-space:nowrap}.pill.wait{background:#fff1dd;color:#8e4c0a}
.pill.stop{background:#eef1f4;color:#536475}.pager{margin-top:22px}.case .headline{margin:20px 0}
.case .headline small{margin-left:10px;font-size:13px}.tabs{border-bottom:1px solid var(--line);
margin:20px 0 0;gap:4px}.tf .tabs button{border:0;border-radius:0;border-bottom:3px solid transparent;
padding:11px 18px;background:transparent;color:var(--quiet)}
.tf .tabs button[aria-pressed=true]{border-color:var(--accent);background:transparent;color:var(--accent)}
.stage{padding:24px 28px}.stage>h2:first-child,.stage>.section-head:first-child{margin-top:0}
.stage p+p,.stage article+article,.stage .scroll+p,.stage .panel+.panel{margin-top:13px}
.stage article{padding:16px;border:1px solid var(--line);border-radius:9px}
.stage svg{display:block;max-width:100%;height:auto;margin:auto}
.tf .stage table{white-space:normal;font-size:14px;text-align:left;min-width:min(600px,100%)}
.tf .stage td,.tf .stage th{padding:11px 12px;min-width:75px;overflow-wrap:break-word}
.tf .stage th{font-size:13px}.stage .rule>b{max-width:76%}
.tf .stage table td:first-child{min-width:98px}
.tf .stage h2{font-size:18px}.tf .stage h3{font-size:16px}.stage .rule>b{font-weight:600}
.tf footer{margin:26px 0 0;padding-bottom:30px;color:var(--quiet);font-size:13px}
.tf footer code{user-select:all}.tf .printstage{display:none}
@media(max-width:970px){.inner{width:95%}.tf .sheet td,.tf .sheet th{padding:12px 10px}.stage{padding:17px}}
@media(max-width:740px){.inner{width:92%}.headline{margin:22px 0 16px}.origin{width:100%;justify-content:space-between}
.tf .sheet,.sheet tbody,.sheet tr,.sheet td{display:block}.sheet thead{display:none}
.tf .sheet tr{padding:13px 14px;border-bottom:1px solid var(--line)}.tf .sheet tr:last-child{border:0}
.tf .sheet td{padding:4px 0;border:0}.tf .sheet td[data-label]{display:grid;grid-template-columns:78px 1fr;gap:6px}
.tf .sheet td[data-label]:before{content:attr(data-label);font-size:13px;color:var(--quiet)}
.tf .sheet td[data-label] small{display:inline}.tf .filters{width:100%}.tf input[type=search]{width:100%}
.tf .tabs{display:grid;grid-template-columns:repeat(4,1fr);gap:2px}.tf .tabs button{padding:10px 0;font-size:13px}
.tf .stage table{min-width:500px}.tf .stage .rule{display:block}.tf .stage .rule>b{display:block;text-align:left;max-width:none}
.tf button,.tf select{font-size:13px;padding:7px 10px}.case .headline small{display:block;margin:8px 0}
.pager{gap:6px}.stage{padding:15px}}
@media print{
@page{margin:14mm}
body:has(.tf.light),.mast,.tf.light{background:white;color:#111}.inner{width:100%}.tf .origin,.tf .brand span{color:#333}
.tf button:not(.open),.tools,.tabs,.pager,footer details,.screen-only{display:none!important}
.tf.light,.tf .sheet,.tf .stage table,.tf .sheet .open{font-size:10pt}.tf .stage .printstage{display:block;font-size:14pt;
margin:12pt 0 6pt;color:#155c55}.tf .stage[hidden]{display:block!important}
.tf .case[hidden],.tf #overview[hidden]{display:none!important}
.paper,.tf .scroll{overflow:visible;border:none}.tf .sheet td,.tf .sheet th,.tf .stage td,.tf .stage th{padding:5px}
.tf .stage table,.tf .stage td,.tf .stage th,.tf .stage table td:first-child{min-width:0;white-space:normal}
.tf .stage{padding:0}tr,svg,.rule,.notice,.metric{break-inside:avoid}.tf h2,.tf .section-head{break-after:avoid}
.tf .headline{margin:10px 0}.tf th{position:static}.tf .headline>h1,.tf .headline>h2{font-size:18pt}}
"""

_SCRIPT = r"""
(() => {
  const byId = id => document.getElementById(id);
  const overview = byId('overview'), search = byId('search'), gate = byId('gate');
  const rows = Array.from(document.querySelectorAll('.sheet tbody tr'));
  const choices = Array.from(document.querySelectorAll('.actions button'));
  const cases = Array.from(document.querySelectorAll('section.case'));
  const tabs = Array.from(document.querySelectorAll('.tabs button'));
  let action = '', current = -1, stage = 0, visible = [], opened = [];
  const fold = s => s.toLocaleLowerCase('ko').replace(/\s/g, '');
  const words = rows.map(r => fold(r.textContent));
  function filter() {
    const q = fold(search.value);
    visible = [];
    rows.forEach((row, n) => {
      row.hidden = Boolean((action && row.dataset.action !== action) ||
        (gate.value && gate.value !== row.dataset.gate) || !words[n].includes(q));
      if (!row.hidden) visible.push(n);
    });
    byId('count').textContent = visible.length + ' / ' + rows.length + '건';
    byId('empty').hidden = visible.length !== 0;
    choices.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.action === action)));
  }
  function switchStage(n) {
    stage = n;
    tabs.forEach((b,i) => b.setAttribute('aria-pressed', String(i === n)));
    cases[current].querySelectorAll('.stage').forEach((p,i) => p.hidden = i !== n);
  }
  function show(n) {
    const k = visible.indexOf(n);
    if (k < 0) return;
    current = n;
    overview.hidden = true;
    byId('reader').hidden = false;
    cases.forEach((c,i) => c.hidden = i !== n);
    byId('position').textContent = (k + 1) + ' / ' + visible.length;
    byId('prev').disabled = k === 0;
    byId('next').disabled = k === visible.length - 1;
    cases[n].querySelector('.paper').before(byId('tabs'));
    switchStage(stage);
    cases[n].querySelector('.headline h2').focus({preventScroll:true});
    window.scrollTo(0,0);
  }
  function back() {
    const old = current;
    if (old < 0) return;
    current = -1;
    overview.hidden = false;
    byId('reader').hidden = true;
    rows[old].querySelector('.open').focus();
  }
  const step = d => show(visible[visible.indexOf(current) + d]);
  choices.forEach(b => b.onclick = () => { action = b.dataset.action; filter(); });
  rows.forEach((r,i) => r.querySelector('.open').onclick = () => { stage = 0; show(i); });
  tabs.forEach((b,i) => b.onclick = () => switchStage(i));
  search.oninput = gate.onchange = filter;
  byId('reset').onclick = () => { action = gate.value = search.value = ''; filter(); search.focus(); };
  byId('prev').onclick = () => step(-1);
  byId('next').onclick = () => step(1);
  byId('back').onclick = back;
  document.addEventListener('keydown', e => {
    if (current < 0 || e.ctrlKey || e.metaKey || e.altKey || e.target.closest('.scroll')) return;
    if (e.key === 'Escape') back();
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      e.preventDefault();
      step(e.key === 'ArrowLeft' ? -1 : 1);
    }
  });
  byId('print').onclick = () => window.print();
  window.addEventListener('beforeprint', () => {
    if (current < 0) return;
    opened = Array.from(cases[current].querySelectorAll('details:not([open])'));
    opened.forEach(d => d.open = true);
  });
  window.addEventListener('afterprint', () => { opened.forEach(d => d.open = false); opened = []; });
  filter();
})();
"""


class _Fragment(HTMLParser):
    """Allow inert report markup. Never activate a link or a client-provided handler."""

    _tags = frozenset(["div", "p", "span", "b", "strong", "em", "i", "u", "s", "h1", "h2", "h3", "h4", "h5", "h6", "small", "sub", "sup", "br", "hr", "ul", "ol", "li", "dl", "dt", "dd", "article", "aside", "header", "footer", "section", "code", "pre", "table", "caption", "thead", "tbody", "tfoot", "tr", "th", "td", "details", "summary", "figure", "figcaption", "blockquote", "time", "abbr", "a", "svg", "g", "path", "rect", "circle", "ellipse", "polygon", "polyline", "line", "text", "tspan", "title", "desc", "defs", "clippath", "lineargradient", "stop"])

    def __init__(self):
        super().__init__()
        self.out = []
        self.stack = []

    def handle_starttag(self, tag, attrs):
        if tag not in self._tags:
            raise ValueError("허용되지 않은 보고서 요소입니다.")
        tag = "span" if tag == "a" else tag
        self.out.append("<" + tag)
        for name, value in attrs:
            if (name.startswith("on") or name in ("href", "xlink:href", "src", "id", "name", "target", "download")
                    or not name.replace("-", "").isalnum()):
                continue
            self.out.append(f' {name}="{_e(value or "")}"')
        self.out.append(">")
        if tag not in {"br", "hr"}:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        tag = "span" if tag == "a" else tag
        if tag in ("br", "hr"):
            return
        if not self.stack or self.stack.pop() != tag:
            raise ValueError("보고서 요소의 닫는 위치를 확인하세요.")
        self.out.append("</" + tag + ">")

    def handle_data(self, data):
        self.out.append(_e(data))


def _fragment(html):
    parser = _Fragment()
    parser.feed(html)
    parser.close()
    if parser.stack:
        raise ValueError("닫히지 않은 보고서 요소입니다.")
    return "".join(parser.out)


def _time(value):
    if not value:
        return "미확인"
    date = datetime.fromisoformat(value)
    if not date.tzinfo:
        return _e(value)
    return date.astimezone(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M KST")


def _pill(action):
    tone = "stop" if "종료" in action else "wait" if "보류" in action else ""
    return f'<span class="pill {tone}">{_e(action)}</span>'


def _row(case):
    action, gate = case["action"], case["gate"]
    headline = f'<small>{_e(case["headline"])}</small>' if case.get("headline") else ""
    return (f'<tr data-action="{_e(action)}" data-gate="{_e(gate)}">'
            f'<td><button type="button" class="open">{_e(case["title"])}</button>'
            f'<small>{_e(case["code"])}　·　{_e(case["status"])}</small></td>'
            f'<td>{_e(case["issue"])}</td>'
            f'<td data-label="단계 · 예비 점수">{_e(gate)} · {_e(case["score"])}점</td>'
            f'<td data-label="검토 제안"><div>{_pill(action)}{headline}</div></td></tr>')


def _score_guide(case=None):
    ratings = (case or {}).get("ratings", [])
    parts = []
    for i, (name, weight) in enumerate(_WEIGHTS):
        value = f"{_e(ratings[i])} / 5점" if i < len(ratings) else ""
        parts.append(f'<div>{name} · {weight}%<b>{value}</b></div>')
    return ('<details class="preview"><summary>예비 점수 · 100점 만점　/　작성 보조용 예비 평가 · 독립 심사 전</summary>'
            '<div class="weights">' + "".join(parts) + '</div>'
            '<p>각 항목의 점수(1~5점)를 5로 나누고 배점을 곱해 합산합니다. '
            '70점 이상은 개발 우선 검토, 55~69점은 짧은 확인, 55점 미만은 보류·종료 검토 구간입니다.</p>'
            '<p class="plain">검토 순서를 정할 때 참고하는 기준입니다. 실제 검토 제안은 단계별 근거와 함께 읽어 주세요.</p></details>')


def _overview(cases):
    counts = Counter(c["action"] for c in cases)
    primary = sum(bool(c.get("replay")) for c in cases)
    peers = sum(not c.get("replay") and any(x.get("status") == "ok" for x in c.get("observations", {}).values())
                for c in cases)
    gates = sorted({c["gate"] for c in cases})
    options = "".join(f'<option value="{_e(k)}">{_e(k)}</option>' for k in gates)
    choices = "".join(f'<button data-action="{_e(k)}">{_e(k or "전체")} {n}</button>'
                      for k, n in [("", len(cases)), *counts.items()])
    return f"""<section id="overview">
    <div class="headline"><div class="kicker">신상품 개발 · 검토 대기</div>
    <h1>테마별 검토 결과</h1><p>팀 후보 종목 관측 {primary}건　·　타사만 관측 {peers}건　·　자료 보류 {len(cases)-primary-peers}건</p>
    <p>노션의 당시 판단과 이번 검토 제안은 각각 표시합니다. 집계한 가격은 사후 관찰입니다. 등록 후 모의 성과와 독립 평가가 필요합니다.</p></div>{_score_guide()}
    <div class="tools"><div class="actions" role="group" aria-label="검토 제안">{choices}</div>
    <div class="filters"><input id="search" type="search" aria-label="테마 검색" placeholder="테마, 코드, 질문 검색"
    autocomplete="off" spellcheck="false"><select id="gate" aria-label="검토 단계">
    <option value="">모든 단계</option>{options}</select><button class="reset" id="reset">초기화</button>
    <span class="plain" id="count" aria-live="polite"></span></div></div>
    <div class="paper"><table class="sheet"><thead><tr><th>테마 · 노션 상태</th><th>판단을 바꿀 질문</th>
    <th>단계 · 예비 점수</th><th>검토 제안과 주요 근거</th></tr></thead>
    <tbody>{''.join(_row(c) for c in cases)}</tbody></table>
    <div id="empty" class="empty" hidden>조건에 맞는 테마가 없습니다. 검색어와 선택 조건을 확인하세요.</div></div></section>"""


def _case(case, sections):
    title = _e(case["title"])
    proposal = case.get("proposal") or {}
    subtitle = f'<p>{_e(proposal["title"])}</p>' if proposal.get("title") and proposal["title"] != case["title"] else ""
    result = f'<p class="answer">{_e(case["headline"])}</p>' if case.get("headline") else ""
    panels = []
    for key, label in _STAGES:
        content = _fragment(sections.get(key, "")) or '<div class="empty">이 단계에 등록된 근거가 없습니다.</div>'
        panels.append(f'<section class="stage" aria-label="{label}"><h2 class="printstage">{label}</h2>{content}</section>')
    return f"""<section class="case" hidden>
    <div class="headline"><div class="kicker">{_e(case['code'])}　·　노션 {_e(case['status'])}</div>
    <h2 tabindex="-1">{title}</h2>{subtitle}<p>{_pill(case['action'])}
    <small>검토 단계 {_e(case['gate'])}　·　{_e(case['score'])}점　·　검토 대기</small></p>
    <p>{_e(case['issue'])}</p>{result}</div>{_score_guide(case)}<div class="paper">{''.join(panels)}</div></section>"""


def document(batch, sections):
    """Build a complete offline report with searchable cases and independent stage panels."""
    cases = batch["cases"]
    if len({c["code"] for c in cases}) != len(cases):
        raise ValueError("중복된 테마 코드가 있습니다.")
    tabs = "".join(f"<button>{label}</button>" for _, label in _STAGES)
    content = "".join(_case(c, sections.get(c["code"], {})) for c in cases)
    guide = batch.get("guide") or {}
    sources = (_line("검토 자료", _e(guide.get("title"))) + _line("원문 수정", _time(guide.get("edited_at")))
               + _line("원문 주소", f'<code>{_e(guide.get("url"))}</code>'))
    signature = b64encode(sha256(_SCRIPT.encode()).digest()).decode()
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline';
    script-src 'sha256-{signature}'; connect-src 'none'; form-action 'none'; base-uri 'none'">
    <meta name="referrer" content="no-referrer"><title>Tuna Farm · 테마별 검토 결과</title>
    <style>{_CSS}{_STYLE}</style></head>
    <body><main class="tf light"><header class="mast"><div class="inner">
    <div class="brand"><svg width="39" height="26" viewBox="0 0 39 26" aria-hidden="true">
    <path d="M1 3L11 9Q24 -2 38 13Q24 28 11 17L1 23L4 13Z" fill="#81dfcc"/>
    <path d="M12 9L19 2L25 7M12 17L19 24L25 19" fill="#81dfcc"/>
    <circle cx="29" cy="12" r="1.9" fill="#0b2b3d"/></svg>Tuna Farm<span>신상품 연구</span></div>
    <div class="origin">팀 내부용　·　자료 기준 {_e(batch['as_of'])}<button id="print">인쇄</button></div></div></header>
    <div class="inner">{_overview(cases)}
    <div id="reader" hidden><div class="pager"><button id="back">← 목록으로</button>
    <span class="plain screen-only">선택한 테마의 네 단계를 함께 인쇄합니다.</span>
    <div class="filters"><button id="prev">← 이전</button><span class="plain" id="position"></span>
    <button id="next">다음 →</button></div></div><nav id="tabs" class="tabs" aria-label="연구 단계">{tabs}</nav>
    {content}</div><footer><div class="flex"><span>팀 검토용 초안　·　작성 {_time(batch['created_at'])}</span>
    <code>{_e(batch['id'])}</code></div>{_details("검토 자료와 원문 주소", sources)}</footer>
    </div></main><script>{_SCRIPT}</script></body></html>"""
