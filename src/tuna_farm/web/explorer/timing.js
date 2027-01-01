// The workspace receives only aggregate calculations. The evidence iframe stays inert.
function timingNav(page){
  return [["launch","출시 판단"],["outlook","종합 전망"],["analysis","타이밍 분석"]].map(([k,v])=>
    `<button data-timing-page="${k}" ${page===k?'aria-current="page"':""}>${v}</button>`).join("");
}

function timingFilters(widget,shared,values){
  const fields=Object.fromEntries(widget.params.map(p=>[p.paramName,p]));
  const control=k=>fieldControl(fields[k],k==="experiment_id"?shared.experiment_id:values[k]??fields[k].value);
  return `<form id="workFilters" class="timing-filters" autocomplete="off">
    ${control("timing_symbol")}${control("timing_peer")}${control("timing_date")}
    ${shared.idea_id?control("experiment_id")+control("timing_method"):""}
    <div><button type="submit" class="outline">${icon("search",15)}조회</button>
    <button type="button" class="link" data-clear>초기화</button></div>
    <span class="pending" role="status"></span></form>`;
}

function timingChoices(d){
  if(!d) return;
  const b=d.basket;
  for(const [field,keys,hint] of [["experiment_id",b.experiments,b.theme_basket?"테마 바스켓":"실험 선택"],["timing_method",b.methods,b.method_id||"방법론 선택"]]){
    const input=$(`#workFilters [name="${field}"]`);
    if(!input) continue;
    if(!keys?.length){
      if(b.theme_basket&&!input.value) input.closest(".work-field").hidden=true;
      continue;
    }
    const picker=document.createElement("select");
    picker.name=field;
    picker.add(new Option(field==="timing_method"&&b.method_id?"기본 방법론 · "+b.method_id:hint,""));
    for(const k of keys) picker.add(new Option(k,k));
    picker.value=input.value;
    input.replaceWith(picker);
  }
  const stamp=document.createElement("span");
  stamp.className="work-date";
  stamp.innerHTML=icon("calendar",16)+h(d.as_of);
  $(".work-actions").before(stamp);
}

const timingPct=(n,prec=1)=>finite(n)?num(n*100,prec)+"%":"—";
const timingProbability=n=>n>.999?">99.9%":n<.001?"<0.1%":timingPct(n);
const timingReturn=n=>finite(n)?signed(n*100,1)+"%":"—";
const timingMark=(v,digits=2)=>finite(v)?`<b class="${tone(v,0)}">${signed(v,digits)}</b>`:"—";
const timingColor=(key,index)=>index===null?"muted":"state-"+(key==="trend"||!index?index:2);
const timingRank=q=>q?.probs&&q.rank!==null?timingPct(q.probs[q.rank],0):"";
function timingValue(q,key){
  if(!finite(q?.value)) return "—";
  if(key==="breadth") return q.value+(q.value===q.high?"":"~"+q.high)+"/11";
  return key==="vol"?timingPct(q.value):timingReturn(q.value);
}

function timingIdentity(d){
  const b=d.basket,focus=b.theme_basket?.members;
  return b.name?`<div class="timing-ident"><span title="${h(b.idea_id)}">${h(b.name)} · ${b.version}차</span>
      ${focus&&!b.experiment_id?`<span>${b.theme_basket.weights?.filter(w=>w>0).length??focus.length}종목 · ${h(b.stage||"")} · 비용 전 모의</span>`:[b.experiment_id,b.method_id,b.stage,b.currency,b.hedge_policy].filter(Boolean).map(h).join(" · ")}
      ${focus&&!b.experiment_id&&finite(b.theme_basket.tracking_error)?`<span title="${h(b.theme_basket.start)} ~ ${h(b.theme_basket.as_of)} · 연환산">${b.theme_basket.method==="stock_pc1_quarterly"?"선정 시 추적오차":"저장 당시 추적오차"} ${timingPct(b.theme_basket.tracking_error,2)}</span>`:""}
      ${b.end&&b.end!==d.as_of&&b.end>=d.start&&b.end<=d.latest?`<button class="link" data-basket-day="${h(b.end)}">${h(b.end)}로 조회</button>`:""}
      <button class="link" data-theme-edit>${focus?"바스켓 수정":"종목 연결"}</button>
      ${focus?`<details><summary>구성 종목</summary>${b.theme_basket.seeds?`대표 종목　${h(b.theme_basket.seeds.join(", "))}<br>`:""}${focus.map((m,i)=>h(m.name)+" ("+h(m.symbol)+") "+timingPct(b.theme_basket.weights?.[i]??1/focus.length,2)).join(" · ")}<br>${h(b.idea_id)} · 선정일 ${h(b.theme_basket.as_of)}</details>`:""}
    </div>`:"";
}

