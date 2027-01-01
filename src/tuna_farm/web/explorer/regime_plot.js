// Shared calendar range, one independent filtered history per series. No network on gestures.
const regimeRanges=[[5,"1주"],[21,"1개월"],[63,"3개월"],[126,"6개월"],[252,"12개월"],[0,"전체"]];
function regimeChart(d,ui){
  const available=[2,0,1].filter(i=>d.reports[i][1]?.history.length>1);
  if(!available.length) return "";
  const k=available.find(x=>"series"+x===ui.regime)??available[0];
  const label=k===2?d.basket.name:k===0?"미국 대형주 · SPY":d.names[d.symbol]+" · "+d.symbol;
  const options=available.map(i=>["series"+i,d.reports[i][0]]);
  return `<section class="card regime-chart" data-series="${k}">
    ${boardHead("국면 추이",label,boardGroup("regime",options,"series"+k))}
    <div class="regime-tools">
      <div class="timing-key" role="group" aria-label="국면 강조">${d.states.map((s,i)=>
        `<button type="button" data-band="${i}" aria-pressed="${ui.highlight===i}" title="${s} 구간 강조"><i class="state-${i}"></i>${h(s)}</button>`).join("")}</div>
      <div class="group" role="group" aria-label="차트 기간">${regimeRanges.map(([v,label])=>choice("horizon",v,label,false)).join("")}</div>
    </div>
    <div class="regime-legend"><span class="regime-reading"></span>
      <span class="regime-interval"></span></div>
    <div class="regime-zone" tabindex="0" role="group" aria-label="국면 차트, 시작 100. 방향키로 날짜 이동, 클릭으로 고정, 드래그로 확대, Escape로 복원">
      <svg class="regime-plot" viewBox="0 0 1000 200" preserveAspectRatio="none" width="100%" role="img" aria-label="국면별 지수 추이"></svg>
      <div class="regime-y"></div>
      <div class="regime-brush" hidden></div><div class="regime-guide" hidden><i></i></div>
      <aside class="regime-tip" hidden></aside>
    </div>
    <div class="regime-axis"></div>
    <div class="regime-foot"><span>클릭 고정　·　드래그 확대</span>
      <button type="button" class="link" data-unpin hidden>고정 해제</button>
      <button type="button" class="link" data-back-range hidden>이전 구간</button>
      <button type="button" class="link" data-home-range hidden>전체 보기</button></div>
  </section>`;
}

