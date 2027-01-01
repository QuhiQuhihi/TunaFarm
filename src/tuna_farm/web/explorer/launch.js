// One outcome per level. The combined case always measures the selected basket.
const launchWhen=delay=>delay===0?"지금":delay+"개월 후";
const launchBest=r=>r?.rows.find(row=>row.delay===r.best);
const launchReturn=v=>finite(v)?signed(v*100,2)+"%":"—";
function launchDecision(d,ui){
  const a=d.launch,b=d.basket;
  if(!a) return timingSummary(d);
  const basket=d.basket_requested;
  const names={combined:"종합",basket:"바스켓",sector:d.reports[1][0].replace(" 국면",""),market:"시장"};
  const label={combined:b.name||"선택 바스켓",basket:b.name||"선택 바스켓",
    market:"미국 대형주 (SPY)",sector:d.names[d.symbol]+" ("+d.symbol+")"};
  const keys=[...(basket?["combined","basket"]:[]),...(d.symbol==="SPY"?[]:["sector"]),"market"];
  const level=keys.includes(ui.launchLevel)?ui.launchLevel:a.focus;
  const main=a.levels[a.focus],top=launchBest(main),base=main.rows[0];
  const title=top?launchWhen(top.delay)+(basket?" 출시 우선 검토":" 시장 여건 우세"):main.rows.length?"출시 시점 경합":"출시 판단 보류";
  const alternative=top?.delay===0?main.rows.find(r=>r.rank===2)||main.rows[1]:base;
  const dd=top?top.drawdown-alternative.drawdown:0;
  const ddText=Math.abs(dd)<.00005?"동일":num(Math.abs(dd)*100,2)+"%p "+(dd<0?"축소":"확대");
  const check=main.validation;
  const validation=!top?"":check.blocks<2?" · 예측력 미확인":check.edge<=0?" · 순차 검증에서 대기 효과 미확인":"";
  const reason=top?
    `${launchWhen(alternative.delay)} 대비 6개월 수익률 ${points(top.gain-alternative.gain)} · 최대 낙폭 ${ddText}`:
    main.reason||b.issues?.[0]||d.issues[0]||"바스켓 시세 확인 필요";
  const switches=keys.map(k=>{
    const report=a.levels[k],winner=launchBest(report);
    const when=winner?launchWhen(winner.delay):report.rows.length?"경합":"보류";
    const description=k==="combined"?report.context.map(v=>names[v]).join(" · "):label[k];
    return `<button data-scope="launchLevel" data-mode="${k}" aria-pressed="${k===level}">
      <span>${names[k]} ${icon("right",13)}</span><strong>${when}</strong><small>${h(description||"—")}</small>
    </button>`;
  }).join("");
  const jump=b.name?'<button class="desk-jump" data-theme-develop>전략 연구 '+icon("right",14)+'</button>':
    '<button class="desk-jump" data-theme-edit>바스켓 만들기 '+icon("right",14)+'</button>';
  const facts=top?`<div class="launch-facts">
    <div><small>6개월 수익률</small><b class="${tone(top.gain,0)}">${launchReturn(top.gain)}</b></div>
    <div><small>손실 확률</small><b>${timingPct(top.loss)}</b></div>
    <div><small>평균 최대 낙폭</small><b>${timingPct(top.drawdown)}</b></div>
  </div>`:"";
  const caveats=[...new Set([top&&top.gain<0?"모든 후보 중 낙폭을 반영한 최상위 안도 평균 손실":null,
    top&&main.reason,...d.issues,...(b.issues||[])].filter(x=>x&&x!==reason))];
  return `<section class="card launch-decision">
    <div class="launch-caption"><span>${h(label[a.focus])} · 국면 기준 모의${validation}</span>${jump}</div>
    <div class="launch-call"><div><h2>${title}</h2><p>${h(reason)}</p></div>${facts}</div>
    ${caveats.map(v=>`<p class="caption">${h(v)}</p>`).join("")}
    <div class="launch-switch" role="group" aria-label="판단 기준 선택">${switches}</div>
    ${timingIdentity(d)}
  </section>${launchComparison(d,level,names,ui)}`;
}