function timingSummary(d){
  const b=d.basket;
  const report=d.reports[d.basket_requested?2:0][1];
  const who=d.basket_requested?b.name||"바스켓":"미국 대형주 (SPY)";
  const cards=d.headings.slice(3).map((label,i)=>{
    const trend=report?.points[i+3],v=report?.vol[i+3];
    return `<button type="button" data-timing-page="analysis" data-month="${i+1}">
      <span class="period-title">${label} ${icon("right",13)}</span>
      <strong class="${timingColor("trend",trend?.rank??null)} ${trend?.status||""}">${h(trend?.label||"—")} ${timingRank(trend)}</strong>
      <span class="${v?.status||""}">${h(v?.label||"변동성 —")} ${timingRank(v)}</span>
    </button>`;
  });
  return `<section class="card timing-conclusion">
    ${boardHead("국면 전망",who,b.name?`<button class="desk-jump" data-theme-develop>전략 연구 ${icon("right",14)}</button>`:`<button class="desk-jump" data-theme-edit>바스켓 만들기 ${icon("right",14)}</button>`)}
    <div class="conclusion-line">${cards.join("")}</div>
    ${timingIdentity(d)}
    ${d.issues.map(v=>`<p class="caption">${h(v)}</p>`).join("")}
  </section>`;
}

function timingState(d,q,key,second){
  const items=[[key,q],...(second?[["vol",second]]:[])];
  const title=items.map(([axis,p])=>{
    if(!p.probs) return axis==="credit"?d.credit.reason||p.reason:p.reason;
    if(p.month<=0) return p.label+" "+timingValue(p,axis);
    return d.axes[axis].map((s,j)=>s+" "+timingProbability(p.probs[j])).join(" · ")+(p.reason?" · "+p.reason:"");
  }).join("\n");
  const html=items.map(([axis,p],i)=>{
    if(!p?.probs) return "<span class='muted'>—</span>";
    const n=p.month<=0?timingValue(p,axis):timingRank(p);
    return `<div class="${i?"secondary-state":""}"><strong class="${i?"":timingColor(axis,p.rank)} ${p.status}">${h(p.label)}</strong> <span>${h(n)}</span></div>`;
  });
  return `<td class="prob-cell" tabindex="0" title="${h(title)}" aria-label="${h(title)}">${html.join("")}</td>`;
}

function timingScrollTo(index){
  const grid=$(".timing-grid");
  if(!grid) return;
  const heads=grid.tHead.rows[0].cells;
  grid.parentElement.scrollLeft=heads[index].offsetLeft-heads[1].offsetLeft;
}

