const strategySeries=study=>[
  ["basket","바스켓","mint"],["seeds","대표 종목","blue"],
  ["equal","동일비중","purple"],["spy",study.benchmark||"SPY","warn"]
];

function strategyEvidence(study){
  const {metrics,growth:g,concentration:c}=study;
  const labels=strategySeries(study);
  const sessions=study.market==="asia"?"공통 거래일":"거래일";
  const seedLabels=study.seeds.map(symbol=>{
    const name=study.seed_names[symbol];
    return name&&name!==symbol?name+" ("+symbol+")":symbol;
  });
  const held=study.contributions.filter(r=>r.weight>0).sort((a,b)=>b.weight-a.weight);
  const names=held.slice(0,8).map(r=>r.name+" ("+r.symbol+") "+weight(r.weight));
  const stats=[
    ["누적 수익률",signed(metrics.basket.total_return*100)+"%",tone(metrics.basket.total_return,0)],
    ["연환산 추적오차",weight(metrics.basket.tracking_error)],
    ["대표 종목 비중",weight(c.seed_weight)],
    ["상위 3종목 비중",weight(c.top3)],
    ["편도 회전율 (분기 리밸런싱)",weight(metrics.basket.turnover)]
  ];
  const series=labels.map(([key,label,color])=>{
    const m=metrics[key];
    return `<tr><td><i class="strategy-key" style="--series:var(--${color})"></i>${h(label)}</td>
      <td class="${tone(m.total_return,0)}">${signed(m.total_return*100)}%</td>
      <td>${weight(m.volatility)}</td><td>${weight(m.max_drawdown)}</td><td>${weight(m.tracking_error)}</td></tr>`;
  }).join("");
  return `<div class="strategy-print holdings">편입 비중　${names.map(v=>`<span>${h(v)}</span>`).join(" · ")}${held.length>8?" 외 "+(held.length-8)+"종목":""}</div>
    <div class="strategy-basis">${h(study.start)} – ${h(study.as_of)} · <span title="${sessions} 수익률 ${study.window}개">${h(data.themeLabels[study.window])}</span> · 선정 구간 모의 성과 · ${h(study.currency||"USD")} · 비용 차감 전
      ${study.market&&study.market!=="us"?`<br>${h(study.universe_label)} · ${h(study.basis)} · 분기 첫 ${sessions} 종가에 비중 조정`:""}</div>
    <dl class="strategy-stats">${stats.map(([key,value,cls])=>`<div><dt>${key}</dt><dd class="${cls||""}">${value}</dd></div>`).join("")}</dl>
    <div class="strategy-evidence">
      <div>
        <div class="strategy-legend"><strong>누적 수익률</strong>${labels.map(([key,label,color])=>`<button type="button" data-strategy-series="${key}" aria-pressed="true"><i class="strategy-key" style="--series:var(--${color})"></i>${h(label)}</button>`).join("")}</div>
        <div class="strategy-chart" role="slider" tabindex="0" aria-label="일별 누적 수익률" aria-valuemin="0" aria-valuemax="${g.dates.length-1}">
          <svg viewBox="0 0 1000 200" preserveAspectRatio="none" aria-hidden="true"></svg>
          <div class="strategy-axis" aria-hidden="true"></div>
          <div class="strategy-cursor" hidden></div>
          <div class="strategy-tip" aria-hidden="true" hidden></div>
        </div>
        <div class="strategy-dates">${[0,.25,.5,.75,1].map(part=>{
          const date=g.dates[Math.round((g.dates.length-1)*part)];
          return `<span style="left:${part*100}%">${h(study.window<126?date.slice(5):date.slice(0,7))}</span>`;
        }).join("")}</div>
      </div>
      <div><div class="strategy-scroll">
        <table aria-label="모의 성과 비교"><thead><tr><th>구분</th><th>누적 수익률</th><th>변동성</th><th>최대 낙폭</th><th>추적오차</th></tr></thead>
          <tbody>${series}</tbody></table></div>
        <div class="strategy-note">변동성·추적오차 연환산 · 추적 기준은 대표 종목 동일비중</div>
        <div class="strategy-note">대표 종목　${h(seedLabels.join(" · "))}</div>
      </div>
    </div>`;
}

