"use strict";
const { items, token } = JSON.parse(document.getElementById("data").textContent);
const $ = (id) => document.getElementById(id);
const esc = (v) =>
  String(v ?? "—").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
const menus = [
  ["운용 개요", "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z"],
  ["포트폴리오", "M10 3a9 9 0 1 0 11 11H10z M14 2v8h8a9 9 0 0 0-8-8Z"],
  ["성과 기여도", "M3 4v16h18 M6 14l5-6 4 3 6-7 M17 4h4v4"],
  ["ETF 거래", "M3 12h4l3-9 4 18 3-9h4"],
  ["리밸런싱", "M4 7h16l-4-4 M20 17H4l4 4 M4 7l4 4 M20 17l-4-4"],
  ["운용 기록", "M5 3h14v18H5z M9 8h6 M9 12h6 M9 16h3"],
];
function icon(d, w = 18) {
  return `<svg width="${w}" height="${w}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${d}"/></svg>`;
}
const num = (x, n = 2, plus = false) =>
  Number.isFinite(x)
    ? (plus && x > 0 ? "+" : "") +
      x.toLocaleString("ko-KR", { minimumFractionDigits: n, maximumFractionDigits: n })
    : "—";
const pct = (x, plus = false, unit = "%") => (x == null ? "—" : num(x * 100, 2, plus) + unit);
const bp = (x, signed = false) => (x == null ? "—" : num(x, 2, signed) + " bp");
const mark = (x, v) => `<span class="${x > 0 ? "pos" : x < 0 ? "neg" : ""}">${v}</span>`;
const dt = (v) => (v ? esc(v.slice(0, 10)).replaceAll("-", ".") : "—");
const money = (v) =>
  v == null
    ? "—"
    : ctx.currency === "KRW" && Math.abs(v) >= 1e8
      ? num(v / 1e8, 2) + "억 원"
      : num(v, ctx.currency === "KRW" ? 0 : 2) + " " + esc(ctx.currency);
const foot = (t) => `<div class="hint">${t}</div>`;
const none = (t) => `<div class="empty">${t}</div>`;
const link = (i, text = "자세히 보기") => `<button class="quiet" data-go="${i}">${text} ↗</button>`;
const panel = (name, body, extra = "") =>
  `<article class="panel"><div class="panelhead"><h2>${name}</h2>${extra}</div>${body}</article>`;
const metrics = (...rows) =>
  `<div class="metrics">${rows.map(([k, v, h]) => `<div class="metric"><div class="title">${k}</div><strong>${v}</strong><small>${h || ""}</small></div>`).join("")}</div>`;