function timingOutlook(d){
  const b=d.basket, peer=d.peer, axis=d.reports[0][1].points, selected=d.basket_requested;
  const target=selected?d.reports[2][1]:d.reports[0][1];
  const row=(name,label,cells,css="")=>`<tr class="${css}"><th scope="row">${name}<small>${h(label)}</small></th>${cells}</tr>`;
  const heads=axis.map((q,i)=>`<th scope="col">${d.headings[i]}<small>${h(q.date)}</small></th>`).join("");
  const blank=(msg,n=7)=>`<td colspan="${n}" class="timing-empty"><span>${h(msg)}</span></td>`;
  const market=d.reports[0][1];
  const reportRows=[2,0,1].map(i=>{
    const [name,r]=d.reports[i];
    const legend=i===0?"미국 대형주 · SPY":i===1?d.names[d.symbol]+" · "+d.symbol:b.name||"신상품 개발";
    const content=r?r.points.map((q,j)=>timingState(d,q,"trend",r.vol[j])).join(""):
      blank(selected?b.issues?.[0]||"바스켓 시세 미확인":"바스켓 미선택");
    return row(h(name),legend,content,i===2?"basket-highlight":"");
  }).join("")+
    row("시장 참여","상승 섹터",market.breadth.map(q=>timingState(d,q,"breadth")).join(""))+
    row("위험 선호","HYG − VCSH 추정",market.credit.map(q=>timingState(d,q,"credit")).join(""));
  const returns=target?axis.map((_,i)=>{
    const q=target.points[i];
    if(i<3) return "<td>—</td>";
    return `<td title="${h(q.reason)}">${q.range?timingReturn(q.range[0])+" ~ "+timingReturn(q.range[1]):"—"}</td>`;
  }).join(""):blank("바스켓 수익률 산출 보류");
  const flows=peer.points?peer.points.map(p=>`<td title="${h(p.reason||"직전 한 달 · 상장좌수 증감 기준")}">
    ${finite(p.flow)?timingMark(p.flow/1e8,1)+"억":"보류"}<small>${h(p.date)}</small></td>`).join("")+blank("—",4):blank("—");
  const readiness=d.feasible.map((v,i)=>`<td class="timing-ready">${h(v||"—")}${v&&target?.points[i].date!==axis[i].date?`<small>${h(target?.points[i].date)}</small>`:""}</td>`).join("");
  const body=reportRows+row("기대 수익률 범위",selected?`바스켓 · ${b.currency||"확인 필요"}`:"미국 대형주 · USD",returns)+
    row("경쟁 상품 순유입",peer.name?peer.name+" · 추정":"직전 1개월 · 추정",flows)+
    row("투자자 관심도","",blank("미연결"))+
    row("운용 가능성","비용·유동성",selected?readiness+blank("—",4):blank("—"));
  const notes=[...new Set([...(b.issues||[]),...(d.reports[2][1]?.issues||[]),...(peer.issues||[]),...(d.credit.reason?[d.credit.reason]:[])])];
  return `<section class="card timing-outlook">
    ${boardHead("시장과 바스켓 전망","현재까지는 관측값 · 이후는 확률",`<button class="desk-jump" data-timing-page="analysis">타이밍 분석 ${icon("right",14)}</button>`)}
    <div class="timing-jumps" role="group" aria-label="전망표 시점 이동">
      <button class="desk-jump" data-timing-column="1">3개월 전</button>
      <button class="desk-jump" data-timing-column="3">현재</button>
      <button class="desk-jump" data-timing-column="5">3개월 후</button>
      <button class="desk-jump" data-timing-column="7">12개월 후</button>
    </div>
    <div class="timing-scroll" tabindex="0"><table class="timing-grid" aria-label="7시점 시장과 바스켓 전망">
    <thead><tr><th scope="col">분석 항목</th>${heads}</tr></thead><tbody>${body}</tbody></table></div>
    <div class="foot"><span>점선은 예측력 미확인　·　수익률 범위는 중간 80% 구간</span>
    ${notes.length?"<details><summary>확인 사항</summary>"+notes.map(h).join("<br>")+"</details>":""}</div>
    </section>`;
}

