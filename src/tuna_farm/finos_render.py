"""Offline, script-free FINOS views of Tuna Farm's Workspace projections."""

from datetime import datetime
from html import escape
from math import isfinite

_STYLE = """<style>
.tuna-farm-finos{--bg:#101722;--panel:#17212e;--rule:#2b3849;--ink:#edf2f9;--dim:#a6b7cb;
--mint:#58e1c4;--gold:#f5c670;--up:#ff9092;--down:#80baff;
background:var(--bg);color:var(--ink);font:13px/1.45 system-ui,'Malgun Gothic',sans-serif;
font-variant-numeric:tabular-nums;overflow-wrap:anywhere;box-sizing:border-box;
padding:10px 14px;overflow:auto;height:100vh;scrollbar-color:var(--rule) var(--bg)}
.tuna-farm-finos.light{--bg:#fff;--panel:#f4f7fa;--ink:#152334;--dim:#556579;--rule:#dce4ed;
--mint:#007865;--gold:#9c6002;--up:#c52d3a;--down:#125ec2}
.tuna-farm-finos header,.tuna-farm-finos footer{display:flex;align-items:center;justify-content:space-between;
flex-wrap:wrap;gap:4px 12px;color:var(--dim);font-size:12px;margin:0 0 8px}
.tuna-farm-finos b,.tuna-farm-finos .mint{color:var(--mint)}.tuna-farm-finos .gold{color:var(--gold)}
.tuna-farm-finos h3{font-size:17px;margin:2px 0;font-weight:650}
.tuna-farm-finos table{border-spacing:0;width:100%;white-space:nowrap;text-align:left}
.tuna-farm-finos th,.tuna-farm-finos td{padding:8px 10px;border-bottom:1px solid var(--rule)}
.tuna-farm-finos th{position:sticky;top:-10px;background:var(--panel);color:var(--dim);font-size:12px;z-index:2}
.tuna-farm-finos td:first-child{position:sticky;left:-14px;background:var(--bg);font-weight:600}
.tuna-farm-finos th:first-child{left:-14px;z-index:3}
.tuna-farm-finos tbody tr:hover,.tuna-farm-finos tbody tr:hover td:first-child{background:var(--panel)}
.tuna-farm-finos .num{text-align:right}.tuna-farm-finos .up{color:var(--up)}.tuna-farm-finos .down{color:var(--down)}
.tuna-farm-finos .wrap{min-width:220px;max-width:360px;white-space:pre-wrap}
.tuna-farm-finos small,.tuna-farm-finos summary,.tuna-farm-finos .muted{color:var(--dim);font-size:12px}
.tuna-farm-finos summary{cursor:pointer;padding:6px 0}.tuna-farm-finos summary:hover{color:var(--mint)}
.tuna-farm-finos .grid{display:grid;gap:6px;grid-template-columns:repeat(auto-fit,minmax(min(146px,100%),1fr));margin:8px 0}
.tuna-farm-finos .tile,.tuna-farm-finos article,.tuna-farm-finos .empty{background:var(--panel);padding:10px 12px;border-radius:5px}
.tuna-farm-finos article{margin:12px 0;border-left:3px solid var(--mint)}
.tuna-farm-finos .note{white-space:pre-wrap;margin:3px 0 10px}
.tuna-farm-finos article .grid{grid-template-columns:repeat(auto-fit,minmax(min(220px,100%),1fr));gap:12px}
.tuna-farm-finos .empty{padding:32px 16px;text-align:center}
.tuna-farm-finos .bar{display:block;height:3px;background:currentColor;margin-top:4px;border-radius:2px}
.tuna-farm-finos svg{display:block;width:100%;height:clamp(110px,48vh,280px);margin:8px 0}
</style>"""


def _e(value):
    return "—" if value is None or value == "" else escape(str(value))


def _numeric(value):
    return type(value) in (int, float) and isfinite(value)


