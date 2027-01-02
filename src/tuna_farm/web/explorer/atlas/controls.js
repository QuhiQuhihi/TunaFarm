const filterName=f=>({more:'종목 증가',less:'종목 감소',flat:'규모 유지',ind:'독립 후보',stay:'지속 테마'}[f]||eventText[f]);
function nav(){
  const s=state;
  $('#ma-date').innerHTML=ico('calendar')+stamp(s.n)+ico('down');
  $('#ma-date').setAttribute('aria-label','기준일 선택 '+stamp(s.n));
  const available=s.month?['all','more','less','flat']:['all','birth','split','merge','ind','stay'];
  if(!available.includes(s.filter))s.filter='all';
  $('#ma-filters').innerHTML=available.map(f=>`<button data-filter="${f}" aria-pressed="${s.filter===f}">${colors[f]?tag(f):''}${filterName(f)}${f==='all'?'':'<small>'+filtered(f).length+'</small>'}</button>`).join('');
  all('[data-period]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.period===(s.month?'m':'q')));
  all('#ma-modes button').forEach(b=>b.setAttribute('aria-pressed',b.dataset.mode===s.mode));
  const indices=dates.map((_,i)=>i).filter(i=>s.month||i%3===0);
  const start=s.month?Math.max(0,Math.min(indices.length-10,s.n-4)):0;
  $('#ma-time').innerHTML=indices.slice(start,start+(s.month?10:11)).map(i=>
    `<button data-date="${i}" class="${i<s.n?'past':''}" aria-label="${stamp(i)}" aria-current="${i===s.n}"><i></i><span>${ym(i).slice(2)}</span></button>`).join('');
  $('[data-step="-1"]').disabled=s.n===0;
  $('[data-step="1"]').disabled=s.n===dates.length-1;
  $('#ma-play').innerHTML=ico(timer?'pause':'play');
  $('#ma-play').setAttribute('aria-label',timer?'일시 정지':'시간순 재생');
}
function render(save=true){
  tip(null);nav();panel();flow();if(save)bridge.remember?.();
}
function stop(){if(timer){clearInterval(timer);timer=0;nav()}}
function hidePop(){
  $('#ma-results').hidden=true;$('#ma-dates').hidden=true;$('#ma-date').setAttribute('aria-expanded','false');
}
function jump(g,stock=null){
  if(!g)return;
  stop();closeModal();hidePop();$('#ma-search').value='';
  state.filter='all';state.month=!g.t||state.month&&g.k!=='x';
  setSelection(g,{tab:stock!=null?'members':'story'});state.mode='map';
  if(stock!=null)state.focusStock=stock;
  render();
  if(stock!=null)center(g,4);
}
function calendar(){
  const box=$('#ma-dates'),was=box.hidden;hidePop();if(!was)return;
  box.innerHTML='<h3>기준일</h3>'+[2024,2025,2026].map(y=>`<small>${y}년</small><div class="grid">`+
    dates.map((d,i)=>d.d.startsWith(String(y))&&(state.month||i%3===0)?
     `<button data-date="${i}" aria-current="${state.n===i}">${d.d.slice(5).replace('-','.')}</button>`:'').join('')+'</div>').join('');
  box.hidden=false;$('#ma-date').setAttribute('aria-expanded','true');
}
function searchable(){
  const input=$('#ma-search'),q=input.value.trim().toLowerCase(),box=$('#ma-results');
  hidePop();box.hidden=false;
  if(!q){
    box.innerHTML='<h3>연구 사례</h3>'+archiveCases();return;
  }
  let rows=[],seen=new Set();
  for(let n=state.n;n>=0;n--){
    if(n!==state.n&&n%3&&!q.startsWith('m-'))continue;
    const d=dates[n];
    for(const k of ['x','f','a']){
      if(k==='a'&&!q.startsWith('rg-')&&!q.includes('rg0')&&!q.startsWith('m-'))continue;
      for(const g of d[k]){
        const id=g.t||g.id;
        if(seen.has(id))continue;
        const exact=[cl(g),sid(g),th(g)].some(s=>s.toLowerCase()===q);
        const matched=byID(g).includes(q);
        const ix=g.m.find(i=>sec(i).toLowerCase()===q||company(i).toLowerCase().includes(q));
        if(!matched&&ix==null)continue;
        if(match(g)&&seen.has(match(g).t)&&!exact)continue;
        const score=(exact?1000:0)+(ix!=null&&sec(ix).toLowerCase()===q?110:0)+(matched?65:0)+rank(g)+n*3;
        rows.push({g,score,ix});seen.add(id);
      }
    }
  }
  rows.sort((a,b)=>b.score-a.score);
  box.innerHTML=rows.slice(0,10).map(({g,ix})=>`<button class="row" data-hit="${g.id}" data-issue="${ix??''}"><span><b>${esc(name(g))}</b>
      <small>${ix!=null?stockText(ix)+' · ':''}${cl(g)} ${th(g)}</small></span><span>${ym(g.n)}</span></button>`).join('')||'<p class="sub">기준일까지 일치하는 결과가 없습니다.</p>';
}
function play(){
  if(timer){stop();return}
  const s=state,g=s.sel,step=s.month?1:3;
  let end=dates.length-1,initial=s.n;
  playingTrack=g?.t||0;
  if(g&&!s.month&&historyOf(g).length>1){
    end=s.n;initial=historyOf(g)[0].n;
  }else if(initial===end)initial=0;
  if(initial!==s.n)selectDate(initial,playingTrack);
  timer=setInterval(()=>{
    if(s.n>=end){stop();return}
    selectDate(s.n+step,playingTrack);render();
    if(s.n===end)stop();
  },1450);
  render();
}
async function copy(text){
  try{await navigator.clipboard.writeText(text);notice('복사했습니다.')}
  catch{
    const f=document.createElement('input');f.readOnly=true;f.value=text;$('#ma-modal').append(f);f.select();
    notice('선택된 내용을 복사하세요.');
  }
}
function filter(f){
  stop();state.filter=f;setSelection(null);
  render();
}
function activate(b){
  const a=b.dataset,s=state;
  if(b.id==='ma-play')return play();
  stop();
  if(b.id==='ma-date')return calendar();
  hidePop();
  if(['ma-help','ma-method'].includes(b.id))return help();
  if('dismiss'in a)return closeModal();
  if('compare'in a)return comparison();
  if('case'in a)return caseReview(+a.case);
  if('basket'in a)return bridge.review(observation(s.sel),s.sel.m.map(i=>D.s[i]));
  if(bridge.standalone&&bridge.handleOption(a))return;
  if('share'in a)return identify();
  if('copyId'in a)return copy(sid(s.sel));
  if('filter'in a)return filter(a.filter);
  if('unselect'in a)return filter(s.filter);
  if('go'in a||'locate'in a)return jump(addr.get(a.go||a.locate));
  if('hit'in a)return jump(addr.get(a.hit),a.issue===''?null:+a.issue);
  if('mark'in a)return chooseMark({g:addr.get(a.mark)});
  if('stock'in a){
    const i=+a.stock;
    if(!s.sel.m.includes(i)){
      const p=oldOf(s.sel);
      if(p&&p.m.includes(i))return jump(p,i);
      return;
    }
    s.mode='map';s.focusStock=i;s.tab='members';center(s.sel,4);
  }else if('period'in a){
    s.month=a.period==='m';s.filter='all';s.mode='map';
    if(s.month&&s.sel?.k==='x')setSelection(match(s.sel)||overlaps(s.sel,cur().f)[0]?.g);
    if(!s.month)selectDate(s.n-s.n%3);
  }else if('date'in a||'step'in a){
    selectDate(a.date!=null?+a.date:s.n+(s.month?1:3)*Number(a.step));
  }else if('tab'in a){s.tab=a.tab}
  else if('zoom'in a){
    if(a.zoom==='0'){resetMap();s.filter='all'}
    else if(s.sel&&a.zoom==='1')center(s.sel,Math.min(4,s.zoom*1.61));
    else zoom(a.zoom==='1'?1.61:1/1.61);
  }else if('mode'in a){
    if(a.mode==='flow'&&!s.sel){
      const found=filtered(s.filter)[0];
      if(!found)return notice('관측할 군집을 먼저 선택하세요.');
      setSelection(found);
    }
    s.mode=a.mode;
    if(s.mode==='flow'&&s.tab==='story')s.tab='members';
  }
  render();
}
root.addEventListener('click',e=>{
  const b=e.target.closest('button,[data-go]');
  if(b)return activate(b);
  if(e.target===$('#ma-shade'))closeModal();
  if(!e.target.closest('.find,.when'))hidePop();
});
$('#ma-search').oninput=searchable;$('#ma-search').onfocus=searchable;
root.onkeydown=e=>{
  if(e.key==='Escape'){stop();hidePop();closeModal();$('#ma-search').blur()}
  if(e.target===$('#ma-search')&&e.key==='Enter')$('#ma-results button')?.click();
  if(e.key==='Tab'&&!$('#ma-shade').hidden){
    const els=all('#ma-modal button:not(:disabled),#ma-modal input');
    if(!els.length)return;
    if(e.shiftKey&&e.target===els[0]){e.preventDefault();els.at(-1).focus()}
    else if(!e.shiftKey&&e.target===els.at(-1)){e.preventDefault();els[0].focus()}
  }
};
if(bridge.standalone){
  bridge.start();
}else if(bridge.observationId){
  const selected=Array.from(addr.values()).find(g=>sid(g)===bridge.observationId);
  if(!selected)throw new Error('저장한 관측을 현재 지형도에서 찾을 수 없습니다.');
  setSelection(selected);
  state.month=!selected.t;
}else if(bridge.view){
  const {zoom,dx,dy,focusStock}=bridge.view;
  restore(bridge.view);
  Object.assign(state,{zoom,dx,dy,focusStock});
}
const resize=new ResizeObserver(()=>{if(root.isConnected){flow();panel()}});
resize.observe(field);
render(false);
if(!bridge.standalone)return ()=>{
  resize.disconnect();cancelAnimationFrame(frame);clearTimeout(toastHandle);stop();
  const {n,sel,month,mode,filter,tab,zoom,dx,dy,focusStock}=state;
  return {n,id:sel?.id,month,mode,filter,tab,zoom,dx,dy,focusStock};
};