function timingAnalysis(d,ui){
  const index=Number(ui.month||1)+2;
  const horizons=d.headings.slice(3).map((k,i)=>[String(i+1),k]);
  const heading=boardHead("국면별 확률",d.reports[0][1].points[index].date,
    boardGroup("month",horizons,String(index-2)));
  const dimensions=[];
  function distribution(label,key,points){
    const current=points[2],q=points[index];
    dimensions.push({label,key,q});
    const names=d.axes[key];
    const bars=q.probs?names.map((name,i)=>{
      const share=q.probs[i],color=timingColor(key,i);
      return `<div class="odds-row ${q.rank===i?"likely":""}">
        <span>${h(name)}</span><div><i class="${color}" style="width:${100*share}%"></i></div><b>${timingPct(share)}</b></div>`;
    }).join(""):`<div class="caption">${h(key==="credit"&&d.credit.reason||q.reason)}</div>`;
    return `<div class="odds-block">
      <div class="odds-name"><b>${h(label)}</b><small>현재 ${h(current.label||"—")}　${h(timingValue(current,key))}</small></div>
      <div class="odds-bars">${bars}</div>
      <div class="odds-pick" title="${h(q.reason||"")}">
        <strong class="${timingColor(key,q.rank)} ${q.status}">${h(q.label||"—")}</strong>
        <small>${q.probs&&current.rank!==null?`국면 전환 ${timingPct(1-q.probs[current.rank])}`:""}</small></div>
    </div>`;
  }
  const lines=[2,0,1].map(i=>{
    const [label,r]=d.reports[i];
    if(!r) return "";
    const name=i===2?d.basket.name:i===1?d.names[d.symbol]+" ("+d.symbol+")":"미국 대형주 (SPY)";
    const prefix=label.replace(" 국면","");
    return `<div class="odds-panel ${i===2?"focus":""}"><h3>${h(name)}</h3>
      ${distribution(prefix+" 방향","trend",r.points)}${distribution(prefix+" 변동성","vol",r.vol)}</div>`;
  }).join("");
  const market=d.reports[0][1];
  const structure=`<div class="odds-panel"><h3>시장 참여와 위험 선호</h3>
    ${distribution("상승 섹터","breadth",market.breadth)}
    ${distribution("위험 선호 추정","credit",market.credit)}
    <div class="caption">미국 회사채 ETF 수익률 차이 · 하이일드(HYG) − 단기 투자등급(VCSH)</div></div>`;
  const line=v=>finite(v)?num(v,3):"—";
  const validation=dimensions.map(({label,q})=>{
    const v=q.validation;
    return `<tr><td>${h(label)}</td><td>${q.pairs||"—"}</td><td>${v.n??"—"} / ${v.independent??"—"}</td>
      <td>${line(v.error)}</td><td>${line(v.baseline)}</td><td>${line(v.persistence)}</td><td>${h(q.reason||"기준 충족")}</td></tr>`;
  }).join("");
  return `<section class="card timing-analysis">${heading}
    ${d.basket_requested&&!d.reports[2][1]?note(d.basket.issues?.[0]||"바스켓 시세 미확인"):""}
    ${lines}${structure}
    <div class="foot">점선은 예측력 미확인　·　국면 전환은 현재와 다른 국면일 확률</div>
    <details class="screen-basis timing-validation"><summary>예측력 비교 · ${d.headings[index]}</summary>
      ${table(["구분","과거 사례","평가 / 비중첩","브라이어 점수","과거 빈도","상태 지속","판정"],validation,"timing-scroll")}
      <p>각 예측 시점까지 결과가 확인된 월별 사례로 추정. 브라이어 점수가 낮을수록 오차가 작음.</p>
      ${d.basket.theme_basket&&!d.basket.experiment_id?"<p>바스켓은 선정 종목과 목표 비중을 과거에도 동일하게 적용한 모의 결과.</p>":""}
    </details>
    <details class="screen-basis"><summary>국면 분류와 예측 기준</summary>
      <p>방향 · 3개월 수익률이 횡보 구간을 벗어나면 상승 또는 하락. 횡보 폭은 3개월 변동성의 0.75배로 계산하고 한쪽 폭은 3~10%로 제한.</p>
      <p>변동성 · 최근 1개월 연환산 변동성이 직전 12개월 중앙값을 웃돌면 고변동.</p>
      <p>시장 참여 · 미국 11개 섹터 중 최근 1개월 상승한 섹터가 6개 이상이면 참여 우세. 일부 누락 시 가능한 범위 표시.</p>
      <p>위험 선호 · ${h(d.credit.label)}가 양수면 리스크 온. ${h(d.credit.faq)}</p>
      <p>과거 월별 사례 중 현재와 유사한 국면에 더 큰 비중을 부여해 각 시점의 국면을 별도로 추정.</p></details>
    </section>`;
}

function timingCards(info,ui){
  if(!info?.timing) return note(info?.timing_error||"시장 자료를 확인하세요.");
  const d=info.timing;
  if(ui.timingPage==="launch") return launchDecision(d,ui);
  if(ui.timingPage==="analysis") return timingAnalysis(d,ui);
  return timingSummary(d)+timingOutlook(d)+regimeChart(d,ui);
}
