function table(headers, rows, cls="") {
  return `<div class="table-wrap ${cls}" tabindex="0"><table><thead><tr>${headers.map(t=>`<th scope="col">${t}</th>`).join("")}</tr></thead>
    <tbody>${rows}</tbody></table></div>`;
}

function detail(title, value) {
  return `<div class="detail"><dt>${title}</dt><dd>${value}</dd></div>`;
}

function heading(title, target, action="전체 보기") {
  return `<div class="heading"><h2>${title}</h2>${target?`<button data-go="${target}">${action}${icon("right",15)}</button>`:""}</div>`;
}

function information() {
  const r = fund.nav.at(-1);
  return `<section class="card">${heading("상품 정보","sources","출처")}
    <dl>${detail("기준가격 (NAV)",num(r.nav)+"원")}
    ${detail("괴리율",`${signed(r.premium_bps)} bp`)}
    ${detail("거래량",num(r.volume,0)+"좌")}
    ${detail("상장일",h(fund.listing_date))}
    ${detail(fund.style==="패시브"?"기초지수":"비교지수",h(fund.benchmark))}
    ${detail("표시 통화","원화 (KRW)")}</dl>
    <p class="caption">괴리율은 시장 종가가 NAV와 얼마나 다른지 나타냅니다. 1bp는 0.01%p입니다.</p></section>`;
}

function basketCard(f, compare=false) {
  const top = f.basket.slice(0,3);
  let offset = 0;
  const arcs = top.map((r,i)=>{
    const size = r.weight*100;
    const dash = Math.max(0,size-.45);
    const arc = `<circle class="slice s${i}" cx="60" cy="60" r="51" pathLength="100"
      stroke-dasharray="${dash} ${100-dash}" stroke-dashoffset="${-offset}"/>`;
    offset+=size;
    return arc;
  }).join("");
  // Report original weights even when the creation basket does not sum to 100%.
  const separate = Math.abs(f.total-1)>.005;
  const ring = !separate && finite(f.top3) && f.top3<=100 ?
    `<svg viewBox="0 0 120 120" aria-hidden="true"><circle cx="60" cy="60" r="51" class="rest"/>${arcs}</svg>`:"";
  const entries = [...top];
  if(f.basket.length>3) entries.push({name:`기타 ${f.basket.length-3}개 항목`,weight:f.total-offset/100});
  return `<section class="card composition">
    ${compare?`<h2>${h(f.name)}</h2><p class="caption">${h(f.id)} · ${h(f.style)} · ${h(f.date)}</p>`:
      heading('설정 바스켓 <small>'+f.basket.length+'개 항목</small>',"basket")}
    <div class="ring ${separate?"raw":""}">${ring}<div>상위 3개<strong>${percent(f.top3)}</strong>
      ${separate?'<small>공시 합계와 순자산 비중은 다릅니다.</small>':""}</div></div>
    <div class="legend">${entries.map((r,i)=>`<button class="item" ${r.id?`data-stock="${h(r.id)}" data-from="${h(f.id)}"`:`data-basket="${h(f.id)}"`}>
      <span class="dot s${i}"></span><span class="label">${h(r.name)}</span>
      ${separate?bar(r.weight,1,"s"+i):r.id?`<small>${h(r.id)}</small>`:""}<b>${weight(r.weight)}</b></button>`).join("")}</div>
    <div class="foot"><span>공시 합계 ${weight(f.total)}</span><span>실제 보유와 구분</span></div>
    ${compare?`<p class="caption">${h(f.benchmark)}</p>${sourceLink(f,"basket","설정 바스켓 원문")}`:""}
  </section>`;
}

function coverage(){
  const g=fund.risk;
  return g ? `원화 · 공통 ${g.n}구간 · ${g.count}/${fund.basket.length}개 항목 · 분석 비중 ${weight(g.weight)}`:"위험 기여도 미산출";
}

function stockName(r){
  return `<button class="security" data-stock="${h(r.id)}">${h(r.name)} <small>${h(r.id)}</small></button>`;
}

function bar(value,max,cls=""){
  return finite(value)?`<span class="bar ${cls}"><i style="width:${Math.abs(value)*100/(max||1)}%"></i></span>`:"";
}

function contribution(r, max) {
  return `<div class="contribution">${bar(r.risk,max,r.risk<0?"negative":"")}
    <strong>${points(r.risk)}</strong></div>`;
}

