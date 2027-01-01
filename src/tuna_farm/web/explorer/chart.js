// Daily data and the table share the exact window, including known calendar gaps.
function dailyRows() {
  const rows = [...fund.nav, ...fund.missing_nav.map(date => ({ date }))]
    .sort((a, b) => a.date.localeCompare(b.date));
  if (!months) return rows;
  const [y, m, d] = fund.date.split("-").map(Number);
  const start = new Date(Date.UTC(y, m - 1 - months, 1));
  start.setUTCDate(Math.min(d, new Date(Date.UTC(y, m - months, 0)).getUTCDate()));
  const cutoff = start.toISOString().slice(0, 10);
  return rows.filter(r => r.date >= cutoff);
}

function chartHeader() {
  const row = fund.nav.at(-1);
  const expanded = document.body.classList.contains("expanded");
  const period = [[1,"1개월"],[3,"3개월"],[6,"6개월"],[12,"12개월"],[0,"전체"]];
  const choices = [["candle","캔들 차트"],["line","종가와 NAV 차트"],["table","일별 시세 표"]];
  return `<div class="price-head">
    <div class="quote"><strong>${num(row.close,0)}</strong><span>원</span>
      <small>시장 종가</small></div>
    <div class="controls">
      <div class="group">${period.map(([n,t])=>choice("months",n,t,n===months)).join("")}</div>
      <div class="group switches">${choices.map(([v,t])=>
        choice("chart",v,icon(v,17),v===chartType,t)).join("")}</div>
      <button class="icon expand" data-action="expand" aria-label="${expanded?"크게 보기 닫기":"가격 크게 보기"}" title="${expanded?"크게 보기 닫기":"크게 보기"}">${icon(expanded?"close":"expand",17)}</button>
    </div>
  </div>`;
}

function pricePanel() {
  const rows = dailyRows();
  const candle = chartType === "candle";
  const isTable = chartType === "table";
  const priceTable = () => table(["날짜","시가","고가","저가","종가","NAV","괴리율 (bp)","거래량 (좌)"],
    rows.slice().reverse().map(r => `<tr><td>${h(r.date)}</td>
      ${[r.open,r.high,r.low,r.close,r.nav,r.premium_bps,r.volume].map((v,i)=>
        `<td>${i===5?signed(v):num(v,i===4?2:0)}</td>`).join("")}</tr>`).join(""), "daily");
  const missing = rows.filter(r=>!finite(r.nav) || !finite(r.close) || ((candle || isTable) && !finite(r.open))).length;
  const range = rows.length ? `${h(rows[0].date)} ~ ${h(rows.at(-1).date)}` : "조회 자료 없음";
  return `<section class="card price" aria-label="시장가격과 NAV">
    ${chartHeader()}
    ${isTable?priceTable():`<div id="summary"></div>
      <div id="plot" tabindex="0" role="group" aria-label="${candle?"일봉과 거래량":"종가와 NAV"} 차트. 좌우 방향키로 날짜 이동, Home과 End로 처음과 끝으로 이동"></div>`}
    <div class="foot"><span>${range} · ${rows.filter(r=>finite(r.nav)).length}건</span>
      <button data-go="sources">ACE 공시 · 검증 시세 · KRW${icon("right",14)}</button></div>
    ${missing?note(`${missing}개 날짜에 미확인 값이 있습니다. 일별 시세 표에는 ‘—’로 표시합니다.`):""}
    <div class="chart-key">${candle?'<span class="up">▲ 양봉</span><span class="down">▼ 음봉</span><span>시가 대비 종가 · 아래 막대는 거래량(좌)</span>':isTable?'시장가격과 NAV는 원 단위입니다.':'수정 전 시장 종가와 일별 기준가격입니다.'}</div>
    ${candle && !rows.some(r=>finite(r.open))?`<p>검증된 일봉이 없습니다. <button class="link" data-chart="line">종가와 NAV 보기</button></p>`:""}
  </section>`;
}

function quoteLegend(r, candle) {
  const labels = candle ? [["시",r.open],["고",r.high],["저",r.low],["종",r.close]] : [];
  return `<span>${h(r.date)}</span>` + (candle ?
    labels.map(([k,v])=>`<span>${k} <b class="${tone(r.close,r.open)}">${num(v,0)}</b></span>`).join("") +
    `<span>거래량 <b>${num(r.volume,0)}좌</b></span>` :
    `<span><i class="key"></i>시장 종가 <b>${num(r.close,0)}</b></span>
     <span><i class="key dashed"></i>기준가격(NAV) <b>${num(r.nav)}</b></span>`);
}

