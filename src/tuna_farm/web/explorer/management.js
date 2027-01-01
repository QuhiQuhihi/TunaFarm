function fundTrend({overview:r,ui,widget,params}){
  const period=ui.period||"60",isTable=ui.display==="rows";
  const rows=r.nav.slice(-Number(period));
  const gaps=rows.filter(row=>!finite(row.nav)||!finite(row.close)).length;
  const choices=[20,60,120,252].filter(d=>d<r.nav.length);
  if(!choices.includes(Number(period))&&Number(period)<r.nav.length) choices.push(Number(period));
  const series=choices.map(d=>[String(d),`${d}일`]);
  if(r.nav.length) series.push([Number(period)>=r.nav.length?period:String(r.nav.length),`${r.nav.length}일`]);
  const plot=isTable?table(["거래일","종가 (원)","NAV (원)","괴리율 (bp)"],[...rows].reverse().map(v=>
    `<tr><td>${h(v.date)}</td><td>${num(v.close,0)}</td><td>${num(v.nav)}</td><td class="${tone(v.premium_bps,0)}">${signed(v.premium_bps)}</td></tr>`).join(""),"trend-table"):
    `<div id="summary"></div><div id="plot" tabindex="0" role="group" aria-label="종가와 NAV 추이 · 좌우 방향키로 날짜 이동"></div>`;
  return `<section class="card trend-card">
    ${boardHead("시장가격과 NAV","원",`<div class="controls">${boardGroup("period",series,period)}
      <div class="group switches">
        <button data-scope="display" data-mode="chart" aria-pressed="${!isTable}" title="가격 추이" aria-label="가격 추이">${icon("line",16)}</button>
        <button data-scope="display" data-mode="rows" aria-pressed="${isTable}" title="기간별 수치 표" aria-label="기간별 수치 표">${icon("table",16)}</button>
      </div></div>`)}
    ${rows.length?plot:boardEmpty("조회 기간의 가격 자료 없음")}
    <div class="foot"><span>${rows.length?`${boardDate(rows[0].date)} ~ ${boardDate(rows.at(-1).date)} · ${rows.length}일`:""}
    ${gaps?` · <b class="amber">종가 또는 NAV 미확인 ${gaps}일</b>`:""}</span>
    ${widget.id==="funds"&&params.run_id?proofLink("공시 근거"):toPanel("funds","상품 분석")}</div></section>`;
}

function reviewRing(counts){
  const {pending,revisit,total,missing}=counts;
  const labels=[["검토 대기",pending,"gold","pending"],["수정 요청·미해결",revisit,"violet","revisit"],
    ["검토 확인",total-pending-revisit,"aqua","checked"]];
  let offset=0;
  const arcs=total?labels.map(([,n,color])=>{
    const size=100*n/total;
    const arc=`<circle class="${color}" cx="50" cy="50" r="43" pathLength="100"
      stroke-dasharray="${Math.max(0,size)} ${100-size}" stroke-dashoffset="${-offset}"/>`;
    offset+=size;
    return arc;
  }).join(""):"";
  return `<section class="card review-card">${boardHead("독립 검토 현황","전체 단계",toPanel("report","판단 기록","decision"))}
    <div class="review-ring"><svg viewBox="0 0 100 100" aria-hidden="true"><circle class="track" cx="50" cy="50" r="43"/>${arcs}</svg>
      <div><small>운용 판단</small><strong>${total}<span>건</span></strong></div></div>
    <div class="review-list">${labels.map(([label,n,color,mode])=>`<button data-review="${mode}"><i class="legend-dot ${color}"></i>
      ${label}<b>${n}건</b>${icon("right",14)}</button>`).join("")}</div>
    <div class="foot"><button data-review="missing">사후 결과 미기록 <b>${missing}건</b> ${icon("right",14)}</button>
      ${toPanel("report","보고서")}</div></section>`;
}