function topRisk() {
  const rows = fund.basket.filter(r=>finite(r.risk)).sort((a,b)=>a.rank-b.rank).slice(0,5);
  const max = Math.max(...rows.map(r=>Math.abs(r.risk)));
  return `<section class="card risk-short">${heading("위험 기여도 상위 5개","risk")}
    <p class="caption">${coverage()} · 공시 비중 고정</p>
    ${rows.length?table(["순위","종목명","공시 비중","연간 변동성 기여도"],
      rows.map(r=>`<tr><td>${r.rank}</td><td>${stockName(r)}</td><td>${weight(r.weight)}</td>
        <td>${contribution(r,max)}</td></tr>`).join(""),"ranks"):""}
    ${fund.warnings.map(note).join("")}
  </section>`;
}

function overview() {
  return `<div class="split">${pricePanel()}${basketCard(fund)}${topRisk()}${information()}</div>`;
}

function basketRows(risk) {
  const rows = filterRows(fund.basket, query).sort((a,b)=>{
    const key=sortKey;
    if(!finite(a[key])) return finite(b[key])?1:0;
    if(!finite(b[key])) return -1;
    return (a[key]-b[key])*sortDir;
  });
  if(!rows.length) return empty("일치하는 공시 항목이 없습니다.");
  const max = Math.max(...fund.basket.map(r=>Math.abs(r.risk??0)));
  const sorter = (key, label)=>`<button data-sort="${key}">${label} ${sortKey===key?(sortDir>0?"↑":"↓"):"↕"}</button>`;
  return table(["종목명","유형",sorter("weight","공시 비중"),sorter("risk","연간 변동성 기여도"),"위험 순위",risk?"산출 상태":"통화"],
    rows.map(r=>`<tr><td>${stockName(r)}</td><td>${asset(r)}</td>
      <td>${bar(r.weight,1,"blue")}${weight(r.weight)}</td><td>${contribution(r,max)}</td>
      <td>${r.rank??"—"}</td><td>${risk?finite(r.risk)?"산출":h(r.issue||"미확인"):h(r.currency||"—")}</td></tr>`).join(""),"members");
}

function basketView(risk) {
  const g=fund.risk;
  const headline = risk ? "어떤 종목이 변동성에 가장 크게 기여했나요?" : "공개 설정 바스켓은 어떻게 구성됐나요?";
  const meta = risk ? coverage() : `${h(fund.date)} · 공시 ${fund.basket.length}개 항목 · 비중 합계 ${weight(fund.total)}`;
  return `<section class="card page">
    ${heading(headline,"sources","분석 근거")}
    <p>${meta}</p>
    ${risk && g?`<div class="stats">
      ${stat("분석 범위의 연간 변동성",weight(g.volatility))}
      ${stat("제외 비중",weight(Math.max(0,fund.total-g.weight)))}
      ${stat("합산 잔차",points(g.residual,6))}
      ${stat("공통 관측 기간",`${h(g.start)} ~ ${h(g.end)}`)}</div>`:""}
    ${fund.warnings.map(note).join("")}
    ${risk?"":treemap()}
    <div class="filter"><label>${icon("search",17)}<input id="memberSearch" type="search" placeholder="종목명 또는 코드 검색" aria-label="종목명 또는 코드 검색" value="${h(query)}"></label>
      <span>${sourceLink(fund,"basket","ACE 바스켓 공시")}</span></div>
    <div id="stockTable">${basketRows(risk)}</div>
    <p class="caption">설정 바스켓은 실제 보유 내역이나 운용 목표와 다를 수 있습니다. 선물의 공시 비중만으로 경제적 노출을 알 수 없습니다. ‘—’는 확인되지 않은 값입니다.</p>
    <p class="caption">최근 60거래일의 수정종가 중 공통 날짜를 사용합니다. 달러 자산은 해당일 ECB 환율로 원화 환산합니다. 공시 비중을 고정한 사후 분석으로, 제외 항목의 비중을 재배분하지 않습니다. 부호를 유지한 기여도의 합과 잔차가 분석 범위의 연간 변동성(√252)에 해당합니다.</p>
  </section>`;
}