function launchComparison(d,key,names,ui){
  const a=d.launch,r=a.levels[key],best=launchBest(r);
  const scope=key==="combined"||key==="basket";
  const dates=a.dates;
  const b=d.basket;
  const title=boardHead(names[key]+" 기준 비교", "출시 후 6개월 · "+(scope?b.currency||"통화 미확인":"USD"),
    `<button class="desk-jump" data-timing-page="outlook">종합 전망 ${icon("right",14)}</button>`);
  const usdExcess=key!=="market"&&r.rows.some(v=>finite(v.excess));
  const report=d.reports[key==="market"?0:key==="sector"?1:2][1];
  const cell=(q)=>q?.label?h(q.label)+(q.month>0&&q.rank!==null?" "+timingRank(q):""):"—";
  const row=(label,fn)=>`<tr><th scope="row">${label}</th>${r.rows.map((p,i)=>`<td class="${p.delay===r.best?"pick":""}">${fn(p,i)}</td>`).join("")}</tr>`;
  const columns=r.rows.map((v,i)=>`<th scope="col" class="${v.delay===r.best?"pick":""}">${launchWhen(v.delay)}<small>${h(dates[i].start)}</small></th>`).join("");
  const rows= row("수익률",v=>`<b class="${tone(v.gain,0)}">${launchReturn(v.gain)}</b>`)+
    row("손실 확률",v=>timingPct(v.loss))+row("평균 최대 낙폭",v=>timingPct(v.drawdown))+
    (usdExcess?row("시장 대비",v=>points(v.excess)):"")+
    row("출시 전 등락",v=>v.delay?timingReturn(v.waiting):"—")+
    row(key==="combined"?"바스켓 국면":"출시 시점 국면",(_,i)=>`${cell(report?.points[i+2])}<small>${cell(report?.vol[i+2])}</small>`)+
    row("낙폭 차감 수익률",v=>`<strong>${launchReturn(v.score)}</strong>`);
  const peer=d.peer.points?.at(-1);
  const note=peer&&finite(peer.flow)?`${h(d.peer.name)} · ${h(peer.date)} · ${signed(peer.flow/1e8,1)}억원`:"—";
  const stats=r.validation;
  return `<section class="card launch-comparison" data-level="${key}">
    ${title}
    ${r.rows.length?`<div class="launch-scroll" tabindex="0"><table aria-label="출시 시점별 모의 성과">
      <thead><tr><th scope="col">출시 시점</th>${columns}</tr></thead><tbody>${rows}</tbody></table></div>`:""}
    ${r.reason&&key!==a.focus?`<p class="caption">${h(r.reason)}</p>`:""}
    <div class="launch-explain"><span>${r.cases}개 사례 · 비중첩 ${r.blocks}개</span>
      <button class="desk-jump" data-timing-page="analysis" data-month="${Math.max(1,dates.findIndex(v=>v.delay===best?.delay))}">타이밍 분석 ${icon("right",14)}</button></div>
    <details class="screen-basis"><summary>산출 기준과 검증</summary>
      <p>과거 같은 출발점에서 지금과 1·3·6·12개월 후에 각각 출시한 뒤 6개월간 보유한 결과. 현재와 유사한 국면을 더 크게 반영한 평균 수익률에서 평균 최대 낙폭을 뺀 값이 높은 순서.</p>
      <p>손실 확률은 수익률이 음수인 사례의 가중 비율. 출시 전 등락은 기다리는 동안의 가격 변화. 출시 시점 국면은 해당 시점의 추세와 변동성 전망.</p>
      ${key==="combined"?"<p>종합 판단은 시장·선택 섹터 또는 지수·바스켓 중 관측 가능한 국면을 함께 반영한 바스켓 성과 기준.</p>":""}
      ${scope?`<p>${h(b.stage||"")} · ${h(b.basis||"")}${b.theme_basket&&!b.experiment_id?" · 선정 종목 고정":""}</p>`:""}
      <p>각 과거 시점까지 확인된 자료로 다시 선택한 결과 · ${stats.n}건 중 비중첩 ${stats.blocks}건 · 즉시 출시 대비 낙폭 차감 수익률 차이 ${points(stats.edge)}</p>
      <p>${dates.map(v=>`${launchWhen(v.delay)}　${h(v.start)} ~ ${h(v.end)}`).join("<br>")}</p>
    </details>
  </section>
  ${d.basket_requested?`<section class="card launch-checks"><div><small>경쟁 ETF 1개월 순유입 추정</small>${note}</div>
    <div><small>상품 수요</small>미검증</div><div><small>운용 가능성</small>${h(b.feasibility||"확인 필요")}</div></section>`:""}`;
}