function strategyContributions(study){
  const months=[1,3,6,12].filter(n=>21*n<study.window);
  const full=data.themeLabels[study.window];
  const metric=(change,vol)=>finite(change)&&finite(vol)?
    `<span class="${tone(change,0)}">${signed(change*100)}%</span> <small>(${weight(vol)})</small>`:"—";
  const rows=[...study.contributions].sort((a,b)=>b.contribution-a.contribution).map(m=>`
    <tr><td>${h(m.name)} <small>(${h(m.symbol)})</small> ${m.seed?pill("대표","blue"):""}</td>
      <td>${weight(m.weight)}</td><td class="${tone(m.contribution,0)}">${points(m.contribution)}</td>
      ${months.map(n=>`<td>${metric(m["change_"+n+"m"],m["vol_"+n+"m"])}</td>`).join("")}
      <td>${metric(m.change,m.volatility)}</td></tr>`).join("");
  const total=points(study.metrics.basket.total_return-study.residual);
  return `<details class="strategy-attribution"><summary>종목별 기여도 · ${num(study.concentration.count,0)}개</summary>
    <div class="strategy-note">선정 기간 기여도 · 기간별 수익률 (연환산 변동성)</div>
    <div class="strategy-scroll" tabindex="0"><table aria-label="종목별 수익 기여도">
      <thead><tr><th>종목</th><th>목표 비중</th><th>기여도</th>${months.map(n=>`<th>${n}개월</th>`).join("")}<th>${h(full)}</th></tr></thead>
      <tbody>${rows}</tbody>
      <tfoot><tr><td>합계</td><td>100%</td><td>${total}</td><td colspan="${months.length+1}"></td></tr></tfoot>
    </table></div></details>`;
}

function strategyPage(ctx,r){
  const {study,brief:b}=r;
  const notes=items=>`<dl class="strategy-notes">${items.filter(p=>p.text).map(p=>
    `<div><dt>${h(p.label)}</dt><dd>${h(p.text)}</dd></div>`).join("")}</dl>`;
  return `<article class="strategy-page card" aria-label="전략 연구 요약">
    <div class="strategy-print imprint">Tuna Farm　/　전략 연구</div>
    <div class="strategy-head">
      <div><h2>${h(r.title)}</h2><span>${h(r.version)}차</span>${pill("검토 전","gold")}</div>
      <div class="strategy-actions">
        <button type="button" class="outline" data-build-idea="${h(r.id)}" data-build-version="${h(r.version)}">${r.basket?"바스켓 수정":"SVD 종목 발굴"}</button>
        ${timingIdeaLink(r)}
        ${study?'<button type="button" class="outline" data-strategy-print>인쇄</button>':""}
      </div>
    </div>
      ${atlasOriginLink(r.basket?.atlas_origin)}
      ${b?.headline?`<p class="strategy-lead">${h(b.headline)}</p>`:""}
    ${b?.points?.length?notes(b.points):""}
    ${study?strategyEvidence(study):`<p class="strategy-error">${h(r.study_error||"모의 성과 산출 전")}</p>`}
    ${b?.risk?notes([{label:"위험",text:b.risk}]):""}
    <dl class="strategy-blanks">${[["outlook","시장 전망"],["demand","투자자 수요"],["differentiation","상품 차별점"]].map(([key,label])=>
      `<div><dt>${label}</dt><dd data-brief="${key}">${h(b?.[key]||"")}</dd></div>`).join("")}</dl>
    ${study?strategyContributions(study)+`<div class="strategy-print study-source">${h(study.basis||"미국 주식·ETF 수정종가")}　·　자료판 ${h(study.snapshot.split(":").map(part=>part.slice(0,12)).join(":"))}　·　${h(r.id)}</div>`:""}
  </article>`;
}