function stockDetail(f,r) {
  const peers=data.funds.filter(other=>other.date===f.date&&other.basket.some(b=>b.id===r.id));
  return `<p>${h(f.name)} · ${h(f.date)} · 공개 설정 바스켓</p>
    <dl>${detail("공시 코드",h(r.id))}
    ${detail("구분",asset(r)+" · "+h(r.currency||"통화 미확인"))}
    ${detail("공시 비중",weight(r.weight))}
    ${detail("원화 변동성 기여도",points(r.risk))}
    ${detail("위험 순위",r.rank?`${r.rank}위 / ${f.risk.count}개`:"미산출")}</dl>
    ${!finite(r.risk)?note(r.issue||"공통 시세 확인 필요"):""}
    ${sourceLink(f,"basket","설정 바스켓 원문")}
    <h3>같은 날짜에 이 코드를 공시한 ETF</h3>
    ${peers.map(p=>`<button class="result" data-basket="${h(p.id)}"><span>${h(p.name)} <small>${h(p.id)}</small></span>
      <b>${weight(p.basket.find(b=>b.id===r.id).weight)}</b>${icon("right",16)}</button>`).join("")}
    <p class="caption">공시 코드가 같은 항목만 표시합니다. 누락된 항목의 비중은 확인할 수 없습니다.</p>`;
}

function compareView(){
  if(!peer) return empty("비교할 다른 ETF의 공시가 없습니다.");
  const result=data.comparisons[fund.id][peer.id];
  return `<section class="card page">
    ${heading("상위 3개 항목의 비중은 얼마나 다른가요?")}
    <form id="peerForm" class="filter">
      <label>비교 ETF
        <select id="peerSelect">${data.funds.filter(f=>f!==fund).map(f=>
          `<option value="${h(f.id)}" ${f===peer?"selected":""}>${h(f.name)} · ${h(f.id)}</option>`).join("")}</select>
      </label>
      <button type="submit" class="primary">적용</button>
      <button type="reset" class="outline">초기화</button><span class="pending" role="status"></span>
    </form>
    ${result.warning?note(result.warning):`<p class="finding">${h(result.message)}</p>`}
    <div class="pair">${basketCard(fund,true)}${basketCard(peer,true)}</div>
    <p class="caption">공시 항목은 현금과 선물을 포함할 수 있습니다. 실제 보유나 기업별 위험을 비교하려면 해당 자료를 별도로 확인하세요.</p>
  </section>`;
}

function studyView() {
  const s = fund.studies[windowSize];
  const p = fund.proposal;
  if(!s || !p) return empty("이 상품의 비교 자료가 없습니다.");
  const [a,b,u] = s.products;
  function product(item){
    const name = external(item.url,item.name.split(" (")[0]);
    return `<article><small>${h(item.role)} · ${h(item.currency)}</small><h3>${name}</h3>
      <small>${h(item.code)} · ${h(item.style)}</small>
      ${item.issue?note(`${item.issue} · 수정종가 ${item.count}건`):`<dl>${detail("수익률",signed(item.return)+"%")}
      ${detail("최대낙폭",percent(item.loss))}</dl>`}
      <p class="caption">${h(item.method)}</p><small>${h(item.terms)}</small></article>`;
  }
  const status=v=>v?"충족":"미달";
  return `<section class="card page">
    ${heading("국내 경쟁 상품과 해외 참고 상품","hypothesis","연구 가설")}
    <div class="filter"><div class="group">${Object.keys(fund.studies).map(k=>
      choice("window",k,k+"거래일",k===windowSize)).join("")}</div>
      <span>${s.start?h(s.start)+" ~ ":""}${h(s.day)} · 한국 거래일 기준</span></div>
    <div class="products">${product(a)}${product(b)}${product(u)}</div>
    ${domesticChart(s)}
    <p class="caption">분할·분배금을 반영한 수정종가 기준입니다. 최대낙폭은 하락 폭을 양수로 표시합니다. 미국 ETF는 거래일과 마감 시각, 통화가 달라 국내 혼합 실험에서 제외합니다.</p>
    <h3>국내 ETF 혼합 실험 · 과거 원화 수익률</h3>
    ${s.issue?note("판정 보류 · "+s.issue):`<p>${h(s.rule)}</p>
      ${table(["ACE 비중","수익률","최대낙폭","전체","전반","후반"],s.trials.map(t=>
        `<tr><td>${t.weight}%</td><td>${signed(t.return)}%</td><td>${percent(t.loss)}</td>
        <td>${status(t.passed)}</td><td>${status(t.early)}</td><td>${status(t.late)}</td></tr>`).join(""))}
      <p class="caption">나머지 비중은 국내 경쟁 ETF에 배분했습니다. ${h(a.dates[s.window/2])} 종가에서 나눈 전반과 후반에도 각각 처음 비중을 적용했습니다. 구간 안에서는 재조정하지 않으며 추가 거래비용과 세금은 제외했습니다. 허용 차이 1%p는 실험 가정입니다.</p>`}
    <div class="finding">검증 전 가설 · ${h(s.idea)} <button class="link" data-go="hypothesis">반론과 검증 방법 ${icon("right",15)}</button></div>
    <p class="caption">상품 조사일 ${h(data.researchDate)} · 국내 총보수와 미국 총비용률은 산정 기준이 다릅니다. 상품 설명과 보수는 실험에서 제외했습니다. 과거 혼합 결과로 새 규칙의 효과나 수요를 판단할 수 없습니다.</p>
    <code>${h(s.ref)}</code>
  </section>`;
}