// Render in CSS pixels so axis labels and wicks stay sharp after a resize.
function drawChart() {
  const plot = $("#plot");
  if (!plot) return;
  const rows = plot.researchRows || dailyRows(), n = rows.length;
  const candle = !plot.researchRows && chartType === "candle";
  const w = plot.clientWidth, height = plot.clientHeight;
  if (w < 100 || height < 100) return;
  const prices = rows.flatMap(r => candle?[r.low,r.high]:[r.close,r.nav]).filter(finite);
  $("#summary").innerHTML = n ? quoteLegend(rows.at(-1), candle) : "";
  if (!prices.length) {
    plot.innerHTML = empty("선택 기간의 검증 시세 없음");
    return;
  }
  const bottom = height-26, top = 17, width = w-65;
  const base = candle ? bottom-height*.22 : bottom-6;
  const low = Math.min(...prices), high = Math.max(...prices);
  const span = Math.max(1,high-low);
  const unit = 10 ** Math.floor(Math.log10(span/5));
  const step = [1,1.5,2,2.5,3,4,5,7.5,10].find(v=>v*unit>=span/5)*unit;
  const x = i => (i+.5)*width/n;
  const y = p => top+(high-p)/span*(base-top);
  const last = rows.at(-1);
  const showLast = finite(last.close) && (!candle || finite(last.open));
  let marks = "";
  for(let t = Math.ceil(low/step)*step; t<=high; t+=step){
    marks += `<path class="grid" d="M0 ${y(t)}H${width}"/>`;
    if(!showLast || Math.abs(y(t)-y(last.close))>18){
      marks += `<text x="${width+9}" y="${y(t)+4}">${num(t,0)}</text>`;
    }
  }
  const shortDates = Date.parse(last.date)-Date.parse(rows[0].date)<365*86400000;
  const count = Math.min(n,shortDates?n:11,Math.max(2,Math.floor(width/82)));
  for(let i=0;i<count;i++){
    const idx = Math.round((n-1)*i/Math.max(1,count-1));
    const day = rows[idx].date;
    marks += `<path class="grid" d="M${x(idx)} ${top}V${bottom}"/>
      <text text-anchor="middle" x="${Math.min(width-10,Math.max(22,x(idx)))}" y="${height-4}">${shortDates?day.slice(5).replace("-","."):day.slice(2,7).replace("-",".")}</text>`;
  }
  if(candle){
    const bar = Math.max(.8,Math.min(19,width/n*.68));
    const max = Math.max(1,...rows.map(r=>r.volume).filter(finite));
    marks += `<path class="grid" d="M0 ${bottom}H${width}"/>
      <text x="${width+8}" y="${base+21}">${max>=10000?num(max/10000,1)+"만":num(max,0)}</text>
      <text x="${width+8}" y="${bottom}">0좌</text>`;
    rows.forEach((r,i)=>{
      if(!finite(r.open)) return;
      const px=x(i), v=(bottom-base-17)*r.volume/max;
      marks += `<g class="${tone(r.close,r.open)}">
        <path d="M${px} ${y(r.high)}V${y(r.low)}" stroke="currentColor"/>
        <rect fill="currentColor" x="${px-bar/2}" y="${y(Math.max(r.open,r.close))}" width="${bar}" height="${Math.max(1,Math.abs(y(r.open)-y(r.close)))}"/>
        <rect fill="currentColor" opacity=".56" x="${px-bar/2}" y="${bottom-v}" width="${bar}" height="${v}"/></g>`;
    });
  } else {
    for(const key of ["close","nav"]){
      let path="", start=true;
      rows.forEach((r,i)=>{
        if(!finite(r[key])){ start=true; return; }
        path+=`${start?"M":"L"}${x(i)} ${y(r[key])}`;
        start=false;
        if(n<35||!finite(rows[i-1]?.[key])&&!finite(rows[i+1]?.[key])) marks+=`<circle class="${key}" cx="${x(i)}" cy="${y(r[key])}" r="2"/>`;
      });
      marks+=`<path class="${key}" d="${path}" stroke-width="2" style="fill:none"/>`;
    }
  }
  if(showLast){
    const yy = y(last.close);
    const cls = candle?tone(last.close,last.open):"line-price";
    marks += `<g class="${cls}"><path d="M0 ${yy}H${width}" stroke="currentColor" stroke-dasharray="4 4" opacity=".8"/>
      <rect x="${width+1}" y="${yy-10}" width="63" height="21" rx="3" fill="currentColor"/>
      <text x="${width+32}" y="${yy+4}" class="last" text-anchor="middle">${num(last.close,0)}</text></g>`;
  }
  plot.innerHTML=`<svg viewBox="0 0 ${w} ${height}" aria-hidden="true">${marks}
    <path class="crosshair" visibility="hidden"/></svg><div class="tooltip" hidden></div>`;
  let index=n-1;
  const hair=$(".crosshair",plot), tip=$(".tooltip",plot);
  function point(i){
    index=Math.max(0,Math.min(n-1,i));
    plot.dataset.cursor=index;
    const px=x(index),r=rows[index];
    hair.setAttribute("visibility","visible");
    hair.setAttribute("d",`M${px} 0V${bottom}`);
    $("#summary").innerHTML=quoteLegend(r,candle);
    tip.innerHTML=`<b>${h(r.date)}</b><div>종가 <strong>${num(r.close,0)}원</strong></div>
      <div>NAV <strong>${num(r.nav)}원</strong></div><div>괴리율 <strong>${signed(r.premium_bps)} bp</strong></div>`;
    tip.hidden=false;
    tip.style.left=`${Math.max(0,Math.min(w-tip.offsetWidth,px>width/2?px-tip.offsetWidth-12:px+12))}px`;
  }
  // ResizeObserver may redraw just after a keyboard selection. Keep the selected row.
  if(plot.dataset.cursor!==undefined) point(Number(plot.dataset.cursor));
  plot.onpointermove=e=>point(Math.floor((e.clientX-plot.getBoundingClientRect().left)*n/width));
  plot.onpointerdown=plot.onpointermove;
  plot.onkeydown=e=>{
    const next={ArrowRight:index+1,ArrowLeft:index-1,Home:0,End:n-1}[e.key];
    if(next!==undefined){ e.preventDefault(); point(next); }
    if(e.key==="Escape") plot.onblur();
  };
  plot.onpointerleave=plot.onblur=()=>{
    delete plot.dataset.cursor;
    index=n-1;
    hair.setAttribute("visibility","hidden");
    tip.hidden=true;
    $("#summary").innerHTML=quoteLegend(last,candle);
  };
}
