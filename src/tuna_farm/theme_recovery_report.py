"""Self-contained, local report for retrospective, dated theme research."""
import re
from base64 import b64encode
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from html import escape
from math import isfinite
from urllib.parse import unquote, urlsplit

_PRIVATE = re.compile(
    r"(?i)(?:file:/{1,3}|[a-z]:[\\/](?!/)|\\\\|(?:^|\s)(?:/|~/|\.\.?[\\/])[^/\s]+[/\\]"
    r"|\b(?:authorization|api[-_ ]?key|access[-_ ]?key|password|token|secret|credential|private[-_ ]?key)\s*[=:]"
    r"|Bearer\s+\S+|\b(?:sk-|ntn_|secret_)[\w-]{12,}|[?&](?:[\w.-]*(?:token|key|signature|credential)|sig|auth)=)"
)


def _e(value):
    if _PRIVATE.search(unquote(str(value))):
        return "비공개 자료"
    return escape(str(value), quote=True) if value is not None and value != "" else "미확인"


def _link(url, title):
    """Only explicit clicks may navigate. Reject ambiguous host and scheme syntax."""
    if (isinstance(url, str) and not _PRIVATE.search(unquote(url))
            and not any(c.isspace() or ord(c) < 32 or c in '\\<>"' for c in url)):
        try:
            parsed = urlsplit(url)
            if (parsed.scheme == "https" and parsed.hostname and parsed.username is None
                    and parsed.password is None and parsed.port in (None, 443)):
                return f'<a href="{_e(url)}" target="_blank" rel="noopener noreferrer">{_e(title)} ↗</a>'
        except ValueError:
            pass
    return _e(title)


