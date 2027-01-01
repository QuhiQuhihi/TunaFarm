"""One projection for the FINOS comparison and its raw rows. Never include account or journal fields."""

from math import isfinite

from .display_names import display_name
from .history_render import _agent_notice, _details, _e, _line, _page

_STYLE = """<style>
.tf .pair{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(200px,100%),1fr));gap:14px;margin:16px 0}
.tf .pair h2{font-size:16px;margin-bottom:3px}
.tf .total{font-size:28px;font-weight:650;letter-spacing:-.8px;line-height:1.3}
.tf .pair .bar{height:10px;margin-bottom:10px}
.tf .pair .key{margin:14px 0 2px}
.tf .pair .rule>span{min-width:0}
.tf .pair .rule small{display:block;font-size:11px}
.tf .caption a{color:var(--blue)}
.tf .test{line-height:1.7;margin:8px 0}
.tf .test b{color:var(--accent);margin-right:10px}
@media(max-width:520px){.tf .pair{gap:8px}.tf .pair .panel{padding:10px}
.tf .pair .total{font-size:21px}.tf .pair h2{font-size:14px}.tf .pair .rule{font-size:12px}}
</style>"""


def project(fund):
    """Report the top three entries exactly as disclosed, without reweighting or issuer aggregation."""
    basket = fund["basket"]
    top = sorted(basket, key=lambda r: r["weight"], reverse=True)[:3]
    source = next((s["url"] for s in fund["sources"] if s["role"] == "basket"
                   and s.get("url", "").startswith("https://papi.aceetf.co.kr/api/funds/")), "")
    row = {"상품명": fund["fund_name"], "종목코드": fund["fund_id"], "기준일": fund["snapshot_date"],
           "운용 방식": "패시브" if fund["strategy"] == "passive" else "액티브",
           "비교지수": fund["benchmark_name"], "자료": "설정 바스켓 공시 · 실보유 및 지수 비중과 구분",
           "항목 수": len(basket), "공시 합계(%)": round(fund["basket_weight_total"] * 100, 6),
           "상위 3개 합계(%)": round(sum(r["weight"] for r in top) * 100, 6) if len(top) == 3 else None,
           "출처": source, "갱신 실패": bool(fund["stale"])}
    for i, item in enumerate(top, 1):
        row[f"{i}위"] = display_name(item["name"], item["security_id"])
        row[f"{i}위 코드"] = item["security_id"]
        row[f"{i}위 비중(%)"] = round(item["weight"] * 100, 6)
    return row


def _product(row, color):
    total = top_three(row)
    out = (f'<article class="panel"><h2>{_e(row["상품명"])}</h2><small>{_e(row["종목코드"])} · '
           f'{_e(row["운용 방식"])} · {_e(row["기준일"])}</small><div class="flex key"><b>상위 3개 합계</b>')
    if total is None:
        reason = "항목 부족" if row["항목 수"] < 3 else "합계 미확인"
        out += f'<b class="warn">{reason}</b></div>'
    else:
        out += (f'<strong class="total {color}">{total:.2f}%</strong></div>'
                f'<div class="bar {color}"><i style="width:{max(0, min(100, total))}%"></i></div>')
    for i in range(1, min(3, row["항목 수"]) + 1):
        label = _e(row[f"{i}위"])
        code = _e(row[f"{i}위 코드"])
        out += _line(f'{label}<small>{code}</small>', f'{row[f"{i}위 비중(%)"]:.2f}%')
    out += f'<p class="caption">{row["항목 수"]}개 항목 · 공시 합계 {row["공시 합계(%)"]:.2f}%'
    if row["출처"]:
        out += f' · <a href="{_e(row["출처"])}" target="_blank" rel="noopener noreferrer">ACE 공시 ↗</a>'
    return out + "</p></article>"


def top_three(row):
    count = row.get("항목 수")
    total = row.get("상위 3개 합계(%)")
    if count is not None and (type(count) is not int or count < 3):
        return None
    return total if type(total) in (float, int) and isfinite(total) else None


def difference(rows, *, html=False):
    if warning := comparison_warning(rows):
        return warning
    if len(rows) == 1:
        return "두 상품을 비교하려면 다른 ETF를 선택하세요."
    a, b = rows
    diff = round(a["상위 3개 합계(%)"] - b["상위 3개 합계(%)"], 2)
    if diff == 0:
        return "표시한 소수점 둘째 자리까지 두 상품의 비중 합계가 같습니다."
    name = a["상품명"]
    gap = f'{abs(diff):.2f}%p {"높습니다" if diff > 0 else "낮습니다"}.'
    if html:
        name, gap = _e(name), f"<b>{gap}</b>"
    return f"{name}의 상위 3개 항목 비중 합계가 비교 상품보다 {gap}"


def comparison_warning(rows):
    """The screen and the Agent must agree before either presents a difference."""
    if len(rows) not in (1, 2) or any(not row.get("기준일") for row in rows):
        return "공시 기준일을 확인할 수 없어 비중 비교를 보류합니다."
    if any(r["갱신 실패"] for r in rows):
        return "공시 갱신에 실패해 이전 자료를 표시합니다. 비중 비교를 보류합니다."
    if len(rows) == 2:
        if rows[0]["기준일"] != rows[1]["기준일"]:
            return "두 상품의 공시 기준일이 달라 비중 비교를 보류합니다."
        if any(type(r.get("항목 수")) is int and r["항목 수"] < 3 for r in rows):
            return "공시 항목이 3개 미만인 상품이 있어 비중 비교를 보류합니다."
        if any(top_three(r) is None for r in rows):
            return "상위 3개 항목의 비중 합계를 확인할 수 없어 비교를 보류합니다."
    return ""


def render(rows, theme, *, agent=False):
    warning = comparison_warning(rows)
    out = (_STYLE + '<header class="titleline"><div><div class="kicker">ACE ETF 간 비교</div>'
           f'<h1>설정 바스켓 상위 3개 비중</h1></div></header>{_agent_notice(agent)}')
    out += f'<div class="notice{" alert" if warning else ""}">{warning or difference(rows, html=True)}</div>'
    out += '<div class="pair">' + "".join(_product(r, c) for r, c in zip(rows, ("accent", "blue"))) + "</div>"
    out += ('<p class="caption">공시 비중에는 현금이나 파생상품이 포함될 수 있습니다. '
            '실제 보유 비중과 기업별 위험 집중도는 별도로 확인해야 합니다.</p>')
    benchmarks = "".join(f'<p><b>{_e(r["상품명"])}</b> · {_e(r["비교지수"])}</p>' for r in rows)
    out += _details("비교 기준과 지수", benchmarks +
                    '<p>공시 비중을 그대로 더했습니다. 자동 비교에서는 같은 운용 방식의 다른 ETF를 우선합니다.</p>')
    tests = {
        "패시브": "같은 종목군에서 기업별 상한만 낮추면 집중도가 줄어들까? 회전율과 비용도 함께 비교해 보세요.",
        "액티브": "기업 선별이 초과수익으로 이어졌을까? 당시 보유 비중을 비교지수와 대조하고 업종 효과를 분리해 보세요.",
    }
    out += _details("다음에 검증할 가설", "".join(
        f'<p class="test"><b>{style}</b>{text}</p>' for style, text in tests.items()
        if any(r["운용 방식"] == style for r in rows)))
    return _page(out, theme)
