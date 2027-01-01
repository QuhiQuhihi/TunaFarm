// Divide the area by relative basket size. The values on each tile stay in disclosed units.
function treemap() {
  const members=fund.basket.filter(r=>r.weight>0);
  if(!members.length) return "";
  const max=Math.max(...members.map(r=>Math.abs(r.risk||0)));
  const sum=rows=>rows.reduce((n,r)=>n+r.weight,0);
  function split(rows,x,y,w,hgt){
    if(rows.length===1){
      const r=rows[0];
      const color=!finite(r.risk)?"var(--surface)":r.risk<0?"var(--down)":"var(--blue)";
      const strength=max?Math.sqrt(Math.abs(r.risk||0)/max)*53:0;
      const value=finite(r.risk)?points(r.risk):"미산출";
      const label=h(`${r.name} · 공시 비중 ${weight(r.weight)} · 변동성 기여도 ${value}`);
      return `<button class="tile" data-stock="${h(r.id)}" title="${label}" aria-label="${label}"
        style="left:${x}%;top:${y}%;width:${w}%;height:${hgt}%;--heat:${color};--amount:${strength}%">
        <span>${h(r.name)}</span><b>${weight(r.weight)}</b><small>${value}</small></button>`;
    }
    const total=sum(rows);
    let k=1, left=rows[0].weight;
    while(k<rows.length-1 && Math.abs(left+rows[k].weight-total/2)<Math.abs(left-total/2)){
      left+=rows[k++].weight;
    }
    const ratio=left/total;
    const a=rows.slice(0,k),b=rows.slice(k);
    if(w*2.5>hgt) return split(a,x,y,w*ratio,hgt)+split(b,x+w*ratio,y,w*(1-ratio),hgt);
    return split(a,x,y,w,hgt*ratio)+split(b,x,y+hgt*ratio,w,hgt*(1-ratio));
  }
  return `<div class="map">${split(members,0,0,100,100)}</div>
    <p class="caption">면적은 공시 비중에 비례합니다. 변동성 기여도의 절댓값이 클수록 색이 진합니다.
    <span class="map-key">파랑 ＋</span> <span class="down">빨강 −</span> 회색은 미산출 또는 0입니다.
    작은 항목과 비중이 0인 항목은 아래 표에서 확인하세요.</p>`;
}

function domesticChart(study){
  if(study.issue) return "";
  const [a,b]=study.products;
  const paths=[a,b].map(p=>p.prices.map(value=>value/p.prices[0]*100));
  const lo=Math.min(...paths.flat()), hi=Math.max(...paths.flat());
  const slack=Math.max(.1,(hi-lo)*.08);
  const start=lo-slack, end=hi+slack;
  const y=v=>14+170*(end-v)/(end-start);
  const ticks=[0,1,2,3,4].map(n=>start+n*(end-start)/4);
  const lines=paths.map((path,j)=>{
    const pts=path.map((p,i)=>`${i*1000/(path.length-1)},${y(p)}`).join(" ");
    return `<polyline points="${pts}" vector-effect="non-scaling-stroke" fill="none" stroke-width="2.2"
      stroke="${j?"var(--blue)":"var(--mint)"}" ${j?'stroke-dasharray="6 3"':""}/>`;
  });
  const labels=[a,b].map((p,i)=>`<span><i class="key ${i?"dashed":""}"></i> ${h(p.name)}</span>`);
  return `<div class="relative">
    <div class="lines">${labels.join("")}<span>원화 수정종가 · 시작일 100</span></div>
    <div class="series">
      ${ticks.map(t=>`<span style="top:${y(t)}px">${num(t,1)}</span>`).join("")}
      <svg viewBox="0 0 1000 200" preserveAspectRatio="none" role="img" aria-label="국내 ETF 원화 수정종가 비교">${lines.join("")}</svg>
    </div>
    <div class="lines">${[0,study.window/2,study.window].map(i=>`<span>${h(a.dates[i])}</span>`).join("")}</div>
    <details><summary>날짜별 비교표 · ${a.dates.length}건</summary>
      ${table(["날짜",h(a.name),h(b.name)],a.dates.map((d,i)=>`<tr><td>${h(d)}</td>
        <td>${num(paths[0][i])}</td><td>${num(paths[1][i])}</td></tr>`).join(""),"daily")}
    </details></div>`;
}