def _day(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _stamp(value):
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo:
            return dt.astimezone(timezone(timedelta(hours=9))).strftime("%Y-%m-%d %H:%M KST")
    except (TypeError, ValueError):
        pass
    return _e(value)


def _list(values, tag="ul"):
    return f"<{tag}>" + "".join(f"<li>{_e(v)}</li>" for v in values) + f"</{tag}>" if values else ""


def _quote(row, cutoff):
    price, unit = row.get("close"), row.get("currency")
    day = _day(row.get("quote_date"))
    if (day and day == cutoff and type(price) in (int, float) and isfinite(price) and price > 0
            and isinstance(unit, str) and unit.strip()):
        amount = f"{price:,.2f}" if unit in ("USD", "EUR") and round(price, 2) == price else f"{price:,}"
        value = f'<strong class="number">{amount} {_e(unit)}</strong><small>{day} 현지</small>'
    else:
        value = '<strong class="warn">종가 확인 보류</strong>'
        if day and day != cutoff:
            value += f'<small>자료일 {day} · 기준일 불일치</small>'
    if row.get("market"):
        value += f'<small>{_e(row["market"])}</small>'
    if row.get("quote_note") and row.get("quote_note") != "종가 확인":
        value += f'<small>{_e(row["quote_note"])}</small>'
    return value


def _filing(row, cutoff):
    filing = row.get("filing") or {}
    filed = _day(filing.get("filed"))
    if not filed or not cutoff:
        return '<span class="muted">공시일 미확인</span>'
    if filed >= cutoff:
        return f'<span class="warn">비교 제외</span><small>{_e(filing["filed"])} 공시<br>발굴일 당일 또는 이후</small>'
    return (_link(filing.get("url"), filing.get("form") or "실적 공시")
            + f'<small>공시 {_e(filing["filed"])}</small><small>결산 {_e(filing.get("end"))}</small>')


def _company(row, cutoff):
    first, last = row.get("initial") is True, row.get("final") is True
    badges = ('<span class="chip">초기 명시</span>' if first else "")
    if last:
        badges += '<span class="chip accent">최종 후보</span>'
    identifier = f'<small>{_e(row["identifier"])}</small>' if row.get("identifier") else ""
    stage = _e(row.get("stage"))
    return (f'<tr data-initial="{int(first)}" data-final="{int(last)}" data-stage="{stage}">'
            f'<th scope="row"><strong>{_e(row.get("name"))}</strong><small>{_e(row.get("symbol"))}</small>'
            f'{identifier}</th><td data-label="단계">{stage}<div class="badges">{badges}</div></td>'
            f'<td data-label="근거와 이유">{_e(row.get("evidence"))}</td>'
            f'<td data-label="시장과 종가">{_quote(row, cutoff)}</td>'
            f'<td data-label="직전 공시">{_filing(row, cutoff)}</td></tr>')


def _roster(case, i):
    rows = case.get("roster", [])
    if not rows:
        return '<h3>후보별 근거</h3><p class="empty">확인할 수 있는 후보 명단이 없습니다.</p>'
    cutoff = _day(case.get("discovery"))
    stages = dict.fromkeys(_e(r.get("stage")) for r in rows)
    options = "".join(f'<option value="{stage}">{stage}</option>' for stage in stages)
    body = "".join(_company(row, cutoff) for row in rows)
    return f"""
    <section class="roster" aria-labelledby="companies-{i}">
      <div class="bar"><h3 id="companies-{i}">후보별 근거</h3>
        <span class="count" role="status" aria-live="polite">전체 {len(rows)}개</span></div>
      <p class="sub">종가는 {_e(case.get("discovery"))} 현지 거래일과 대조했습니다.
      실적은 발굴일 전에 발표된 공시만 표시합니다. 초기 명시 표시가 없는 기업은 단계와 근거를 확인하세요.</p>
      <div class="tools interactive">
        <label class="search"><span class="sr">기업명, 종목코드, 근거 검색</span>
          <input type="search" placeholder="기업명, 종목코드, 근거 검색" autocomplete="off"></label>
        <label><span class="sr">단계 필터</span><select class="stage"><option value="">모든 단계</option>{options}</select></label>
        <label><span class="sr">명단 필터</span><select class="membership"><option value="">전체 명단</option>
          <option value="initial">초기 명시</option><option value="final">최종 후보</option></select></label>
        <button class="reset" type="button">초기화</button>
      </div>
      <div class="scroll" role="region" aria-label="후보 명단과 시세 및 공시" tabindex="0">
        <table><caption class="sr">후보별 근거, 현지 거래 종가와 발굴 전 공시</caption>
          <thead><tr><th scope="col">기업 · 종목코드</th><th scope="col">단계</th><th scope="col">근거와 이유</th>
          <th scope="col">시장과 종가</th><th scope="col">직전 공시</th></tr></thead><tbody>{body}</tbody></table>
      </div>
      <p class="empty" hidden>조건에 맞는 후보가 없습니다. 검색어나 필터를 바꿔 보세요.</p>
    </section>"""


def _timeline(case):
    entries = []
    for key, title in (("discovery", "테마 발굴"), ("map_date", "후보 명단 작성")):
        if case.get(key):
            entries.append((case[key], f'<strong>{title}</strong>'))
    for record in case.get("related", []):
        source, names = record.get("source"), record.get("names") or []
        title = _link(source, record.get("title"))
        content = f"<strong>{title}</strong>"
        if source and not str(source).startswith(("https:", "http:")):
            content += f'<small>{_e(source)}</small>'
        if names:
            content += '<p>' + " · ".join(map(_e, names)) + "</p>"
        entries.append((record.get("date"), content))
    entries.sort(key=lambda pair: _day(pair[0]) or date.max)
    items = "".join(f'<li><time>{_e(day)}</time><div>{text}</div></li>' for day, text in entries)
    sources = "".join(f'<li>{_link(s.get("url"), s.get("title"))}</li>' for s in case.get("references", []))
    if not items and not sources:
        return ""
    timeline = f'<ol class="timeline">{items}</ol>' if items else ""
    refs = f'<div><h4>참고 원문</h4><ul class="refs">{sources}</ul></div>' if sources else ""
    return f'<section class="paper"><h3>시간순 기록과 출처</h3><div class="sources">{timeline}{refs}</div></section>'


def _peer(peer, cutoff):
    day, filed = peer.get("date"), peer.get("filed")
    if peer.get("basis") == "reported":
        when = "원문 기준일 " + _e(day)
    elif peer.get("basis") == "requested":
        when = f'<span class="warn">조회 요청일 {_e(day)} · 원문 적용일 미확인</span>'
    else:
        when = f'자료일 {_e(day)} · 기준 확인 필요'
    if filed:
        when += "　·　공시 " + _e(filed)
        if cutoff and _day(filed) and _day(filed) >= cutoff:
            when += ' <span class="chip amber">발굴 당일 또는 이후 공시</span>'
    else:
        when += "　·　최초 공개일 미확인"
    names = peer.get("names") or []
    members = ""
    if names:
        names_html = " · ".join(map(_e, names))
        members = f'<details><summary>구성종목 이름 {len(names)}개</summary><p>{names_html}</p></details>'
    note = f'<p>{_e(peer["note"])}</p>' if peer.get("note") else ""
    link = _link(peer.get("url"), "공개 원문") if peer.get("url") else ""
    return (f'<article class="peer"><div class="bar"><div>{when}</div>{link}</div>'
            f'<div class="peer-body"><b>{_e(peer.get("count"))}개</b>{note}</div>{members}</article>')


def _peers(case):
    groups = {}
    for peer in case.get("peers", []):
        key = (peer.get("kind"), peer.get("code"), peer.get("name"))
        groups.setdefault(key, []).append(peer)
    if not groups:
        return ""
    out = ('<section class="paper"><h3>비교 상품의 공개 자료</h3>'
           '<p class="sub">설정·환매 바스켓과 실제 보유 내역은 구분해서 읽으세요. '
           '조회 요청일만 확인된 자료로 당시 편입 여부를 확정할 수 없습니다.</p>')
    for (kind, code, title), entries in groups.items():
        label = {"pcf": "설정·환매 바스켓 (PCF)", "holdings": "보유 내역"}.get(kind, "자료 유형 미확인")
        entries.sort(key=lambda row: _day(row.get("date")) or date.max)
        dates = [_e(row["date"]) for row in entries if _day(row.get("date"))]
        scope = " ~ ".join(dict.fromkeys((dates[0], dates[-1]))) if dates else "기준일 미확인"
        body = "".join(_peer(row, _day(case.get("discovery"))) for row in entries)
        out += (f'<details class="group"><summary>{_e(title)} <span class="code">{_e(code)}</span> '
                f'<span class="chip">{label}</span><small>{scope}　·　{len(entries)}건</small></summary>'
                f'<div class="peers">{body}</div></details>')
    return out + "</section>"


def _case(code, case, i):
    metrics = (("documented", "초기 명단 복원"), ("screen_count", "검증 메모"), ("final_count", "최종 후보"))
    numbers = "".join(f'<div><dt>{label}</dt><dd>{_e(case.get(k))}</dd></div>' for k, label in metrics)
    mismatch = ""
    documented, screen = case.get("documented"), case.get("screen_count")
    if documented is not None and screen is not None and documented != screen:
        explanation = ("후보 조정표는 개별 이름을, 검증 메모는 집계 수를 기준으로 표시합니다."
                       if documented > screen else "초기 명단에 없는 이름은 최종 후보에서 가져와 채우지 않았습니다.")
        mismatch = f'<p class="warn">초기 명단과 검증 메모의 수가 다릅니다. {explanation}</p>'
    notes = _list(case.get("notes"))
    if case.get("next_check"):
        notes += '<p class="sub"><b>다음 확인</b>　'+_e(case["next_check"])+"</p>"
    return f"""
    <article id="theme-{i}" class="theme" role="tabpanel" aria-labelledby="tab-{i}" tabindex="0">
      <section class="paper lead">
        <div><span class="eyebrow">{_e(code)}　/　{_e(case.get("discovery"))} 발굴　·　{_e(case.get("map_date"))} 작성</span>
          <h2>{_e(case.get("title"))}</h2><p class="headline">{_e(case.get("headline"))}</p>{notes}</div>
        <div class="totals"><dl class="metrics">{numbers}</dl>{mismatch}</div>
      </section>
      {_roster(case, i)}
      {_timeline(case)}
      {_peers(case)}
    </article>"""


_STYLE = """
:root{color-scheme:light;--ink:#112d3b;--muted:#526979;--teal:#00675d;--wash:#e5f5f0;--line:#d5e1e6;
--base:#f3f6f8;--focus:#168499;--blue:#095f90;--amber:#884802;--radius:14px}
*{box-sizing:border-box}
body{margin:0;background:var(--base);color:var(--ink);font:15px/1.65 "Malgun Gothic","맑은 고딕","Apple SD Gothic Neo",sans-serif;
font-variant-numeric:tabular-nums;letter-spacing:-.025em;word-break:keep-all;overflow-wrap:anywhere}
body,h1,h2,h3,h4,p,ul,ol,dl,dd{margin:0}
ul,ol{padding-left:1.35em}li+li{margin-top:6px}li::marker{color:var(--teal)}
header{background:white;border-bottom:1px solid var(--line)}
.wrap{width:min(94%,1370px);margin-inline:auto;min-width:0}
.bar,.brand,.actions,.tools,.badges,.tabs{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.bar{justify-content:space-between}.mast{min-height:69px;padding-block:12px}.brand{font-size:20px;font-weight:800}
.mark{display:inline-flex;align-items:flex-end;gap:3px;height:23px}
.mark i{display:block;width:6px;height:52%;background:var(--teal);border-radius:3px}
.mark i:nth-child(2){height:100%}.mark i:nth-child(3){height:74%;background:#53a997}
.brand .label{font-size:14px;font-weight:600;color:var(--muted);border-left:1px solid var(--line);padding-left:13px}
.actions{font-size:13px;color:var(--muted);gap:14px}
button,select,input{border:1px solid #bdcfd5;border-radius:8px;min-height:42px;background:#fff;color:var(--ink);
font:inherit;font-size:14px;letter-spacing:inherit;padding:8px 13px;max-width:100%}
button,summary,select{cursor:pointer}button{font-weight:bold}
button:hover{border-color:var(--teal);color:var(--teal)}
button:focus-visible,input:focus-visible,select:focus-visible,a:focus-visible,summary:focus-visible,[tabindex]:focus-visible{
outline:3px solid var(--focus);outline-offset:3px}
a{color:var(--blue);text-underline-offset:3px;text-decoration-thickness:1px}
a:hover{color:var(--teal)}.interactive,[hidden]{display:none!important}
.ready .interactive:not([hidden]){display:flex!important}
.sr{position:absolute;clip-path:inset(50%);overflow:hidden;width:1px;height:1px;white-space:nowrap}
.intro{padding:30px 0 18px}h1{font-size:clamp(24px,3vw,34px);line-height:1.36;letter-spacing:-.05em}
.sub,.muted,.intro p,footer{color:var(--muted)}.intro p{margin-top:7px}
.tabs{align-items:stretch;flex-wrap:nowrap;overflow-x:auto;gap:9px;padding:4px 4px 9px;margin:0 -4px 6px}
.tabs button{display:flex;align-items:center;justify-content:center;gap:12px;flex:1 0 auto;max-width:470px;
font-size:16px;text-align:left;padding:13px 19px;background:white;border-radius:11px}
.tabs button[aria-selected=true]{background:var(--teal);border-color:var(--teal);color:white}
.tabs .code{color:inherit;border-right:1px solid currentColor;padding-right:12px;opacity:.87}
.code{font-size:13px;color:var(--muted);font-weight:600;letter-spacing:0}
.theme{min-width:0;display:grid;grid-template-columns:minmax(0,1fr);gap:16px;margin-bottom:18px}
.paper,.roster,.method{border:1px solid var(--line);background:white;border-radius:var(--radius);padding:24px 26px;min-width:0}
.lead{display:grid;grid-template-columns:minmax(0,1fr) minmax(330px,32%);gap:30px;align-items:start}
.eyebrow,.count{font-size:14px;color:var(--teal);font-weight:bold}
h2{font-size:clamp(21px,2.4vw,28px);line-height:1.4;letter-spacing:-.045em;margin:6px 0 8px}
h3{font-size:20px;line-height:1.4;letter-spacing:-.04em}h4{font-size:16px}
.headline{font-weight:650;font-size:17px;color:var(--teal)}
.lead ul{margin-top:12px;font-size:14px;color:var(--muted)}
.totals{background:#f1f8f7;border-radius:11px;padding:19px 10px}
.metrics{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));text-align:center;align-items:stretch}
.metrics div{padding-inline:3px}.metrics div+div{border-left:1px solid #c6deda}
.metrics dt{font-size:13px;color:#3e615e}.metrics dd{font-size:30px;font-weight:bold;letter-spacing:-.035em;line-height:1.4}
.metrics div:last-child dd{color:var(--teal)}.totals p{font-size:13px;margin:10px 8px 0;padding-top:10px;border-top:1px solid #c6deda}
.sub{font-size:14px;margin-top:7px}
.tools{padding:17px 0 0}.search{flex:1 1 290px;min-width:0}
.search input,select{width:100%}.tools label:not(.search){flex:0 1 190px;min-width:0}
input::placeholder{color:#657987}.reset{color:var(--muted);background:#f7fafb}
.scroll{margin-top:16px;border:1px solid var(--line);border-radius:10px;max-height:72vh;overflow:auto;
scrollbar-color:#91aab6 #ecf1f3;scrollbar-gutter:stable}
table{width:100%;min-width:940px;font-size:14px;border-spacing:0;table-layout:fixed;text-align:left}
th,td{padding:14px 15px;vertical-align:top;white-space:pre-line}
thead th{position:sticky;top:0;z-index:2;color:#3e5867;background:#eaf0f3;border-bottom:1px solid #c9d8df;font-size:13px}
thead th:first-child{width:19%;left:0;z-index:3}thead th:nth-child(2){width:16%}
thead th:nth-last-child(2){width:19%}thead th:last-child{width:15%}
tbody tr{background:white}tbody tr:nth-child(even){background:#f8fafb}tbody tr:hover{background:#edf8f6}
tbody tr+tr>*{border-top:1px solid #e1e9ec}
tbody th{position:sticky;left:0;z-index:1;background:inherit;border-right:1px solid #dfE9ec;font-weight:normal}
th strong{font-size:15px}small{display:block;color:var(--muted);font-size:13px;line-height:1.5;margin-top:4px}
.number{letter-spacing:0}.badges{gap:5px}.badges:not(:empty){margin-top:7px}
.chip{display:inline-block;font-size:12px;font-weight:650;background:#edf2f5;color:#3f5969;border-radius:6px;padding:3px 7px}
.accent{color:var(--teal);background:var(--wash)}.amber,.warn{color:var(--amber)}.amber{background:#fff1dc}
.empty{text-align:center;padding:26px 8px;color:var(--muted)}
.sources{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,2fr);gap:22px;margin-top:16px}
.sources>:only-child{grid-column:1/-1}.refs{margin-top:8px}
.timeline{padding:0;list-style:none;font-size:14px}
.timeline li{position:relative;display:grid;grid-template-columns:108px 1fr;gap:8px;padding:0 0 17px 22px;margin:0}
.timeline li:last-child{padding-bottom:0}
.timeline li:before{content:"";position:absolute;top:7px;left:1px;width:8px;height:8px;border-radius:50%;background:var(--teal)}
.timeline li:not(:last-child):after{content:"";position:absolute;top:17px;bottom:-5px;left:4px;width:2px;background:#d7e8e5}
.timeline p{margin-top:4px;color:var(--muted)}time{color:var(--teal);font-weight:600}
.group{border-top:1px solid var(--line);margin-top:15px;padding-top:13px}.group .chip{margin-left:6px}
.group summary small{padding-left:16px;font-weight:normal}.group .code{margin-inline:3px}
.peers{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,440px),1fr));gap:13px;margin-top:17px}
.peer .bar{font-size:14px}
.peer{border:1px solid var(--line);border-radius:10px;padding:16px 18px;min-width:0}
.peer-body{display:flex;align-items:baseline;gap:10px;margin-top:9px;font-size:14px}
.peer-body b{white-space:nowrap;color:var(--teal)}
summary{color:var(--teal);font-weight:bold}.peer details{margin-top:8px;font-size:14px}
details p,.method ol,.method ul{margin-top:10px}.method{font-size:14px}.method h4{margin-top:15px}
footer{padding:20px 0 34px;font-size:13px}
@media(max-width:980px){
 .lead,.sources{grid-template-columns:1fr;gap:18px}.totals{padding:14px}
 .tools label:not(.search){flex:1 1 155px}.paper,.roster,.method{padding:19px}
}
@media(max-width:720px){
 .wrap{width:calc(100% - 28px)}.intro{padding:20px 0 14px}.intro p{font-size:14px}
 .mast{gap:3px;padding:10px 0}.actions{width:100%;justify-content:space-between}.actions button{padding:4px 10px;min-height:34px}
 .brand{font-size:18px}.paper,.roster,.method{padding:16px}
 .theme{gap:12px}
 .ready .tabs.interactive:not([hidden]){display:grid!important;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
 .tabs button{display:grid;align-content:start;justify-content:stretch;min-width:0;max-width:none;width:100%;
 gap:4px;font-size:14px;padding:10px;line-height:1.42;white-space:normal;overflow-wrap:anywhere}
 .tabs button:only-child{grid-column:1/-1}.tabs .code{border:0;padding:0;font-size:12px}
 .metrics dt{font-size:12px}.metrics dd{font-size:24px}.totals{padding:13px 5px}
 .headline{font-size:16px}.tools{display:grid;gap:8px}.ready .tools.interactive{display:grid!important;grid-template-columns:1fr 1fr}
 .search{grid-column:1/3}.tools .reset{grid-column:1/3;min-height:36px}
 .tools input,.tools select{font-size:16px;padding:7px}.scroll{overflow:visible;max-height:none;border:0}
 table,tbody,tr,td,tbody th{display:block;width:100%;min-width:0;position:static}
 thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
 tbody tr,tbody tr:nth-child(even){border:1px solid var(--line);border-radius:10px;background:white}
 tbody tr+tr{margin-top:12px}tbody th{background:#eff6f6!important;border-radius:10px 10px 0 0;border-right:0}
 th,td{padding:11px 13px}tbody tr+tr>th{border-top:0}td{border-top:1px solid #e1e9ec}
 td:before{display:block;content:attr(data-label);font-weight:bold;font-size:12px;color:var(--teal);margin-bottom:3px}
 th small{display:inline-block;margin:0 6px 0 0}th strong{display:block;font-size:16px}
 .timeline li{grid-template-columns:1fr;gap:2px}.peer{padding:14px}
}
@media print{
 @page{size:A4 landscape;margin:12mm}
 body{background:white;font-size:10pt}.wrap{width:100%}
 .ready .interactive:not([hidden]),.ready .tabs.interactive:not([hidden]),.ready .tools.interactive{display:none!important}
 .intro{padding:12px 0}.theme,.peers,.lead,.sources{display:block}.paper,.roster,.method,.peer{padding:10px;margin-top:10px}
 .totals{margin-top:10px}.metrics dd{font-size:16pt}.scroll{overflow:visible;max-height:none;border:none}
 table{display:table;min-width:0;font-size:9pt}thead{position:static;clip-path:none;display:table-header-group}
 tbody{display:table-row-group}tr{display:table-row}td,th,tbody th,thead th{display:table-cell;position:static;padding:6px;width:auto}
 td:before{display:none}tr,.peer,.timeline li,.metrics{break-inside:avoid}h2,h3,h4{break-after:avoid}
 th strong,small{font-size:9pt}a{color:inherit}summary{list-style:none}
}
"""

_SCRIPT = r"""
(() => {
  const all = (selector, root=document) => Array.from(root.querySelectorAll(selector));
  const tabs = all('[role=tab]');
  const panels = all('[role=tabpanel]');
  function activate(index, move) {
    tabs.forEach((tab,i) => {
      tab.setAttribute('aria-selected',String(index===i));
      tab.tabIndex = index===i ? 0 : -1;
      panels[i].hidden = index!==i;
    });
    if (move) {
      tabs[index].focus({preventScroll:true});
      tabs[index].scrollIntoView({block:'nearest',inline:'nearest'});
    }
  }
  tabs.forEach((tab,i) => {
    tab.addEventListener('click', () => activate(i,true));
    tab.addEventListener('keydown', event => {
      const targets = {ArrowRight:(i+1)%tabs.length,ArrowLeft:(i-1+tabs.length)%tabs.length,
                       Home:0,End:tabs.length-1};
      if (!Object.hasOwn(targets,event.key)) return;
      event.preventDefault();
      activate(targets[event.key],true);
    });
  });
  const fold = text => text.normalize('NFKC').toLocaleLowerCase('ko').replace(/\s+/g,'');
  all('.roster').forEach(panel => {
    const query = panel.querySelector('input');
    const stage = panel.querySelector('.stage');
    const group = panel.querySelector('.membership');
    const scroll = panel.querySelector('.scroll');
    const rows = all('tbody tr',panel);
    const haystack = rows.map(row=>fold(row.textContent));
    function filter() {
      const term = fold(query.value);
      let count = 0;
      rows.forEach((row,i) => {
        row.hidden = Boolean((stage.value && stage.value!==row.dataset.stage)
          || (group.value && row.dataset[group.value]!=='1') || !haystack[i].includes(term));
        if (!row.hidden) count++;
      });
      panel.querySelector('.count').textContent = '표시 '+count+'개 / 전체 '+rows.length+'개';
      panel.querySelector('.empty').hidden = count!==0;
      scroll.hidden = count===0;
      scroll.scrollTop = scroll.scrollLeft = 0;
    }
    query.addEventListener('input',filter);
    stage.addEventListener('change',filter);
    group.addEventListener('change',filter);
    panel.querySelector('.reset').addEventListener('click', () => {
      query.value = stage.value = group.value = '';
      filter();
      query.focus();
    });
    filter();
  });
  if (tabs.length) activate(0,false);
  document.querySelector('#print').addEventListener('click', () => window.print());
  document.documentElement.classList.add('ready');
})();
"""


def _hash(text):
    return b64encode(sha256(text.encode("utf-8")).digest()).decode("ascii")


def render(doc: dict) -> str:
    """Render data as escaped text. All executable content is constant and hash-pinned."""
    cases = list(doc.get("cases", {}).items())
    tabs = "".join(f'<button type="button" role="tab" id="tab-{i}" aria-controls="theme-{i}" '
                   f'aria-selected="{str(i == 0).lower()}"><span class="code">{_e(code)}</span>'
                   f'{_e(case.get("title"))}</button>' for i, (code, case) in enumerate(cases))
    sections = "".join(_case(code, case, i) for i, (code, case) in enumerate(cases))
    if not sections:
        sections = '<p class="paper empty">확인할 수 있는 테마가 없습니다.</p>'
    method = _list(doc.get("steps"), "ol")
    if doc.get("new_files"):
        method += '<h4>추가로 확인한 자료</h4>' + _list(doc["new_files"])
    if doc.get("audit"):
        method += f'<p>자료 검증　{_e(doc["audit"])}</p>'
    if method:
        method = f'<details class="method"><summary>재구성 방법과 자료 확인 내역</summary>{method}</details>'
    policy = (f"default-src 'none'; base-uri 'none'; form-action 'none'; "
              f"script-src 'sha256-{_hash(_SCRIPT)}'; style-src 'sha256-{_hash(_STYLE)}'")
    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer"><meta name="robots" content="noindex,nofollow">
<title>테마별 후보 발굴 기록 · Tuna Farm</title><style>{_STYLE}</style></head>
<body>
<header><div class="wrap bar mast">
  <div class="brand"><span class="mark" aria-hidden="true"><i></i><i></i><i></i></span>Tuna Farm
    <span class="label">신상품 개발 · 팀 연구용</span></div>
  <div class="actions">작성 {_stamp(doc.get("generated_at"))}
    <button type="button" class="interactive" id="print">현재 화면 인쇄</button></div>
</div></header>
<main class="wrap">
  <div class="intro"><h1>테마별 후보 발굴 기록</h1>
    <p>발굴 당시의 기록과 이후에 확보한 근거를 구분해 사후 재구성했습니다.</p></div>
  <div class="tabs interactive" role="tablist" aria-label="테마 선택">{tabs}</div>
  {sections}{method}
</main>
<footer class="wrap">팀 내부 검토용 · 원문 링크는 선택할 때만 외부 사이트에서 열립니다.</footer>
<script>{_SCRIPT}</script></body></html>"""