function decisionRows({overview:r,ui,widget}){
  const mode=ui.review||"all";
  const rows=r.decisions.filter(d=>mode==="all"||d.review===mode||mode==="missing"&&!d.outcomes||
    mode==="revisit"&&["revise","unresolved"].includes(d.review));
  const options=[["all","전체"],["pending","검토 대기"],["revisit","재검토"],["checked","확인"],["missing","결과 미기록"]];
  const scope=widget.id==="brief"?"전체 단계":widget.id==="history"?"검색 결과":"선택 단계까지";
  return `<section class="card" id="reviewLog">${boardHead("판단과 후속 기록",`${scope} · ${rows.length}건`,boardGroup("review",options,mode))}
    ${rows.length?table(["운용 판단 · 작성자","단계","검토 상태","결과","기준일 (KST)","원본"],rows.map(d=>
      `<tr><td class="prose-cell"><strong>${boardShort(d.choice,72)}</strong><small class="board-code">${h(d.owner)} · ${h(d.id)}</small></td>
      <td>${h(d.stage_label)}${d.data_kind==="synthetic"?" · 모의":""}</td>
      <td>${pill(d.status,d.review==="checked"?"aqua":"gold")}</td><td>${d.outcomes}건</td><td>${boardDate(d.as_of)}</td>
      <td>${d.can_open?`<button class="desk-jump" data-review-case="${h(d.stage)}">검토 ${icon("right",14)}</button>`:
        `<button class="desk-jump" data-record="${h(d.id)}">이력 ${icon("right",14)}</button>`}</td></tr>`).join(""),"board-scroll"):
    boardEmpty(r.decisions.length?"해당 조건의 판단 없음":"선택 범위에 등록된 판단 없음",toPanel("report","판단 기록","decision"))}
  </section>`;
}

function teamTable({overview:r,ui}){
  const key=ui.sort||"name";
  const rows=[...r.team].sort((a,b)=>{
    if(key==="name") return a.name.localeCompare(b.name,"ko")*(ui.asc===false?-1:1);
    if(!finite(a[key])||!finite(b[key])) return Number(finite(b[key]))-Number(finite(a[key]));
    return (a[key]-b[key])*(ui.asc?1:-1);
  });
  const sort=(k,label)=>`<button data-team-order="${k}">${label}${key===k?(ui.asc===false?" ↓":" ↑"):" ↕"}</button>`;
  return `<section class="card">${boardHead("상품별 현황",`${r.team.length}개`,
    `<label class="board-search">${icon("search",16)}<input type="search" placeholder="상품명·코드 검색" aria-label="관리 상품 검색" id="teamSearch" value="${h(ui.search)}"></label>`)}
    ${table([sort("name","관리 ETF"),"기준일",sort("nav","NAV (원)"),sort("premium_bps","괴리율 (bp)"),sort("pending","검토 대기"),sort("missing","결과 미기록")],
      rows.map(v=>`<tr class="${v.id===r.fund.id?"is-chosen":""}" data-team-name="${h(v.name+" "+v.id)}">
        <td><button class="candidate-name" data-team-fund="${h(v.id)}"><b>${h(v.name)}</b>
          <small>${h(v.id)} · ${v.strategy==="passive"?"패시브":"액티브"}</small></button></td>
        <td>${h(v.date)}</td><td>${num(v.nav)}</td><td class="${tone(v.premium_bps,0)}">${signed(v.premium_bps)}</td>
        <td>${num(v.pending,0)}</td><td>${num(v.missing,0)}</td></tr>`).join(""),"board-scroll team-table")}
    <div class="board-empty" id="teamNone" hidden>일치하는 관리 상품 없음</div>
    <div class="foot">기준일별 공시 · 전체 단계의 판단 건수 · 미확인 값은 ‘—’로 표시</div></section>`;
}

function componentRanks({overview:r,widget}){
  const basket=r.component_kind==="basket";
  const rows=r.components.slice(0,widget.id==="issuer"?10:6);
  const max=rows[0]?.weight;
  const label=basket?"설정 바스켓":"보유 내역";
  return `<section class="card ranked-card">${boardHead(label+" 상위 항목",`전체 ${r.components.length}개`,r.fund.run_id?toPanel("issuer","종목 이슈"):proofLink())}
    ${rows.map((v,i)=>{
      const name=`<span class="rank-n">${i+1}</span><span class="rank-label">${h(v.name)}<small>${h(v.id)}</small></span>`;
      return `<div class="rank-line">${r.fund.run_id?`<button data-issuer="${h(v.id)}">${name}</button>`:`<div>${name}</div>`}
        ${finite(v.weight)&&max>0?bar(v.weight,max, i<3?"":"blue"):""}<strong>${weight(v.weight)}</strong></div>`;
    }).join("")||boardEmpty("확인 가능한 항목 없음")}
    <div class="foot">${basket?"공개 설정 바스켓 기준 · 실제 보유 내역과 차이 가능":"기준일 보유 내역 · 공시 바스켓과 별도"}</div></section>`;
}