function attachRegimePlot(ctx){
  const root=$(".regime-chart");
  if(!root) return;
  const {ui}=ctx,d=ctx.overview.timing;
  const history=d.reports[Number(root.dataset.series)][1].history;
  const zone=$(".regime-zone",root),svg=$("svg",zone),guide=$(".regime-guide",zone);
  const brush=$(".regime-brush",zone),tip=$(".regime-tip",zone);
  const ranges=ui.chartRanges??=[{length:0}];
  let rows,values,low,high,pos,drag;
  const x=i=>(i+.5)/rows.length;
  const y=v=>(high-v)/(high-low);
  const index=e=>{
    const box=zone.getBoundingClientRect();
    return Math.max(0,Math.min(rows.length-1,Math.floor((e.clientX-box.left)*rows.length/box.width)));
  };
  function inspect(i,visible=true){
    pos=Math.min(rows.length-1,Math.max(0,i));
    const [date,,state,facts]=rows[pos],v=values[pos];
    const mark=finite(v)?`<b class="state-${state}">${h(d.states[state])}</b>　${num(v,2)}　${timingMark(v-100)}%`:"관측 없음";
    $(".regime-reading",root).innerHTML=`${h(date)}　${mark}`;
    $("[data-unpin]",root).hidden=!ui.chartPin;
    guide.hidden=tip.hidden=!visible;
    if(!visible) return;
    guide.style.left=(100*x(pos))+"%";
    const dot=$("i",guide);
    dot.hidden=!finite(v);
    if(finite(v)) dot.style.top=(100*y(v))+"%";
    tip.innerHTML=`<b>${h(date)}　${ui.chartPin?"고정":""}</b>`+(facts?
      [["3개월 수익률",timingReturn(facts[0])],["변동성",timingPct(facts[1])],
       ["상승 섹터",timingValue({value:facts[2],high:facts[4]},"breadth")]].map(([label,value])=>
        `<div class="chance"><span>${label}</span><b>${value}</b></div>`).join(""):"<div>공통 종가 없음</div>");
    const w=zone.clientWidth,tw=tip.offsetWidth,px=w*x(pos);
    tip.style.left=Math.max(0,Math.min(w-tw,px>w/2?px-tw-14:px+14))+"px";
    tip.style.top=w<460&&finite(v)&&y(v)<.5?"auto":"6px";
    tip.style.bottom=tip.style.top==="auto"?"6px":"auto";
  }
  function draw(){
    const range=ranges.at(-1);
    rows=range.from?history.filter(r=>r[0]>=range.from&&r[0]<=range.to):range.length?history.slice(-range.length-1):history;
    // A shorter series may not have been live during the brushed interval.
    const missing=rows.length<2||!rows.some(r=>finite(r[1]));
    if(missing) rows=history;
    const origin=rows.find(r=>finite(r[1]))[1];
    values=rows.map(r=>finite(r[1])?r[1]/origin*100:null);
    const valid=values.filter(finite);
    const min=Math.min(...valid),max=Math.max(...valid),pad=Math.max(.15,(max-min)*.09);
    high=max+pad;low=min-pad;
    let bands="",line="",move=true,dots="";
    for(let i=0;i<rows.length;){
      const state=rows[i][2];
      let end=i+1;
      while(end<rows.length&&rows[end][2]===state) end++;
      if(state!==null){
        const alpha=ui.highlight==null ? .20 : ui.highlight===state ? .4 : .025;
        bands+=`<rect class="state-${state}" x="${1000*i/rows.length}" y="0" width="${1000*(end-i)/rows.length}" height="200" fill="currentColor" opacity="${alpha}"/>`;
      }
      i=end;
    }
    for(let i=0;i<rows.length;i++){
      const v=values[i];
      if(!finite(v)){move=true;continue;}
      const a=(x(i)*1000).toFixed(2),b=(y(v)*200).toFixed(2);
      if(rows.length<12||(move&&!finite(values[i+1]))) dots+=`<path d="M${a} ${b}h0" stroke="currentColor" stroke-width="5" stroke-linecap="round" vector-effect="non-scaling-stroke"/>`;
      line+=(move?"M":"L")+a+","+b;
      move=false;
    }
    svg.innerHTML=`${bands}<path d="M0 50H1000 M0 100H1000 M0 150H1000" stroke="currentColor" stroke-opacity=".17" stroke-dasharray="4 4" fill="none"/>
      <path d="${line}" stroke="currentColor" stroke-width="1.8" vector-effect="non-scaling-stroke" stroke-linejoin="round" fill="none"/>${dots}`;
    $(".regime-y",root).innerHTML=[high,(high+low)/2,low].map(n=>`<span>${num(n,1)}</span>`).join("");
    const short=rows.length<95;
    const count=Math.min(5,rows.length);
    $(".regime-axis",root).innerHTML=Array.from({length:count},(_,i)=>{
      const label=rows[Math.round(i*(rows.length-1)/(count-1))][0];
      return `<span>${h(short?label.slice(5):label.slice(0,7))}</span>`;
    }).join("");
    $(".regime-interval",root).textContent=(missing?"선택 구간 없음 · 전체  ":"")+rows[0][0]+" ~ "+rows.at(-1)[0]+" · 시작 100";
    for(const btn of root.querySelectorAll("[data-horizon]")){
      btn.setAttribute("aria-pressed",String(Number(btn.dataset.horizon)===range.length));
    }
    $("[data-back-range]",root).hidden=ranges.length<2;
    $("[data-home-range]",root).hidden=range.length===0;
    const pinned=rows.findIndex(r=>r[0]===ui.chartPin);
    if(pinned===-1) delete ui.chartPin;
    inspect(pinned>=0?pinned:rows.length-1,pinned>=0);
  }
  function reset(){
    delete ui.chartPin;
    ranges.splice(0,ranges.length,{length:0});
    draw();
  }
  function zoom(a,b){
    if(b-a<1) return;
    delete ui.chartPin;
    ranges.push({from:rows[a][0],to:rows[b][0]});
    draw();
  }
  root.querySelectorAll("[data-horizon]").forEach(btn=>btn.onclick=()=>{
    const n=Number(btn.dataset.horizon);
    if(!n) return reset();
    delete ui.chartPin;
    ranges.splice(1,ranges.length,{length:n});
    draw();
  });
  root.querySelectorAll("[data-band]").forEach(btn=>btn.onclick=()=>{
    const k=Number(btn.dataset.band);
    ui.highlight=ui.highlight===k?null:k;
    for(const b of root.querySelectorAll("[data-band]")) b.setAttribute("aria-pressed",String(Number(b.dataset.band)===ui.highlight));
    draw();
  });
  $("[data-home-range]",root).onclick=reset;
  $("[data-back-range]",root).onclick=()=>{if(ranges.length>1) ranges.pop();delete ui.chartPin;draw();};
  $("[data-unpin]",root).onclick=()=>{delete ui.chartPin;inspect(rows.length-1,false);};
  zone.onpointerdown=e=>{
    if(e.button!==0||!e.isPrimary) return;
    zone.setPointerCapture(e.pointerId);
    drag={start:index(e),px:e.clientX,id:e.pointerId};
  };
  zone.onpointermove=e=>{
    if(!e.isPrimary) return;
    const i=index(e);
    if(!drag){if(!ui.chartPin) inspect(i);return;}
    if(Math.abs(e.clientX-drag.px)<6||drag.start===i) {brush.hidden=true;return;}
    tip.hidden=guide.hidden=true;
    brush.hidden=false;
    brush.style.left=(100*Math.min(drag.start,i)/rows.length)+"%";
    brush.style.width=(100*(Math.abs(drag.start-i)+1)/rows.length)+"%";
    $(".regime-reading",root).textContent=rows[Math.min(drag.start,i)][0]+" ~ "+rows[Math.max(drag.start,i)][0];
  };
  zone.onpointerup=e=>{
    if(!drag||e.pointerId!==drag.id) return;
    const i=index(e),a=drag.start,dist=Math.abs(e.clientX-drag.px);
    drag=null;brush.hidden=true;
    if(dist>=6&&a!==i) return zoom(Math.min(a,i),Math.max(a,i));
    if(ui.chartPin===rows[i][0]){delete ui.chartPin;inspect(i,false);}
    else {ui.chartPin=rows[i][0];inspect(i);}
  };
  zone.onpointercancel=()=>{drag=null;brush.hidden=true;draw();};
  zone.onpointerleave=()=>{if(!drag&&!ui.chartPin) inspect(rows.length-1,false);};
  zone.ondblclick=reset;
  zone.onkeydown=e=>{
    const key=e.key;
    if(!["ArrowLeft","ArrowRight","Home","End","Enter","Escape","+","-"].includes(key)) return;
    e.preventDefault();
    if(key==="Escape"){if(ui.chartPin){delete ui.chartPin;inspect(rows.length-1,false);}else reset();return;}
    if(key==="-") return $("[data-back-range]",root).click();
    if(key==="+"){
      const n=Math.max(1,Math.floor(rows.length/4));
      return zoom(Math.max(0,pos-n),Math.min(pos+n,rows.length-1));
    }
    if(key==="Enter"){
      ui.chartPin=ui.chartPin?null:rows[pos][0];inspect(pos,!!ui.chartPin);return;
    }
    delete ui.chartPin;
    inspect(key==="End"?rows.length-1:key==="Home"?0:pos+(key==="ArrowRight"?1:-1));
  };
  draw();
}