const lines = (rows) => rows.map(([k, v]) => `<div class="line"><span>${k}</span><b>${v}</b></div>`).join("");
const table = (heads, rows) =>
  `<div class="tablewrap"><table><thead><tr>${heads.map((h) => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.map((row) => `<tr>${row.map((v) => `<td>${v}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
const segment = (type, pairs, value) =>
  `<div class="segment">${pairs.map(([v, k]) => `<button data-${type}="${v}" class="${value === v ? "on" : ""}">${k}</button>`).join("")}</div>`;
let tab = 0,
  selected = 0,
  chartSize = 0,
  tilts = false,
  item,
  r,
  ctx,
  p,
  t,
  etf,
  active,
  last,
  attr,
  timer;
function toast(text) {
  $("toast").textContent = text;
  $("toast").hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => ($("toast").hidden = true), 5500);
}
function selectFund() {
  item = items[selected];
  r = item.result;
  ctx = r.context;
  p = r.portfolio;
  t = r.tracking;
  attr = r.attribution;
  etf = r.etf?.rows || [];
  last = etf.at(-1);
  active = ctx.strategy === "active";
  $("fund").innerHTML = items
    .map(({ result: q }, i) => {
      const c = q.context,
        title = c.fund_name || c.fund_id;
      const repeated = items.some(
        (it, j) => i !== j && (it.result.context.fund_name || it.result.context.fund_id) === title,
      );
      return `<option value="${i}">${esc(title)}${repeated ? " · " + esc(q.run_id) : ""}</option>`;
    })
    .join("");
  $("fund").value = selected;
  const width = document.createElement("canvas").getContext("2d");
  width.font = '750 27px "Segoe UI","Malgun Gothic",sans-serif';
  $("fund").style.width = Math.ceil(width.measureText($("fund").selectedOptions[0].text).width + 26) + "px";
  $("strategy").textContent = active ? "액티브" : "패시브";
  $("strategy").className = "pill" + (active ? " active" : "");
  $("detail").innerHTML = [ctx.fund_id, ctx.benchmark_id, ctx.currency].map(esc).join("<span>·</span>");
  $("status").textContent =
    { synthetic: "합성 예시", historical: "과거 자료", live: "운용 자료" }[ctx.data_kind] + " · 검토 대기";
  $("date").textContent = ctx.as_of.replace("T", " ").replace(/:00(?=[+-]|Z)/, " ") + " 기준";
  $("foot").textContent =
    ctx.mandate + "　·　환헤지 " + ctx.hedge_policy + "　·　" + r.run_id + "　·　검토 담당 " + ctx.reviewer;
  const errors = Object.entries(r.checks_failed),
    warnings = r.warnings;
  const residual = "Reported and modeled returns differ. Residual causes require independent evidence.";
  const notices = warnings.filter((w) => w !== residual);
  $("alerts").innerHTML =
    errors.length + notices.length
      ? `<details class="${errors.length ? "failed" : ""}" ${errors.length ? "open" : ""}><summary>검증 실패 ${errors.length}건 · 주의 ${notices.length}건</summary>${errors.map(([k, v]) => `<p>${esc(k)} 판단 보류 · ${esc(v)}</p>`).join("")}${notices.map((w) => `<p>${esc(w)}</p>`).join("")}</details>`
      : "";
  chartSize = 0;
  tilts = false;
  draw();
}
function chartPanel() {
  if (!t) return panel("누적 수익률", none("같은 기간의 NAV와 지수 수익률이 필요합니다."));
  const unit = t.frequency === "daily" ? "일" : "구간";
  const options = [
    [0, "전체"],
    [20, "20" + unit],
    [5, "5" + unit],
  ].filter(([n]) => n < t.count);
  return panel(
    "누적 수익률",
    '<div class="legend" id="legend"></div><div class="chart" id="chart"></div>',
    segment("range", options, chartSize),
  );
}
function drawChart() {
  const el = $("chart");
  if (!el || !t) return;
  const data = t.series.slice(chartSize ? -chartSize - 1 : 0);
  const base = data[0];
  if (base.fund === -1 || base.benchmark === -1) {
    el.innerHTML = none("시작 기준가가 0이라 수익률을 계산할 수 없습니다.");
    return;
  }
  const points = data.map((d) => ({
    at: d.at,
    f: (d.fund - base.fund) / (1 + base.fund),
    b: (d.benchmark - base.benchmark) / (1 + base.benchmark),
  }));
  const end = points.at(-1);
  $("legend").innerHTML =
    `<span><i class="dot"></i>펀드 NAV <b>${pct(end.f, true)}</b></span><span><i class="dot bench"></i>${esc(ctx.benchmark_id)} <b>${pct(end.b, true)}</b></span>`;
  const w = el.clientWidth,
    h = 234,
    left = 55,
    right = w - 8,
    top = 14,
    bottom = h - 27;
  let low = 0,
    high = 0;
  for (const a of points) {
    low = Math.min(low, a.f, a.b);
    high = Math.max(high, a.f, a.b);
  }
  const unit = Math.pow(10, Math.floor(Math.log10((high - low || 0.01) / 4)));
  const step = [1, 2, 5, 10].map((x) => x * unit).find((x) => x >= (high - low) / 4) || unit * 10;
  const lo = Math.floor(low / step) * step,
    hi = Math.ceil(high / step) * step || (!lo ? 4 * step : 0);
  const x = (i) => left + (i / (points.length - 1)) * (right - left),
    y = (v) => bottom - ((v - lo) / (hi - lo)) * (bottom - top);
  let grid = "";
  for (let j = 0; j <= Math.round((hi - lo) / step); j++) {
    const v = lo + j * step;
    const digits = Math.min(6, Math.max(0, -Math.floor(Math.log10(step * 100))));
    grid += `<path d="M${left} ${y(v)}H${right}" stroke="#e9edf1" stroke-dasharray="4 3"/><text x="${left - 10}" y="${y(v) + 4}" text-anchor="end">${num(v * 100, digits)}%</text>`;
  }
  const ticks = Math.min(points.length - 1, w < 450 ? 3 : 5);
  for (let j = 0; j <= ticks; j++) {
    const i = Math.round((j / ticks) * (points.length - 1));
    grid += `<text x="${x(i)}" y="${h - 3}" text-anchor="${j === ticks ? "end" : j === 0 ? "start" : "middle"}">${dt(points[i].at).slice(5)}</text>`;
  }
  const path = (k) => points.map((point, i) => (i ? "L" : "M") + x(i) + " " + y(point[k])).join(" ");
  el.innerHTML = `<svg height="${h}" role="img" aria-label="선택 구간의 NAV 및 지수 누적 수익률"><defs><linearGradient id="area" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#009977" stop-opacity=".16"/><stop offset="1" stop-color="#009977" stop-opacity=".01"/></linearGradient></defs><g fill="#738396" font-size="11">${grid}</g>
   <path d="${path("f")} L${right} ${bottom}H${left}Z" fill="url(#area)"/>
   <path d="${path("f")}" fill="none" stroke="#008669" stroke-width="2.7" stroke-linejoin="round"/>
   <path d="${path("b")}" fill="none" stroke="#bc883f" stroke-width="1.65" stroke-dasharray="5 4" stroke-linejoin="round"/>
   <circle cx="${right}" cy="${y(end.f)}" r="4" fill="#008669" stroke="white" stroke-width="1.5"/>
   <path id="cross" stroke="#779198" stroke-dasharray="3 3"/></svg><div class="tip" hidden></div>`;
  const tip = el.querySelector(".tip");
  el.onpointermove = (e) => {
    const i = Math.min(
      points.length - 1,
      Math.max(
        0,
        Math.round(
          ((e.clientX - el.getBoundingClientRect().left - left) / (right - left)) * (points.length - 1),
        ),
      ),
    );
    const a = points[i];
    tip.hidden = false;
    tip.innerHTML = `${dt(a.at)}<br>NAV　${pct(a.f, true)}<br>지수　${pct(a.b, true)}`;
    tip.style.left = Math.max(0, Math.min(w - tip.offsetWidth, x(i) + 8)) + "px";
    $("cross").setAttribute("d", `M${x(i)} ${top}V${bottom}`);
  };
  el.onpointerleave = () => {
    tip.hidden = true;
    el.querySelector("#cross").removeAttribute("d");
  };
}
function sectorPanel() {
  if (!p) return panel("업종별 비중", none("보유 종목 자료가 필요합니다."));
  const values = p.sectors
    .map((s) => [s.sector, tilts ? s.active_weight : s.fund_weight])
    .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]));
  const max = Math.max(1e-9, ...values.map((z) => Math.abs(z[1])));
  return panel(
    "업종별 비중",
    `<div class="bargroup">${values
      .slice(0, 7)
      .map(([name, v]) => {
        const width = (Math.abs(v) / max) * (tilts ? 50 : 100),
          left = tilts ? (v < 0 ? 50 - width : 50) : 0;
        return `<div class="barline"><label title="${esc(name)}">${esc(name)}</label><div class="track"><div style="left:${left}%;width:${width}%;background:${v < 0 ? "#6283c6" : "#1f9c80"}"></div></div><strong>${pct(v, tilts, tilts ? "%p" : "%")}</strong></div>`;
      })
      .join("")}</div>` +
      foot(
        (values.length > 7 ? "절댓값 상위 7개 · " : "") +
          (tilts ? "펀드 비중 − 지수 비중" : "현금 포함 · " + dt(p.observed_at)),
      ),
    segment(
      "tilt",
      [
        [0, "펀드"],
        [1, "지수 대비"],
      ],
      +tilts,
    ),
  );
}
function holdings(rows, compact = false) {
  const labels = ["종목명", "업종", "펀드", "지수", "차이"];
  if (!compact) labels.splice(1, 0, "종목 ID");
  if (!compact && active) labels.push("운용 근거");
  return table(
    labels,
    rows.map((a) => [
      esc(a.name),
      ...(compact ? [] : [esc(a.security_id)]),
      esc(a.sector),
      pct(a.fund_weight),
      pct(a.benchmark_weight),
      mark(a.active_weight, pct(a.active_weight, true, "%p")),
      ...(!compact && active ? [esc(a.rationale)] : []),
    ]),
  );
}
function summary() {
  const summary = p?.summary,
    diff = active ? "초과수익률" : "추적 차이";
  if (!p && !last && (r.market || r.index || r.execution)) {
    return (
      metrics(
        ["지수 편도 회전율", pct(r.index?.one_way_turnover), "변경 전 대비"],
        ["최장 소요 일수", num(r.market?.summary.max_days_to_trade), "산출 가능 종목 기준"],
        ["체결비용 차이", bp(r.execution?.totals.cost_variance_nav_bps, true), "실현 − 예상 · NAV 대비"],
        [diff, bp(t?.difference_bps, true), "NAV − 지수"],
      ) + rebalance()
    );
  }
  const kpi = metrics(
    ["순자산", money(last?.net_assets), last ? "좌당 NAV " + num(last.nav_per_share) : "ETF 자료 없음"],
    [
      "누적 수익률",
      mark(t?.nav_return, pct(t?.nav_return, true)),
      t ? dt(t.start_at).slice(5) + " – " + dt(t.end_at).slice(5) + " · NAV 기준" : "수익률 자료 없음",
    ],
    [
      diff,
      mark(t?.difference_bps, bp(t?.difference_bps, true)),
      (active ? "액티브 위험 " : "추적오차 ") + bp(t?.annual_error_bps),
    ],
    ["괴리율", bp(last?.premium_bps, true), "호가 스프레드 " + bp(last?.spread_bps)],
  );
  const rows = p?.rows
    .filter((a) => !a.is_cash && a.fund_weight > 0)
    .sort((a, b) => b.fund_weight - a.fund_weight)
    .slice(0, 5);
  const topPanel = panel(
    "주요 보유 종목",
    rows ? holdings(rows, true) : none("포트폴리오 자료 없음"),
    link(1, "전체 종목"),
  );
  let next = lines([
    [active ? "액티브 셰어" : "지수 중복 비중", pct(active ? summary?.active_share : summary?.overlap)],
    ["현금 비중", pct(summary?.cash_weight)],
    [
      active ? "목표 변경 회전율" : "지수 편도 회전율",
      pct(active ? summary?.target_turnover : r.index?.one_way_turnover),
    ],
    ["자금 순유입 추정", money(last?.estimated_flow)],
    ["미설명 성과 잔차", bp(attr?.summary.residual_bps, true)],
  ]);
  if (attr?.warnings.length) next += foot("성과 잔차의 원인은 별도 확인이 필요합니다.");
  return (
    kpi +
    `<div class="grid">${chartPanel()}${sectorPanel()}</div><div class="grid">${topPanel}${panel("운용 점검", next, link(4, "리밸런싱"))}</div>`
  );
}

function portfolio() {
  if (!p)
    return panel("포트폴리오", none("현금과 종목별 펀드·지수 비중을 포함한 portfolio 자료가 필요합니다."));
  const s = p.summary,
    rows = p.rows.slice().sort((a, b) => b.fund_weight - a.fund_weight);
  const kpi = metrics(
    ["보유 종목", num(s.holding_count, 0) + "개", "현금 제외"],
    ["액티브 셰어", pct(s.active_share), "현금 포함 · 종목 단위"],
    ["지수 중복 비중", pct(s.overlap), esc(ctx.benchmark_id)],
    ["현금 비중", pct(s.cash_weight), "지수 " + pct(s.benchmark_cash_weight)],
  );
  return (
    kpi +
    panel(
      active ? "보유 비중과 운용 근거" : "보유 비중과 지수 복제 차이",
      `<div id="holdings">${holdings(rows)}</div>` +
        foot(
          "펀드 비중에서 지수 비중을 차감했습니다. 기준일 " + dt(p.observed_at) + " · " + esc(p.source_ref),
        ),
      '<input type="search" id="filter" placeholder="종목명, ID, 업종 검색" aria-label="종목 검색">',
    ) +
    `<div class="grid">${panel(
      "발행사 집중도",
      table(
        ["발행사 ID", "펀드", "지수", "비중 차이"],
        p.issuers.map((a) => [
          esc(a.issuer_id),
          pct(a.fund_weight),
          pct(a.benchmark_weight),
          pct(a.active_weight, true, "%p"),
        ]),
      ),
    )}${sectorPanel()}</div>`
  );
}
function performance() {
  const a = attr?.summary;
  const kpi = metrics(
    ["NAV 수익률", pct(t?.nav_return ?? a?.nav_return, true), "기간 누적"],
    ["지수 수익률", pct(t?.index_return ?? a?.benchmark_return, true), esc(ctx.benchmark_id)],
    [active ? "초과수익률" : "추적 차이", bp(t?.difference_bps ?? a?.excess_bps, true), "NAV − 지수"],
    [
      active ? "실현 액티브 위험" : "추적오차",
      bp(t?.annual_error_bps),
      t ? `${t.count}개 구간 · 연 ${t.periods_per_year}회` : "수익률 시계열 필요",
    ],
  );
  const recon = a
    ? lines([
        ["종목별 기여 합계", bp(a.explained_bps, true)],
        ["펀드 잔차", bp(a.fund_residual_bps, true)],
        ["지수 잔차", bp(a.benchmark_residual_bps, true)],
        ["미설명 잔차", bp(a.residual_bps, true)],
        ["합계", bp(a.excess_bps, true)],
      ]) + foot("기여 합계 + 펀드 잔차 − 지수 잔차입니다. 잔차의 원인은 별도 확인이 필요합니다.")
    : none("기초 종목 비중과 같은 기간의 총수익률이 필요합니다.");
  const rows = attr?.rows
    .slice()
    .sort((a, b) => Math.abs(b.active_contribution_bps) - Math.abs(a.active_contribution_bps));
  return (
    kpi +
    `<div class="grid">${chartPanel()}${panel("성과 대사", recon)}</div>` +
    (a
      ? panel(
          "종목별 상대 성과 기여도",
          table(
            ["종목", "업종", "기초 펀드", "기초 지수", "총수익률", "기여도"],
            rows.map((d) => [
              esc(d.name),
              esc(d.sector),
              pct(d.fund_weight),
              pct(d.benchmark_weight),
              pct(d.total_return, true),
              mark(d.active_contribution_bps, bp(d.active_contribution_bps, true)),
            ]),
          ) +
            foot(
              dt(attr.start_at) +
                " – " +
                dt(attr.end_at) +
                " · " +
                esc(attr.basis) +
                " · " +
                esc(attr.source_ref),
            ),
        ) +
        panel(
          "업종별 기여도",
          table(
            ["업종", "기여도"],
            attr.sectors.map((d) => [esc(d.sector), bp(d.active_contribution_bps, true)]),
          ),
        )
      : "")
  );
}
function trading() {
  if (!last) return panel("ETF 거래", none("동일 시점의 ETF 가격·NAV·호가 자료가 필요합니다."));
  const rows = etf.slice().reverse();
  return (
    metrics(
      ["시장가격", num(last.market_price), dt(last.observed_at) + " · " + esc(ctx.currency)],
      ["좌당 NAV", num(last.nav_per_share), esc(ctx.currency)],
      ["괴리율", bp(last.premium_bps, true), "시장가격 ÷ NAV − 1"],
      ["호가 스프레드", bp(last.spread_bps), "호가 중간값 대비"],
    ) +
    panel(
      "순자산 변동",
      lines([
        ["직전 순자산", money(rows[1]?.net_assets)],
        ["NAV 변동 효과", money(last.nav_effect)],
        ["자금 순유입 추정", money(last.estimated_flow)],
        ["마지막 순자산", money(last.net_assets)],
        ["대사 잔차", money(last.aum_residual)],
      ]) +
        foot(
          "상장좌수 증감 × 기말 NAV로 자금 흐름을 추정합니다. 실제 설정·환매 내역은 별도 확인이 필요합니다.",
        ),
    ) +
    panel(
      "거래일별 기록",
      table(
        ["관측일", "시장가격", "좌당 NAV", "괴리율", "스프레드", "거래대금", "상장좌수", "순유입 추정"],
        rows.map((d) => [
          dt(d.observed_at),
          num(d.market_price),
          num(d.nav_per_share),
          mark(d.premium_bps, bp(d.premium_bps, true)),
          bp(d.spread_bps),
          money(d.daily_value),
          num(d.shares_outstanding, 0),
          money(d.estimated_flow),
        ]),
      ) + foot("근거 " + esc(r.etf.source_ref)),
    )
  );
}
function rebalance() {
  const idx = r.index,
    m = r.market,
    x = r.execution,
    proposal = p?.summary.target_turnover;
  const names = new Map(p?.rows.map((a) => [a.security_id, a.name]));
  const name = (d) => esc(names.get(d.security_id) || d.security_id);
  let html = "";
  if (proposal != null) {
    const changes = p.rows.filter((d) => d.target_gap !== 0);
    html += panel(
      "매니저 목표 비중 제안",
      table(
        ["종목", "현재", "지수", "목표", "목표 − 현재", "조정 근거"],
        changes.map((d) => [
          name(d),
          pct(d.fund_weight),
          pct(d.benchmark_weight),
          pct(d.target_weight),
          mark(d.target_gap, pct(d.target_gap, true, "%p")),
          esc(d.rationale),
        ]),
      ) +
        foot(
          "편도 회전율 " +
            pct(proposal) +
            " · 현금 포함, 외부 유출입이 없는 경우의 제안입니다. 변경 종목만 표시합니다.",
        ),
      link(1, "모든 보유 종목"),
    );
  }
  if (idx) {
    const labels = {
      prior_drifted: "변경 전",
      forecast: "예상",
      announced: "발표",
      corrected: "정정",
      effective: "효력 발생",
    };
    const fields = Object.keys(labels).filter((k) => idx.sources[k]);
    const actions = { addition: "편입", deletion: "편출", reweight: "조정", unchanged: "유지" };
    html += panel(
      (active ? "비교지수" : "추종지수") + " 변경 · 편도 회전율 " + pct(idx.one_way_turnover),
      table(
        ["종목", "구분", ...fields.map((k) => labels[k]), "변동폭"],
        idx.rows.map((d) => [
          name(d),
          actions[d.action],
          ...fields.map((k) => pct(d.weights[k])),
          mark(d.change, pct(d.change, true, "%p")),
        ]),
      ) +
        foot(
          "발표 " +
            dt(ctx.announcement_at) +
            " · 효력 " +
            dt(ctx.effective_at) +
            " · " +
            esc(idx.valuation_basis),
        ),
    );
  }
  if (m) {
    const s = m.summary;
    html += panel(
      "실행 시점의 시장 변화",
      table(
        [
          "종목",
          "예상 매매액",
          "가격 변화",
          "일 거래대금 변화",
          "호가 차이 변화",
          "변동성 변화",
          "동시호가 대금 변화",
          "소요 일수",
          "거래대금 절반 시",
        ],
        m.rows.map((d) => [
          name(d),
          money(d.trade_value),
          pct(d.price_return, true),
          pct(d.daily_value_change, true),
          bp(d.spread_change_bps, true),
          pct(d.volatility_change, true, "%p"),
          pct(d.auction_value_change, true),
          num(d.current?.days_to_trade),
          num(d.current?.stress_days_to_trade),
        ]),
      ) +
        foot(
          `${dt(m.baseline_at)} → ${dt(m.current_at)} · 고정 매매액 · 참여율 ${pct(m.participation_rate)} · 관측 비중 ${pct(s.covered_weight)} · 매매액 기준 관측률 ${pct(s.trade_coverage)} · 소요 일수 산출 가능 비율 ${pct(s.days_trade_coverage)}`,
        ),
    );
  }
  if (x) {
    const tot = x.totals;
    html += panel(
      "체결비용 사후 평가",
      lines([
        ["체결금액 비율", tot.coverage_pct == null ? "—" : num(tot.coverage_pct) + "%"],
        ["체결분 예상 비용", money(tot.matched_estimated_cost)],
        ["실현 비용", money(tot.realized_cost)],
        ["실현 − 예상", bp(tot.cost_variance_nav_bps, true) + " (NAV)"],
        ["대사 잔차", money(tot.reconciliation_residual)],
      ]) +
        table(
          ["종목", "방향", "체결 수량", "미체결 수량", "예상 비용", "실현 비용", "차이"],
          x.orders.map((d) => [
            name(d),
            d.side === "buy" ? "매수" : "매도",
            num(d.filled_quantity),
            num(d.unfilled_quantity),
            money(d.matched_estimated_cost),
            money(d.realized_cost),
            money(d.cost_variance),
          ]),
        ) +
        foot(esc(x.benchmark) + " · 양수는 예상 비용 초과입니다. 미체결 기회비용을 포함하지 않습니다."),
    );
  }
  return (
    html ||
    panel(
      "리밸런싱",
      none(active ? "목표 비중 제안 또는 매매 자료가 없습니다." : "지수 변경 또는 매매 자료가 없습니다.") +
        foot("보유 비중과 지수 비중을 먼저 확인하세요."),
      link(1, "포트폴리오"),
    )
  );
}
function journal() {
  const contents = item.notes
    .map((n) =>
      panel(
        esc(n.owner) + " · " + ({ human: "매니저", trading_r1: "Trading-R1", openbb: "OpenBB" }[n.origin]),
        lines([
          ["관찰", esc(n.finding)],
          ["가설", esc(n.hypothesis)],
          ["다른 설명", esc(n.counterargument)],
          ["다음 확인", esc(n.next_check)],
        ]) + foot([n.id, n.recorded_at, ...n.source_refs, ...(n.resource_ids || [])].map(esc).join(" · ")),
      ),
    )
    .join("");
  const reviews = item.reviews
    .map((v) => lines([[esc(v.owner) + " · " + esc(v.target_id), esc(v.outcome) + " · " + esc(v.comment)]]))
    .join("");
  return (
    panel(
      "운용 기록",
      lines([
        ["사례 ID", esc(r.case_id)],
        ["실행 ID", esc(r.run_id)],
        ["검토 담당", esc(ctx.reviewer)],
        ["자료 출처", item.refs.map(esc).join(" · ")],
      ]),
      '<button class="primary" id="addNote">＋ 메모 작성</button>',
    ) +
    (contents || panel("운용 메모", none("기록된 메모가 없습니다. 관찰한 사실과 판단 근거를 남겨보세요."))) +
    (reviews ? panel("독립 검토", reviews) : "")
  );
}
function draw() {
  $("section").textContent = menus[tab][0];
  $("nav").innerHTML = menus
    .map(
      ([k, d], i) =>
        `<button data-go="${i}" class="${i === tab ? "selected" : ""}" aria-current="${i === tab ? "page" : "false"}">${icon(d)}${k}</button>`,
    )
    .join("");
  $("body").innerHTML = [summary, portfolio, performance, trading, rebalance, journal][tab]();
  if ($("filter"))
    $("filter").oninput = (e) => {
      const q = e.target.value.toLowerCase().trim();
      const rows = p.rows
        .filter((a) => [a.security_id, a.name, a.sector].join(" ").toLowerCase().includes(q))
        .sort((a, b) => b.fund_weight - a.fund_weight);
      $("holdings").innerHTML = rows.length ? holdings(rows) : none("검색 결과가 없습니다.");
    };
  if ($("addNote")) $("addNote").onclick = showNote;
  drawChart();
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.go != null) {
    tab = +b.dataset.go;
    draw();
    window.scrollTo(0, 0);
  }
  if (b.dataset.range != null) {
    chartSize = +b.dataset.range;
    draw();
  }
  if (b.dataset.tilt != null) {
    tilts = !!+b.dataset.tilt;
    draw();
  }
});
function download(name, text) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 3000);
}
async function send(path, payload) {
  const response = await fetch(path, {
    method: "POST",
    body: payload,
    headers: { "Content-Type": "application/json", "X-Tuna-Farm": token },
  });
  const data = await response.json();
  if (!response.ok) throw Error(data.error || "로컬 연결을 확인하세요.");
  return data;
}
function showNote() {
  const f = $("noteForm");
  f.reset();
  f.elements.owner.value = ctx.owner;
  f.elements.source.innerHTML = item.refs.map((v) => `<option>${esc(v)}</option>`).join("");
  $("saveNote").textContent = token ? "메모 저장" : "메모 파일 저장";
  $("noteHint").textContent = token
    ? "선택한 실행의 로컬 연구 기록에 추가합니다."
    : "HTML 열람본에서는 JSON 파일로 내보냅니다. 로컬 DB에 등록하려면 record 명령을 사용하세요.";
  $("noteDialog").showModal();
}
$("cancel").onclick = () => $("noteDialog").close();
$("noteForm").onsubmit = async (e) => {
  e.preventDefault();
  const { source, ...fields } = Object.fromEntries(new FormData(e.target));
  if (Object.values(fields).some((v) => !v.trim())) {
    $("noteHint").textContent = "빈 항목을 확인하세요.";
    return;
  }
  const note = {
    kind: "note",
    id: "memo-" + crypto.randomUUID(),
    run_id: r.run_id,
    origin: "human",
    source_refs: [source],
    ...fields,
  };
  $("saveNote").disabled = true;
  try {
    if (token) item.notes = await send("/note", JSON.stringify(note));
    else download(note.id + ".json", JSON.stringify(note, null, 2));
    $("noteDialog").close();
    draw();
    toast(token ? "메모를 저장했습니다." : "메모 JSON을 내보냈습니다.");
  } catch (err) {
    $("noteHint").textContent = err.message;
  } finally {
    $("saveNote").disabled = false;
  }
};
$("fund").onchange = (e) => {
  selected = +e.target.value;
  selectFund();
};
$("import").onclick = () => $("file").click();
$("file").onchange = async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  try {
    if (file.size > 16 * 1024 * 1024) throw Error("16 MiB 이하의 파일을 선택하세요.");
    const newItem = await send("/analyze", await file.text());
    const current = items.findIndex((it) => it.result.run_id === newItem.result.run_id);
    selected = current < 0 ? items.length : current;
    items[selected] = newItem;
    tab = 0;
    selectFund();
    toast("로컬 분석 결과와 검토서를 저장했습니다.");
  } catch (err) {
    toast("입력 확인 · " + err.message);
  } finally {
    e.target.value = "";
  }
};
$("download").onclick = () => download(r.run_id + "-review.md", item.report);
$("importIcon").innerHTML = icon("M3 6h7l2 2h9v12H3z M3 11h18", 16);
$("downloadIcon").innerHTML = icon("M12 3v12m-5-5 5 5 5-5 M4 15v5h16v-5", 16);
$("mode").textContent = token ? "로컬 분석 모드" : "오프라인 열람본";
if (!token) $("import").style.display = "none";
window.addEventListener("resize", drawChart);
selectFund();
