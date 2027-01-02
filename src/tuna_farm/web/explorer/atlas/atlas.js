const $=(s,scope=root)=>scope.querySelector(s), all=s=>Array.from(root.querySelectorAll(s));
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const paths={
  search:"M16 16l5 5M18 10a8 8 0 1 0-16 0 8 8 0 1 0 16 0",left:"M15 5l-7 7 7 7",right:"M9 5l7 7-7 7",down:"M5 9l7 7 7-7",
  plus:"M5 12h14M12 5v14",minus:"M5 12h14",home:"M3 9V4h5m8 0h5v5M3 15v5h5m8 0h5v-5",
  close:"M6 6l12 12M6 18L18 6",play:"M7 4v16l13-8z",pause:"M8 5v14M16 5v14",arrow:"M3 12h17m-6-6 6 6-6 6",
  calendar:"M4 5h16v16H4zM4 10h16M8 3v4M16 3v4",help:"M22 12a10 10 0 1 0-20 0 10 10 0 1 0 20 0M9 9a3 3 0 1 1 4 2.8L12 13v1m0 3v.1",
  info:"M22 12a10 10 0 1 0-20 0 10 10 0 1 0 20 0M12 11v6M12 7v.3",copy:"M9 9h11v12H9zM15 6V3H4v12h2"
};
const ico=n=>'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" aria-hidden="true"><path d="'+paths[n]+'"/></svg>';
all("[data-icon]").forEach(e=>e.innerHTML=ico(e.dataset.icon));
const dates=D.dates, pad=(v,n=2)=>String(v).padStart(n,'0'), fmt=n=>Number.isFinite(n)?n.toFixed(3):'—';
const pct=(v,n=1)=>Number.isFinite(v)?(v*100).toFixed(n)+'%':'—';
const stamp=n=>dates[n].d.replaceAll('-','.'),ym=n=>stamp(n).slice(0,7),sec=i=>D.s[i][0],company=i=>D.s[i][1];
const keys={a:'대분류',f:'기본 테마',x:'세부 테마'};
const colors={birth:'#3cc8a5',split:'#f5a750',merge:'#ad93f6',both:'#ea8cbb',ind:'#50b0ec',stay:'#71d4c9',lost:'#d78679'};
const eventText={birth:'신규 형성',split:'분화',merge:'융합',both:'분화·융합',ind:'독립 후보',stay:'지속',lost:'계승 중단',reorg:'재편',all:'전체 시장'};
const tag=k=>'<i class="dot" style="--c:'+colors[k]+'"></i>';
const tracks=new Map(),addr=new Map();
for(const [n,d] of dates.entries()){
  for(const k of ['a','f','x']){
    d[k]=d[k].map(([t,th,name,m,r,x,y,event,match,rank,dist],i)=>{
      const g={n,k,t,th,name,m,i,r:r/1e4,x:x/1000,y:y/1000,event,match,rank,dist:dist/1000,id:n+'-'+k+i};
      addr.set(g.id,g);
      if(t){
        if(!tracks.has(t))tracks.set(t,[]);
        tracks.get(t).push(g);
      }
      return g;
    });
  }
}
const get=(t,n)=>tracks.get(+t)?.find(g=>g.n===n);
const cl=g=>g.t?(g.k==='a'?'RG-':'CL-')+pad(g.t,4):'M-'+dates[g.n].d.replaceAll('-','')+'-'+g.k.toUpperCase()+pad(g.i+1,3);
const th=g=>g.th?'TH-'+pad(g.th,4):'';
const code=g=>'C'+pad(g.i+1,3),sid=g=>g.t?dates[g.n].d.replaceAll('-','')+'-'+cl(g).replace('-','')+'-V1':cl(g)+'-V1';
const name=g=>g.name||('혼합 · '+g.m.slice(0,2).map(sec).join('·'));
const match=g=>g&&g.match!=null?dates[g.n][g.k==='x'?'f':'x'][g.match]:null;
const historyOf=g=>g.t?tracks.get(g.t).filter(x=>x.n<=g.n):[g];
const cases=[2101,1035,1734,2700,2051,2390];
const share=(a,b)=>a.m.filter(k=>b.m.includes(k));
function overlaps(g,layer){
  if(!layer)return [];
  return layer.map(h=>({g:h,m:share(g,h)})).filter(x=>x.m.length).sort((a,b)=>b.m.length-a.m.length);
}
function parents(g){
  if(g.n<3||!g.t)return [];
  return overlaps(g,dates[g.n-3][g.k]);
}
function major(g,x){return x.m.length>=5&&x.m.length*4>=Math.max(g.m.length,x.g.m.length)&&Math.min(g.r,x.g.r)>=.2}
function evidence(g){
  const lead=historyOf(g)[0];
  const v=g.n>=lead.n+3?dates[lead.n+3].v[g.t]:null;
  const end=g.n>=lead.n+6?dates[lead.n+6].end[g.t]:null;
  return {lead,v,end};
}
function phase(g){
  if(!g)return '';
  const {v,end}=evidence(g);
  if(end==='maintained')return 'stay';
  if(v?.independent)return 'ind';
  return g.event;
}
function eventLabel(g){return eventText[phase(g)]||keys[g.k]}
const state={n:dates.length-1,month:false,sel:null,mode:'map',filter:'all',tab:'story',zoom:1,dx:0,dy:0,hover:null,focusStock:null};
const cur=()=>dates[state.n];
const previousMonth=g=>overlaps(g,dates[g.n-1]?.[g.k])[0]?.g;
const oldOf=g=>state.month?previousMonth(g):get(g.t,g.n-3)||parents(g)[0]?.g;
const status=g=>state.month?'월간 구성':eventLabel(g);
let timer=0,toastHandle=0,above=null,playingTrack=0;
function notice(text){
  const box=$('#ma-toast');box.textContent=text;box.hidden=false;
  clearTimeout(toastHandle);toastHandle=setTimeout(()=>box.hidden=true,2600);
}
function monthShift(g){
  const prev=previousMonth(g);
  if(!prev)return 0;
  return g.m.length-prev.m.length;
}
function passes(g,f){
  if(f==='all')return true;
  if(state.month){
    if(!g.n)return false;
    const n=monthShift(g);
    return f==='more'?n>0:f==='less'?n<0:n===0;
  }
  const p=phase(g);
  if(f==='ind')return p==='ind'||p==='stay';
  if(f==='stay')return p==='stay';
  return g.event===f||g.event==='both'&&['split','merge'].includes(f);
}
// Combine same-day matches only after testing the event on the appropriate layer.
function filtered(f){
  const seen=new Map();
  for(const g of (state.month?cur().f:cur().f.concat(cur().x))){
    if(!passes(g,f))continue;
    const key=g.k==='x'&&match(g)?match(g).id:g.id;
    if(!seen.has(key)||cases.includes(g.t)||(!phase(seen.get(key))&&phase(g)))seen.set(key,g);
  }
  return Array.from(seen.values()).sort((a,b)=>rank(b)-rank(a));
}
function rank(g){return (cases.includes(g.t)?30:0)+(phase(g)?10:0)+(g.name?3:0)+g.r}
const pin=(g,label,cls='link')=>'<button class="'+cls+'" data-go="'+g.id+'">'+label+'</button>';
const stockText=i=>esc(company(i))+(company(i)===sec(i)?'':' ('+esc(sec(i))+')');
function stageTitle(t,s){$('#ma-map-title').innerHTML='<h2>'+esc(t)+'</h2><p>'+esc(s)+'</p>'}
function boxTitle(text){return '<div class="line"><h2>'+esc(text)+'</h2><button class="square" aria-label="닫기" data-dismiss>'+ico('close')+'</button></div>'}
function modal(text){
  if($('#ma-shade').hidden)above=root.getRootNode().activeElement;
  $('#ma-modal').innerHTML=text;$('#ma-shade').hidden=false;
  $('#ma-modal').scrollTop=0;$('#ma-modal [data-dismiss]').focus({preventScroll:true});
}
function closeModal(){
  $('#ma-shade').hidden=true;$('#ma-modal').innerHTML='';above?.focus({preventScroll:true});
}
function highlight(g){
  const v=evidence(g).v;
  return phase(g)==='stay'?'두 분기 지속':v?.independent&&v?.expansion&&!v?.bilateral?'확장 · 독립 후보':status(g);
}
function resetMap(){state.dx=0;state.dy=0;state.zoom=1;state.hover=null}
function setSelection(g,{tab='story',reset=true}={}){
  state.sel=g;state.tab=tab;state.focusStock=null;
  if(reset)resetMap();
  if(g){
    state.n=g.n;
    if(g.k==='x')state.month=false;
    if(g.k==='a'&&state.mode==='flow')state.mode='map';
  }else state.mode='map';
}
function byID(g){return [name(g),cl(g),th(g),sid(g)].join(' ').toLowerCase()}
function selectDate(n,track){
  const current=state.sel;
  if(!dates[n])return;
  const t=track||current?.t;
  let next=t?get(t,n):null;
  if(!next&&current&&state.month)next=overlaps(current,dates[n].f)[0]?.g;
  if(!next&&current&&!state.month&&!current.t)next=overlaps(current,dates[n].f)[0]?.g;
  state.n=n;
  setSelection(next,{tab:state.tab});
  if(!next&&t&&current&&!state.month&&!timer)notice('이 시점에는 같은 군집 ID가 없습니다.');
  if(next&&!passes(next,state.filter))state.filter='all';
}
function restore(s){
  if(!s||!dates[s.n])return;
  const g=addr.get(s.id);
  if(g&&g.n!==s.n)return;
  Object.assign(state,{n:s.n,sel:g,month:!!s.month,mode:g&&s.mode==='flow'?'flow':'map',
    tab:['story','members','tests'].includes(s.tab)?s.tab:'story',
    filter:['all','birth','split','merge','ind','stay','less','more','flat'].includes(s.filter)?s.filter:'all'});
}
// The observation supplies a starting comparison, not a saved proposal.
function observation(g){
  const symbols=Array.from(new Set(g.m.map(sec)));
  const preset=D.baskets[D.examples[g.t]]?.seeds;
  const seeds=preset?.every(t=>symbols.includes(t))?preset:symbols.slice(0,3);
  return {title:name(g),snapshot_id:sid(g),cluster_id:cl(g),lineage_id:th(g),as_of:dates[g.n].d,seeds};
}