def _stamp(value):
    try:
        time = datetime.fromisoformat(value)
        return time.strftime("%Y-%m-%d %H:%M:%S") + " UTC" + time.strftime("%:z")
    except (TypeError, ValueError):
        return _e(value)


def _summary(rows):
    title, *rest = rows
    body = f'<h3>{_e(title["value"])}</h3><small>{_e(title["detail"])}</small>'
    tiles = []
    for row in rest:
        label, value, detail = (_e(row[k]) for k in ("metric", "value", "detail"))
        if label in {"판단 보류", "검토 필요"}:
            body += f'<div class="gold">{label} · {value} &nbsp; {detail}</div>'
        else:
            tiles.append(f'<div class="tile" title="{detail}"><small>{label}</small><h3>{value}</h3></div>')
    body += '<div class="grid">' + "".join(tiles) + '</div>'
    body += f'<details><summary>근거와 산출 기준 · {_e(title["run_id"])}</summary>'
    for row in rows:
        body += (f'<div><b>{_e(row["metric"])}</b> · {_e(row["detail"])} '
                 f'<small>{_e(row["source_refs"])}</small></div>')
    return body + '</details>'


def _journal(rows, columns):
    labels = {c["field"]: _e(c["headerName"]) for c in columns}

    def field(row, key):
        return f'<div><small>{labels[key]}</small><div class="note">{_e(row.get(key))}</div></div>'

    cards = []
    for row in rows:
        content = "".join(field(row, k) for k in ("hypothesis", "counterargument", "next_check"))
        refs = "".join(field(row, k) for k in ("source_refs", "trading_r1", "case_id", "fund_id", "id"))
        cards.append(
            f'<article><header><b>{_e(row.get("owner"))} · {_e(row.get("origin"))}</b>'
            f'<span>기록 · {_stamp(row.get("recorded_at"))}</span></header>{field(row, "finding")}'
            f'<div class="grid">{content}</div><div class="gold">{_e(row.get("review"))}</div>'
            f'<small>분석 기준 · {_stamp(row.get("as_of"))}</small>'
            f'<details><summary>근거 및 기록 ID · {_e(row.get("run_id"))}</summary>{refs}</details></article>')
    return "".join(cards)


def _chart(rows):
    series = [(label, color, [r.get(field) for r in rows]) for field, label, color in (
        ("fund_pct", "NAV", "mint"), ("benchmark_pct", "비교지수", "gold"))]
    values = [v for _, _, points in series for v in points]
    if len(rows) < 2 or not all(map(_numeric, values)):
        return ""
    low, high = min(0, min(values)), max(0, max(values))
    if high == low:
        high, low = 1, -1

    def y(value):
        return 6 + 148 * (high - value) / (high - low)

    legend, lines = "", ""
    for label, color, points in series:
        legend += f'<strong class="{color}">{label} &nbsp; {points[-1]:+.3f}%</strong>'
        coords = " ".join(f"{600*i/(len(rows)-1):.2f},{y(v):.2f}" for i, v in enumerate(points))
        dash = 'stroke-dasharray="6 4"' if color == "gold" else ""
        lines += (f'<polyline points="{coords}" fill="none" stroke="var(--{color})" '
                  f'stroke-width="2" vector-effect="non-scaling-stroke" {dash}/>')
    grid = "".join(f'<path d="M0 {i}H600" stroke="var(--rule)"/>' for i in (6, 43, 80, 117, 154))
    return (f'<header>{legend}</header><small>{high:+.3f}%</small>'
            '<svg viewBox="0 0 600 160" preserveAspectRatio="none" role="img" aria-label="평가 시점별 누적수익률">'
            f'{grid}<path d="M0 {y(0):.2f}H600" stroke="var(--dim)"/>{lines}</svg>'
            f'<small>{low:+.3f}%</small><footer><span>{_e(rows[0]["at"])}</span>'
            f'<span>{_e(rows[-1]["at"])}</span></footer>')