function fundInfo(r){
  const f=r.fund;
  return `<section class="card">${boardHead("공시와 검증 범위","",proofLink("검증 근거"))}
    <dl>${detail(f.strategy==="passive"?"기초지수":"비교지수",h(f.benchmark))}
    ${detail("자료 기준일",h(f.date))}${detail("상장일",h(f.listing_date))}
    ${detail("NAV 누락일",num(r.checks.gaps,0)+"일")}${detail("미확인 종가",num(r.checks.unconfirmed,0)+"건")}
    ${detail("대조 미확인 항목",num(r.checks.issues,0)+"건")}</dl></section>`;
}

function managementCards(ctx){
  const {widget,overview:r,params}=ctx;
  const f=r.fund;
  if(widget.id==="history") return decisionRows(ctx);
  const warning=(f.stale?note("최신 자료 검증 보류 · 마지막으로 확인한 공시 기준"):"")+
    (f.pinned?note("이전 공시 기준 · 저장된 실행 기록 조회 중"):"");
  if(r.summary){
    const s=r.summary,synthetic=f.data_kind==="synthetic";
    const meta=`<div class="case-meta">${pill(synthetic?"모의 사례":f.scope==="public"?"공개 자료":"운용 자료",synthetic?"gold":"blue")}
      <b>${h(f.stage_label)}</b> ${kst(f.as_of)} KST <code>${h(f.run_id)}</code>${proofLink()}</div>`;
    const numbers=f.stage==="monitor"?
      [boardMetric("좌당 NAV",num(s.nav),"원"),boardMetric("괴리율",signed(s.premium_bp),"bp")]:
      [boardMetric("지수 편도 회전율",weight(s.index_turnover),"지수 기준"),boardMetric("액티브 셰어",weight(s.active_share),"비교지수 기준")];
    const strip=`<div class="board-strip">${numbers.join("")}
      ${boardMetric("검토 대기",r.counts.pending+"건","선택 단계까지","gold",'data-review="pending"')}
      ${boardMetric("결과 미기록",r.counts.missing+"건","선택 단계까지","violet",'data-review="missing"')}</div>`;
    const unresolved=s.unresolved?note("대조 보류 · 공시 자료와 원장, 적용 지수 확인 필요"):"";
    return warning+meta+strip+unresolved+(widget.id==="evidence"&&!r.decisions.length?"":decisionRows(ctx));
  }
  const v=r.latest;
  const stats=`<div class="board-strip">
    ${boardMetric("시장 종가",num(v.close,0),"원 · "+v.date)}
    ${boardMetric("좌당 기준가격",num(v.nav),"NAV · 원","blue")}
    ${boardMetric("괴리율",signed(v.premium_bps),"bp · NAV 대비 종가 차이",tone(v.premium_bps,0))}
    ${boardMetric(r.component_kind==="basket"?"설정 바스켓":"보유 내역",r.components.length+"개","공시 기준일 "+f.date,"aqua",'data-proof')}
    </div>`+(f.status==="unresolved"?note("대조 보류 · 실제 보유 내역과 적용 지수, 추적 성과 확인 필요"):"");
  if(widget.id==="brief") return warning+stats+`<div class="board-pair">${fundTrend(ctx)}${reviewRing(r.counts)}</div>
    <div class="board-pair">${r.team.length?teamTable(ctx):fundInfo(r)}${componentRanks(ctx)}</div>`+decisionRows(ctx);
  if(widget.id==="funds") return warning+stats+`<div class="board-pair">${params.view==="positions"?componentRanks(ctx):fundTrend(ctx)}
    ${params.view==="summary"?componentRanks(ctx):fundInfo(r)}</div>`;
  if(widget.id==="issuer") return warning+`<div class="issuer-picks"><strong>비중 상위 항목</strong>${r.components.slice(0,6).map(v=>
    `<button data-issuer="${h(v.id)}" aria-pressed="${params.issuer===v.id}">${h(v.name)} <b>${weight(v.weight)}</b></button>`).join("")}</div>`;
  return warning+stats;
}
