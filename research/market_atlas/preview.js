// The standalone research preview has no Explorer workspace or save action.
const bridge={standalone:true, start, remember, review:()=>basket(), handleOption};
function start(){
  setSelection(get(2101,21));
  const preset=location.hash.replace('#','');
  if(preset==='flow'){state.mode='flow';state.tab='members'}
  if(preset==='discover'){state.n=15;state.filter='split';state.sel=null}
  restore(window.openai?.widgetState?.privateContent);
  window.addEventListener('openai:set_globals',e=>{
    const u=e.detail?.globals?.widgetState?.privateContent;
    if(u){restore(u);render(false)}
  });
}
function remember(){
  const s=state;
  window.openai?.setWidgetState?.({modelContent:{date:cur().d,cluster:s.sel?cl(s.sel):null},privateContent:{n:s.n,id:s.sel?.id,month:s.month,mode:s.mode,filter:s.filter,tab:s.tab}})?.catch(()=>{});
}
function handleOption(a){
  if('window'in a)basket(+a.window);
  else if('candidate'in a)basket(basketState.windowSize,basketState.chosen===+a.candidate?-1:+a.candidate);
  else if('copyBasket'in a){
    const {rows,seeds,chosen}=basketState;
    copy(seeds.concat(chosen>=0?[rows[chosen].symbol]:[]).join(', '));
  }else return false;
  return true;
}
let basketState=null;
function basket(windowSize=252,chosen=-1){
  const g=state.sel;
  if(state.month){
    modal(boxTitle('월말 구성 종목')+`<p>${stamp(g.n)} · 분기 바스켓 후보는 완료된 분기말에 계산합니다.</p>${stockList(g.m)}`);return;
  }
  const fixed=D.baskets[D.examples[g.t]],other=D.extra?.[cur().d]?.[g.t];
  const seeds=fixed?.seeds||other?.seeds||g.m.slice(0,3).map(sec);
  const b=(fixed?.dates[cur().d]||other?.dates)?.[windowSize];
  const label=s=>{const i=g.m.find(j=>sec(j)===s);return i==null?esc(s):stockText(i)};
  basketState={g,windowSize,chosen,seeds,rows:b?.rows||[]};
  const rows=b?.rows||[];
  const selected=rows[chosen];
  let s=boxTitle('바스켓 검토')+`<p>${esc(name(g))} · ${stamp(g.n)} 기준</p>
    <h3>대표 종목</h3><div>${seeds.map(a=>'<span class="stock">'+label(a)+'</span>').join('')}</div>`;
  if(!b){
    s+='<p>이 보기에는 해당 군집의 후보 계산 자료가 없습니다. 전체 시안에서 확인할 수 있습니다.</p>';
  }else{
    s+=`<div class="seg">${[[40,2],[120,6],[252,12],[504,24]].map(([v,t])=>`<button data-window="${v}" aria-pressed="${windowSize===v}">${t}개월</button>`).join('')}</div>`;
    if(b.error)s+='<p class="callout">'+esc(b.error)+'</p>';
    else s+=`<p>${b.start} ~ ${cur().d} · ${windowSize}거래일 · ${b.eligible.toLocaleString()}종목 분석</p>
      <div class="row candidate"><span>종목 한 개 추가</span><span>잔차상관</span><span>추적오차</span><span></span></div>
      ${rows.map((r,i)=>`<button class="row candidate" aria-pressed="${i===chosen}" data-candidate="${i}"><span>${esc(r.name||r.symbol)} <small>${esc(r.symbol)}</small></span><span>${fmt(r.corr)}</span><span>${pct(r.after_te,2)}</span><span>${i===chosen?'✓':'＋'}</span></button>`).join('')}
      <div class="callout">${selected?'선정 후보 '+esc(selected.symbol)+' · 네 종목 각각 25% · 연환산 추적오차 '+pct(selected.after_te,2):'대표 3종목에 한 종목을 더한 동일비중 바스켓을 비교합니다.'}</div>
      <p>대표 3종목 동일비중 대비 분기 조정 모의값입니다. 선정 구간 안에서 계산했으며 비용을 차감하지 않았습니다. 저장이나 주문은 실행되지 않습니다.</p>`;
  }
  modal(s+`<button class="cta" data-copy-basket>검토용 종목 코드 복사 ${ico('copy')}</button>`);
}