_BARS = {"sectors": ("fund_pct", "benchmark_pct"), "holdings": ("fund_pct",),
         "attribution": ("contribution_bps",), "rebalance": ("change_pp",),
         "market": ("current_days", "stress_days"), "execution": ("coverage_pct",),
         "etf": ("premium_bps",)}
_SIGNED = {"active_pp", "gap_pp", "change_pp", "return_pct", "contribution_bps", "premium_bps",
           "estimated_flow", "price_pct", "spread_change_bps", "volatility_pp", "daily_pct",
           "auction_pct", "cost_variance_nav_bps"}


def _table(slug, rows, columns):
    columns = [col for col in columns if any(row.get(col["field"]) is not None for row in rows)]
    bars = _BARS.get(slug, ())
    scale = max((abs(r[k]) for r in rows for k in bars if _numeric(r.get(k))), default=0)
    if slug == "execution":
        scale = 100
    cells = ["<table><thead><tr>"]
    for col in columns:
        align = "num" if col["cellDataType"] == "number" else ""
        cells.append(f'<th class="{align}">{_e(col["headerName"])}</th>')
    cells.append("</tr></thead><tbody>")
    for row in rows:
        cells.append("<tr>")
        for col in columns:
            key = col["field"]
            value = row.get(key)
            if col["cellDataType"] != "number":
                cls = "wrap" if key == "rationale" else ""
                cells.append(f'<td class="{cls}">{_e(value)}</td>')
                continue
            if not _numeric(value):
                cells.append('<td class="num muted">—</td>')
                continue
            signed = key in _SIGNED and value != 0
            color = ("up" if value > 0 else "down") if signed else ""
            decimals = 3 if key.endswith(("_pct", "_bps", "_pp", "_days")) or value % 1 else 0
            text = f"{value:+,.{decimals}f}" if signed else f"{value:,.{decimals}f}"
            if key in bars and scale:
                tone = color or ("gold" if key in ("stress_days", "benchmark_pct") else "mint")
                text += f'<i class="bar {tone}" style="width:{100*abs(value)/scale:.2f}%"></i>'
            cells.append(f'<td class="num {color}">{text}</td>')
        cells.append("</tr>")
    return "".join(cells) + "</tbody></table>"


def render_widget(slug, rows, context, columns, theme="dark") -> str:
    """Return a self-contained fragment for the Workspace HTML iframe."""
    mode = "light" if theme == "light" else "dark"
    kind = {"synthetic": "합성 예시", "historical": "과거 자료", "live": "운용 자료"}.get(context.get("data_kind"), "")
    stamp = "매니저 분석 기록" if slug == "journal" else _stamp(context.get("as_of"))
    head = (f'<header><b>{_e(context.get("fund_id"))} · {kind}</b>'
            f'<span>{stamp}</span></header>')
    if not rows:
        message = ("<h3>표시할 분석 기록이 없습니다.</h3>위젯에서 <b>분석 기록 추가</b>를 눌러 "
                   "선택한 ETF의 실행 ID와 근거를 지정하세요. 관찰, 가설, 다른 설명, 다음 확인 사항을 작성하고 "
                   "<b>초안 저장</b>을 누르면 검토 대기 기록으로 남습니다."
                   if slug == "journal" else "이 실행에서 표시할 자료가 없습니다. 운용 점검에서 검토 항목을 확인하세요.")
        body = f'<div class="empty">{message}</div>'
    elif slug == "summary":
        body = '<span class="gold">검토 대기</span>' + _summary(rows)
    elif slug == "journal":
        body = _journal(rows, columns)
    else:
        chart = _chart(rows) if slug == "performance" else ""
        body = _table(slug, rows, columns)
        if chart:
            body = chart + f'<details><summary>평가 시점별 수익률 · {len(rows)}건</summary>{body}</details>'
    return f'{_STYLE}<section class="tuna-farm-finos {mode}" lang="ko">{head}{body}</section>'