function bindStrategy(root,ctx){
  const page=$(".strategy-page",root),g=ctx.overview.selected?.study?.growth;
  if(!page||!g) return;
  const plot=$(".strategy-chart",page),svg=$("svg",plot),axis=$(".strategy-axis",plot);
  const tip=$(".strategy-tip",plot),cursor=$(".strategy-cursor",plot);
  const labels=strategySeries(ctx.overview.selected.study);
  const last=g.dates.length-1,shown=new Set(labels.map(([key])=>key));
  let current=last;
  function focusDay(i,show=true){
    current=Math.min(last,Math.max(0,i));
    const active=labels.filter(([key])=>shown.has(key));
    const values=active.map(([key,label,color])=>[label,color,signed(g[key][current]-100)+"%"]);
    const date=g.dates[current],x=100*current/last;
    plot.setAttribute("aria-valuenow",current);
    plot.setAttribute("aria-valuetext",[date,...values.map(([label,,value])=>label+" "+value)].join(", "));
    cursor.hidden=tip.hidden=!show;
    if(!show) return;
    cursor.style.left=x+"%";
    tip.style.left=x>50?"auto":x+"%";
    tip.style.right=x>50?(100-x)+"%":"auto";
    tip.innerHTML=`<strong>${h(date)}</strong>${values.map(([label,color,value])=>`<div>
      <i class="strategy-key" style="--series:var(--${color})"></i>${h(label)}<b>${value}</b></div>`).join("")}`;
  }
  function draw(){
    const active=labels.filter(([key])=>shown.has(key));
    const all=active.flatMap(([key])=>g[key]);
    const min=Math.min(...all),max=Math.max(...all);
    const margin=Math.max(.5,.05*(max-min)),lo=min-margin,hi=max+margin;
    const y=value=>200*(hi-value)/(hi-lo);
    const step=10**Math.floor(Math.log10((hi-lo)/3));
    const tick=[1,2,2.5,5,10].find(x=>x*step>=(hi-lo)/5)*step;
    const ticks=[];
    for(let i=Math.ceil((lo-100)/tick);i<=(hi-100)/tick;i++) ticks.push(i*tick||0);
    axis.innerHTML=ticks.map(v=>`<span style="top:${y(100+v)/2}%">${num(v,Number.isInteger(tick)?0:2)}%</span>`).join("");
    svg.innerHTML=ticks.map(v=>`<path d="M0 ${y(100+v)}H1000" stroke="var(--${v===0?"border":"line"})"/>`).join("")+
      active.reverse().map(([key,,color])=>{
        const d=g[key].map((v,i)=>`${i?"L":"M"}${(1000*i/last).toFixed(2)} ${y(v).toFixed(2)}`).join("");
        return `<path d="${d}" stroke="var(--${color})" stroke-width="${key==="basket"?2.3:1.5}" fill="none" vector-effect="non-scaling-stroke"/>`;
      }).join("");
    focusDay(current,false);
  }
  for(const button of page.querySelectorAll("[data-strategy-series]")){
    button.onclick=()=>{
      const key=button.dataset.strategySeries;
      if(shown.size===1&&shown.has(key)) return;
      if(shown.has(key)) shown.delete(key);
      else shown.add(key);
      button.setAttribute("aria-pressed",shown.has(key));
      draw();
    };
  }
  plot.onpointermove=plot.onpointerdown=e=>{
    const box=plot.getBoundingClientRect();
    focusDay(Math.round(last*(e.clientX-box.left)/box.width));
  };
  plot.onfocus=()=>focusDay(current);
  plot.onblur=plot.onpointerleave=()=>focusDay(current,false);
  plot.onkeydown=e=>{
    const days={ArrowLeft:current-1,ArrowDown:current-1,ArrowRight:current+1,ArrowUp:current+1,
      PageDown:current-21,PageUp:current+21,Home:0,End:last,Escape:current};
    if(!Object.hasOwn(days,e.key)) return;
    e.preventDefault();
    focusDay(days[e.key],e.key!=="Escape");
  };
  $("[data-strategy-print]",page).onclick=()=>window.print();
  draw();
}