function hypothesis(){
  const p=fund.proposal;
  if(!p) return empty("이 ETF에 연결된 연구 가설이 없습니다.");
  return `<section class="card page prose">${heading("검증 전 가설 · "+h(p.title),"study","경쟁 상품 보기")}
    <p class="finding">${h(p.investor_value)}</p>
    <p>${h(p.reference)}</p>
    ${[["살펴볼 규칙","rule"],["반론과 기각 조건","counterargument"],["다음 검증","next_check"],["별도 수요 조사","demand"]].map(
      ([label,key])=>`<h3>${label}</h3><p>${h(p[key])}</p>`).join("")}
    <p class="caption">검증 전 예시입니다. 신상품 개발에서 가설을 수정하고 초안으로 저장할 수 있습니다.</p>
    <button class="primary" data-desk="proposal">${icon("flask")} 이 가설로 아이디어 작성</button></section>`;
}

function sourceLink(f,role,label){
  const item=f.sources.find(s=>s.role===role);
  return item?external(item.url,label):"원문 미확인";
}

function sources(){
  const names={overview:"상품 개요",product:"상품 정보",nav:"일별 기준가격",distributions:"분배금",
    basket:"설정 바스켓",issuer_chart:"운용사 수익률 차트",prospectus:"투자설명서"};
  return `<section class="card page">
    ${heading("공시 원문과 검증 이력")}
    <p>${h(fund.name)} · ${h(fund.isin)} · ${h(fund.date)} 기준</p>
    ${table(["ACE 자료","수집 시각 (KST)","출처"],fund.sources.map(s=>`<tr><td>${h(names[s.role]||s.role)}</td>
      <td>${kst(s.retrieved_at)}</td><td>${external(s.url,"원문 보기")}</td></tr>`).join(""))}
    <h3>근거 자료</h3>
    <dl>${detail("연구 기준 시각 (KST)",kst(data.as_of))}
    ${detail("공시 실행 ID",h(data.run_id))}${detail("시세 자료판",h(fund.market_snapshot_id))}
    ${detail("시세 검증 ID",h(fund.audit_id))}
    ${detail("NAV 수록",fund.nav.length+"건")}
    ${detail("NAV 누락",fund.missing_nav.length?h(fund.missing_nav.join(", ")):"없음")}
    ${detail("종가 대조",fund.nav.filter(r=>finite(r.close)).length+" / "+fund.nav.length+"건")}
    ${detail("거래량 확인",fund.nav.filter(r=>finite(r.volume)).length+" / "+fund.nav.length+"건")}</dl>
    <p>운용사 수집 시각은 최초 공개 시각과 다를 수 있습니다. 과거 자료로 재구성한 연구 화면입니다.</p>
    <p class="caption">종가는 ACE 공시와 등록 시세가 일치한 날만 표시합니다. 거래량이 0인 날에는 체결 가격을 표시하지 않습니다. 일봉은 분할과 분배금을 반영하지 않은 시장가격입니다. 지수 추적 오차는 별도 검증이 필요합니다.</p>
    <button class="outline" data-desk="filings">공시 검색 ${icon("right",16)}</button>
  </section>`;
}
