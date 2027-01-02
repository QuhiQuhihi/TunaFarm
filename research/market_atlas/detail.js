const legendFlow=()=>'<div class="legend"><span>'+tag('stay')+'유지</span><span>'+tag('ind')+'유입</span><span>'+tag('split')+'이탈</span><span>띠 너비 = 종목 수</span></div>';
const sumRow=(l,r)=>`<div class="row"><span>${l}</span><span>${r}</span></div>`;
const stockList=m=>m.length?m.map(i=>`<span class="stock">${stockText(i)}</span>`).join(''):'<small>없음</small>';
const flowSet=g=>{
  const history=historyOf(g);
  if(state.month){
    const prev=previousMonth(g);return prev?[prev,g]:[g];
  }
  const parentsAtStart=parents(history[0]).filter(x=>major(history[0],x));
  if(parentsAtStart.length===1)return [parentsAtStart[0].g,...history];
  return history;
};
function deltas(g,p){
  const keep=p?share(g,p):[],enter=p?g.m.filter(i=>!p.m.includes(i)):[],exit=p?p.m.filter(i=>!g.m.includes(i)):[];
  return {keep,enter,exit};
}
function alluvial(g,width,big=false){
  let list=flowSet(g);
  if(!big&&list.length>3)list=list.slice(-3);
  else list=list.slice(-Math.max(3,Math.floor(width/115)));
  const W=Math.max(205,width),H=big?240:150,gap=big?42:31;
  const pitch=(W-2*gap)/Math.max(1,list.length-1),mid=big?121:79;
  const unit=(big?85:54)/Math.max(...list.map(h=>h.m.length));
  const nodes=list.map((h,j)=>({h,x:list.length===1?W/2:gap+j*pitch,y:mid-h.m.length*unit/2}));
  const ink=big?'#f6fbff':'var(--ink)',dim=big?'#b5d1de':'var(--sub)';
  const txt=(x,y,t,c=ink,size=11,w=500)=>`<text x="${x}" y="${y}" text-anchor="middle" fill="${c}" font-size="${size}" font-weight="${w}">${esc(t)}</text>`;
  let paths='',captions='',bars='';
  function band(x,y,u,v,n,fill,desc){
    if(!n)return;
    const h=unit*n,half=(x+u)/2;
    paths+=`<path fill="${fill}" d="M${x} ${y} C${half} ${y} ${half} ${v} ${u} ${v}v${h} C${half} ${v+h} ${half} ${y+h} ${x} ${y+h}Z"><title>${esc(desc)}</title></path>`;
  }
  nodes.forEach(({x,y,h},j)=>{
    const color=h.t!==g.t&&!state.month?'#e8a550':big?'#60dcca':'#128a7c';
    bars+=`<g data-go="${h.id}"><rect x="${x-5}" y="${y}" width="10" height="${unit*h.m.length}" fill="${color}" rx="2"/>${txt(x,15,ym(h.n).slice(2),dim,big?13:11)}${txt(x,36,h.m.length+'종목',ink,big?16:13,700)}${txt(x,H-4,state.month?code(h):h.t!==g.t?'출처':h.event?eventText[h.event]:phase(h)==='stay'?'지속':phase(h)==='ind'&&evidence(h).v.expansion&&!evidence(h).v.bilateral?'확장':eventLabel(h),dim,big?13:11)}</g>`;
    if(!j)return;
    const prior=nodes[j-1],{keep,enter,exit}=deltas(h,prior.h);
    const a=prior.x+5,b=x-5,c=(a+b)/2,top=big?49:42,bottom=H-(big?55:28);
    band(a,prior.y,b,y,keep.length,big?'#4fcdbc9c':'#54c9b986','유지 '+keep.map(sec).join(' '));
    band(a,prior.y+unit*keep.length,c,bottom-unit*exit.length,exit.length,'#f6a85c90','이탈 '+exit.map(sec).join(' '));
    band(c,top,b,y+unit*keep.length,enter.length,'#549eef88','유입 '+enter.map(sec).join(' '));
    if(enter.length)captions+=txt(c,top-4,'+'+enter.length,big?'#91c7ff':'var(--up)',12,700);
    if(exit.length)captions+=txt(c,bottom+11,'−'+exit.length,big?'#ffc381':'var(--down)',12,700);
    if(big&&pitch>92)captions+=txt(c,H-21,keep.length+' 유지',dim,12);
  });
  return `<svg class="flowchart" role="img" aria-label="종목 이동과 관측 수" viewBox="0 0 ${W} ${H}">${paths}${bars}${captions}</svg>`;
}
function description(g){
  switch(g.t){
    case 2101:return '전력 공급과 배전·냉각 설비를 함께 묶은 가설입니다. 데이터센터 매출과 수주 비중은 따로 확인해야 합니다.';
    case 1035:return '반도체 제조와 검사 공정에 쓰이는 장비 기업이 중심입니다. 설비투자 사이클과의 관계를 검토할 수 있습니다.';
    case 1734:return '두 광산 군집에서 종목이 모였습니다. 금과 은 가격에 대한 노출을 따로 확인해야 합니다.';
    case 2700:return '전력망과 산업시설 시공 기업이 중심입니다. 전력 설비 공급사와의 수주 구조 차이가 검토 과제입니다.';
    default:return g.name?'중심 종목 '+g.m.slice(0,3).map(sec).join(' · ')+' 등의 동조성으로 붙인 가칭입니다.':'공통된 사업 주제를 확인하기 어려워 구성 종목으로 구분했습니다.';
  }
}
function trace(g,title,line){
  return `<button class="trace" data-go="${g.id}"><i></i><span><b>${esc(title)}</b><small>${esc(line)}</small></span><span class="when">${ym(g.n).slice(2)}</span></button>`;
}
function timeline(g){
  if(state.month)return monthlyDetail(g);
  const h=historyOf(g),lead=h[0],old=parents(lead),main=old.filter(o=>major(lead,o));
  let rows='';
  for(const p of main)rows+=trace(p.g,name(p.g),`출처 ${code(p.g)} · ${p.g.m.length}종목 중 ${p.m.length}종목 이동`);
  for(const [i,r] of h.entries()){
    const peer=match(r);
    const {v,end}=evidence(r);
    const action=i===0?eventText[r.event]||'첫 관측':i===1&&v?.independent?v.expansion&&!v.bilateral?'확장 · 독립 후보':'독립 후보':
      i===2&&end==='maintained'?'두 분기 지속':'같은 ID 유지';
    const p=i?h[i-1]:null;
    const {keep,enter,exit}=deltas(r,p);
    const note=p?`${keep.length} 유지 · ${enter.length} 유입 · ${exit.length} 이탈`:`${r.m.length}종목 · 내부 상관 ${fmt(r.r)}`;
    rows+=trace(r,action+'  ·  '+code(r),note+(peer&&r.k==='x'?' · 기본 지도 일치':''));
  }
  return rows;
}
function monthlyDetail(g){
  const p=previousMonth(g);
  if(!p)return '<p class="sub">첫 관측 월입니다. 직전 월말 자료가 없습니다.</p>';
  const {keep,enter,exit}=deltas(g,p);
  return `<div class="callout">전월에 가장 많이 겹친 <strong>${esc(name(p))}</strong>의 ${p.m.length}종목 중 ${keep.length}종목이 함께 남았습니다. 월간 변화는 분기 ID에 영향을 주지 않습니다.</div>
    ${trace(p,'전월 비교군',code(p)+' · 내부 상관 '+fmt(p.r))}${trace(g,'이번 달',enter.length+' 유입 · '+exit.length+' 이탈 · 내부 상관 '+fmt(g.r))}`;
}
function origin(g){
  const lead=historyOf(g)[0],all=parents(lead),seen=all.flatMap(a=>a.m),extra=lead.m.filter(i=>!seen.includes(i));
  if(!lead.n||state.month)return '';
  let body=`<h3>${ym(lead.n-3)} 출처 · ${all.length}개 군집</h3>`;
  for(const o of all){
    const p=o.g;
    const siblings=overlaps(p,dates[lead.n][lead.k]).filter(s=>s.g!==lead&&major(p,s));
    body+=`<details><summary>${esc(name(p))} · ${o.m.length}/${p.m.length}종목 이동</summary>
      ${pin(p,(th(p)?th(p)+' · ':'')+cl(p)+' · '+code(p)+' 보기 '+ico('right'))}<div>${stockList(o.m)}</div>
      ${siblings.length?'<p>같은 출처에서 갈라진 군집</p>'+siblings.map(s=>pin(s.g,esc(name(s.g))+' · '+th(s.g)+' · '+s.m.length+'종목')).join(' '):''}</details>`;
  }
  if(extra.length)body+=`<p class="sub">직전 ${lead.k==='x'?'세부 ':''}분류에 없던 ${extra.length}종목</p>${stockList(extra)}`;
  if(lead.k==='x'){
    const same=overlaps(lead,dates[lead.n].f);
    body+=`<h3>${ym(lead.n)} 같은 날의 기본 지도</h3>`+same.map(o=>pin(o.g,`<span>${esc(name(o.g))}<small>${code(o.g)} · ${cl(o.g)}</small></span><span>${o.m.length}/${o.g.m.length}종목</span>`,'row')).join('');
    body+=`<p class="sub">같은 날의 구성 중첩입니다. 직전 분기의 출처와 구분합니다.</p>`;
  }
  return body;
}
function members(g){
  const prior=oldOf(g),d=deltas(g,prior);
  const group=(title,m,cls)=>`<h3 class="${cls}">${title} · ${m.length}</h3>`+m.map(i=>`<button class="row" data-stock="${i}"><span class="${state.focusStock===i?'sea':''}">${esc(company(i))}</span><span>${esc(sec(i))}</span></button>`).join('');
  const ordered=d.keep.slice().sort((a,b)=>+(b===state.focusStock)-+(a===state.focusStock));
  return (prior?`<p class="sub">${ym(prior.n)} ${code(prior)} ${get(g.t,g.n-3)===prior&&!state.month?'동일 ID':'최대 중첩군'} 대비</p>`+
   group('유지',ordered,'sea')+group('유입',d.enter,'rise')+group('이탈',d.exit,'drop'):group('구성 종목',g.m,''))+
    '<p class="sub">유입·이탈은 해당 군집 기준입니다. 시세 부족이나 식별 기간 변경도 영향을 줄 수 있습니다.</p>';
}
function checks(g){
  const {lead,v,end}=evidence(g);
  const near=dates[g.n][g.k][g.rank];
  let b=`<h3>현재 군집</h3>${sumRow('내부 평균 잔차상관',fmt(g.r))}${sumRow('인접 거리',fmt(g.dist))}
  ${pin(near,esc(name(near))+' '+ico('right'))}`;
  if(state.month||g.k==='a')return b+'<div class="callout">독립성은 기본·세부 테마의 분기 변화에서 확인합니다.</div>';
  const hs=historyOf(g);
  if(v){
    const rival=dates[lead.n][g.k][v.rival];
    b+=`<h3>${ym(lead.n+3)} 후속 검증</h3><div class="callout"><strong>${v.independent?'독립성 조건 통과':v.coverage?'독립성 미충족':'관측 자료 부족'}</strong><br>${ym(lead.n)} 형성 이후의 수익률만 사용했습니다.</div>
    ${sumRow('ID 계승',v.kept?'유지':'미계승')}
    ${sumRow('후속 내부 상관',fmt(v.inner))}${sumRow('인접 군집과 교차상관',fmt(v.cross))}
    ${sumRow('확인 종목 · 내부 / 인접',v.observed+'/'+lead.m.length+' · '+v.other+'/'+rival.m.length)}
    ${v.siblings.map(([i,c])=>sumRow('형제 군집 C'+pad(i+1,3),fmt(c))).join('')}
    ${v.origins.map(([a,b,c])=>sumRow('출처 C'+pad(a+1,3)+' × C'+pad(b+1,3),fmt(c))).join('')}
    ${sumRow('원래 구성 유지율',pct(v.shared/lead.m.length))}
    ${sumRow('후속 군집에서 차지한 비중',pct(v.shared/v.nextSize))}
    ${sumRow('우선 검토',!v.independent?'보류':v.bilateral?'양방향 70%':v.expansion?'확장 예외':'관찰 유지')}
    <p class="sub">우선 검토 조건은 이 표본에서 조정한 가설입니다. 사업 근거나 출시 적합성은 미확인입니다.</p>`;
  }else b+=`<p class="callout">${lead.event?'형성 후 다음 분기까지 확인이 필요합니다.':'첫 관측 시점에 주요 재편이 없었습니다.'}</p>`;
  if(end)b+=sumRow('두 분기 후',end==='maintained'?'연속 유지':'관찰 종료');
  if(g.k==='x')b+='<h3>기본 지도와 일치</h3>'+hs.map(r=>sumRow(ym(r.n),match(r)?code(match(r))+' · '+cl(match(r)):'미일치')).join('');
  return b;
}
function archiveCases(){
  let out='';
  for(const t of cases){
    const h=tracks.get(t).filter(g=>g.n<=state.n);
    if(!h.length)continue;
    const g=h.at(-1),lead=h[0];
    const outcome=state.n>=lead.n+6?dates[lead.n+6].end[t]:null;
    const label=outcome==='lost'?'계승 중단':outcome==='reorganized'?'추가 재편':outcome==='maintained'?'두 분기 지속':eventLabel(g);
    out+=`<button class="row" data-case="${t}"><span><b>${esc(name(g))}</b><small>${ym(lead.n)} · ${eventText[lead.event]} · ${h.map(u=>u.m.length).join(' → ')}</small></span><span class="chip">${label}</span></button>`;
  }
  return out||'<p class="sub">해당 시점까지 형성된 비교 사례가 없습니다.</p>';
}
function comparison(){
  const cohort=[];
  for(let n=3;n<=state.n;n+=3){
    for(const [id,v] of Object.entries(dates[n].v)){
      if(!v.extra)continue;
      const g=get(id,n-3);
      const end=n+3<=state.n?dates[n+3].end[id]:null;
      cohort.push({g,v,end});
    }
  }
  const priority=cohort.filter(x=>x.v.priority),due=priority.filter(x=>x.end);
  const total=due.filter(x=>x.end==='maintained').length;
  const list=cohort.map(({g,v,end})=>`<button class="row" data-case="${g.t}"><span><b>${esc(name(g))}</b>
    <small>${ym(g.n)} · ${eventText[g.event]} · ${cl(g)} · ${v.priority?'우선 검토':'관찰 유지'}</small></span>
    <span>${({maintained:'지속',reorganized:'추가 재편',lost:'계승 중단'})[end]||'후속 대기'}</span></button>`).join('');
  modal(boxTitle('테마의 서로 다른 경로')+`<p>${stamp(state.n)}까지 관측한 사례입니다. 항목을 선택해 마지막 관측 또는 계승이 끝난 이유를 확인하세요.</p>
    ${archiveCases()}
    <div class="callout"><strong>추가 독립 후보 ${cohort.length}건 · 우선 검토 ${priority.length}건</strong>
    <br>형성일에 기본 지도와 일치하지 않았던 후보 중 우선 검토 대상을 집계했습니다.
    ${due.length?'두 분기 관측 가능 '+due.length+'건 중 '+total+'건이 지속됐습니다.':'아직 두 분기를 확인하기 어렵습니다.'}</div>
    ${list?'<details><summary>추가 독립 후보 전체 보기</summary>'+list+'</details>':''}`);
}
function caseReview(t){
  const limit=state.n,h=tracks.get(+t).filter(g=>g.n<=limit);
  if(!h.length)return;
  const g=h.at(-1),day=g.n+3;
  if(day<=limit){
    const parts=overlaps(g,dates[day][g.k]),who=parts.filter(x=>major(g,x));
    const label=who.length>=2?'추가 분화':['merge','both'].includes(parts[0]?.g.event)?'다른 군집과 융합':'동일성 상실';
    modal(boxTitle(name(g))+`<p>${ym(g.n)}의 ${g.m.length}종목이 다음 분기에 이동한 경로입니다.</p>
      ${alluvial(g,Math.min(530,root.clientWidth-60))}${legendFlow()}
      <h3>${ym(day)} · ${label}</h3><p>연속 계승이 끝났습니다. 도착 군집을 선택하여 새 계보를 확인할 수 있습니다.</p>
      ${parts.map(x=>pin(x.g,`<span>${esc(name(x.g))}<small>${cl(x.g)} · ${code(x.g)}</small></span><span>${x.m.length}종목 이동</span>`,'row')).join('')}
      <p>기존 ${g.m.length}종목 중 ${parts.reduce((s,x)=>s+x.m.length,0)}종목을 후속 군집에서 확인했습니다.</p>${pin(g,ym(g.n)+' 마지막 관측으로 이동','cta')}`);
    return;
  }
  jump(g);state.mode='flow';state.tab='members';render();
}
function story(g,w){
  if(g.k==='a'){
    const children=overlaps(g,cur().f);
    return `<p class="sub">현재 대분류에 속한 기본 테마 ${children.length}개</p>${children.map(o=>groupRow(o.g)).join('')}<div class="callout">대분류는 기준일의 탐색 경로입니다. 장기 테마의 계보는 기본·세부 테마에서 확인하세요.</div>`;
  }
  const hist=historyOf(g),first=hist[0],p=parents(first),off=overlaps(first,dates[first.n].f)[0];
  const hs=hist.find(match);
  let note='';
  if(!state.month&&first.event&&g.k==='x'){
    const majorOrigins=p.filter(a=>major(first,a));
    const src=majorOrigins.map(x=>x.g.m.length+'종목 중 '+x.m.length+'개').join(', ');
    const prevN=first.m.length-p.reduce((s,x)=>s+x.m.length,0);
    note=(src?ym(first.n-3)+' 출처에서 '+src+'가 이어졌습니다. ':'')+
      (prevN?prevN+'종목은 직전 분기 분류에 없었습니다. ':'')+
      (off&&!match(first)?ym(first.n)+' 기본 지도에서는 '+off.g.m.length+'종목 중 '+off.m.length+'개가 겹쳤습니다. ':'')+
      (hs?'기본 지도와 처음 일치한 시점은 '+ym(hs.n)+'입니다.':'');
  }
  let s=`<div class="line"><h3>구성 종목의 이동</h3><button class="link" data-mode="flow">계보 확대 ${ico('right')}</button></div>`;
  if(flowSet(g).length>1)s+=alluvial(g,w)+legendFlow();
  const m=parents(first).filter(a=>major(first,a));
  if(!state.month&&m.length>1)s+=merger(first,m,w,false);
  s+=`<div class="callout">${esc(note||description(g))}</div><div>${timeline(g)}</div>`;
  if(g.k==='f'&&!state.month){
    const peers=overlaps(g,cur().x);
    s+=`<h3>겹치는 세부 테마</h3>`+peers.map(x=>pin(x.g,`<span>${esc(name(x.g))}<small>${cl(x.g)} · ${x.g.m.length}종목</small></span><span>${x.m.length} 공통</span>`,'row')).join('');
  }
  if(g.k==='x'&&!state.month){
    const adjacent=overlaps(g,cur().f);
    if(first!==g)s+='<h3>현재 기본 지도와 중첩</h3>'+adjacent.map(o=>pin(o.g,'<span>'+esc(name(o.g))+'<small>'+cl(o.g)+' · '+o.g.m.length+'종목</small></span><span>'+o.m.length+' 공통</span>','row')).join('');
  }
  return s+origin(g);
}
function groupRow(g){
  return pin(g,`<span><b>${esc(name(g))}</b><small>${esc(g.m.slice(0,3).map(sec).join(' · '))}</small></span><span>${esc(status(g))} · ${g.m.length}</span>`,'row');
}
function panel(){
  const el=$('#ma-panel'),g=state.sel;
  if(!g){
    const list=filtered(state.filter);
    const shown=list.slice(0,state.filter==='all'?6:12);
    el.innerHTML=`<div class="panel-head"><div class="line"><span class="chip">${state.month?'월말 관측':'분기말 관측'}</span><button class="link" data-compare>사례 비교 ${ico('right')}</button></div>
      <h2>${filterName(state.filter)} · ${list.length}개</h2>
      <p class="sub">${state.month?'전월 최대 중첩군 대비 규모 변화입니다.':'같은 날 일치하는 군집은 한 번만 표시합니다.'}</p></div>
      <div class="body">${shown.length?'<h3>지도에서 살펴볼 테마</h3>'+shown.map(groupRow).join(''):'<p class="callout">선택한 변화가 확인되지 않았습니다. 다른 분기 또는 유형을 선택하세요.</p>'}
      ${state.month?'':'<h3>누적 연구 사례</h3>'+archiveCases()}</div>`;
    return;
  }
  const title=name(g),k=state.tab,prev=oldOf(g);
  const n=g.m.length;
  el.innerHTML=`<div class="panel-head"><div class="line"><div class="flex"><span class="chip">${state.month?'월간 관측':highlight(g)}</span><small>통계적 가칭</small></div>
      <div class="flex"><button class="link" data-compare>사례 비교</button><button data-unselect aria-label="선택 해제">${ico('close')}</button></div></div>
      <h2>${esc(title)}</h2>
      <div class="mini"><button class="ids" data-share>${th(g)?th(g)+'  ·  ':''}${cl(g)} ${ico('copy')}</button><span>${keys[g.k]} · ${code(g)}</span></div>
      <div class="facts"><div><small>구성 종목</small><b>${n}개</b></div>
      <div><small>내부 잔차상관</small><b>${fmt(g.r)}</b></div>
      <div><small>${prev?'이전 공통':'첫 관측'}</small><b>${prev?share(g,prev).length+'개':ym(g.n).slice(2)}</b></div></div>
    </div>
    <nav class="tabs">${[['story','진화 과정'],['members','구성 종목'],['tests','검증 근거']].map(([v,l])=>`<button data-tab="${v}" aria-pressed="${k===v}">${l}</button>`).join('')}</nav>
    <div class="body"></div>
    <div class="panel-foot"><button class="cta" data-basket>${state.month?'구성 종목 검토':'바스켓 검토'} ${ico('arrow')}</button></div>`;
  const body=$('.body',el);
  body.innerHTML=k==='story'?story(g,Math.max(215,el.clientWidth-44)):k==='tests'?checks(g):members(g);
}
function merger(g,ps,w,dark){
  const col=dark?'#c8efed':'var(--ink)',W=Math.max(w,220),H=ps.length*39+20;
  const unit=28/Math.max(...ps.map(p=>p.m.length)),left=W*.35,right=W*.73;
  let to=(H-unit*ps.reduce((s,p)=>s+p.m.length,0))/2;
  const paths=ps.map((p,i)=>{
    const from=12+39*i,h=p.m.length*unit,fill=['#43b8a8','#749fe3','#bd98f5','#faac57'][i%4];
    const d=`<g data-go="${p.g.id}"><text x="0" y="${from+13}" fill="${col}" font-size="12">${code(p.g)} · ${p.m.length}개</text><path d="M${left} ${from}C${W*.55} ${from} ${W*.55} ${to} ${right} ${to}v${h}C${W*.55} ${to+h} ${W*.55} ${from+h} ${left} ${from+h}Z" fill="${fill}" opacity=".75"/></g>`;
    to+=h;return d;
  }).join('');
  return `<svg class="flowchart" role="img" aria-label="주요 출처별 유입" viewBox="0 0 ${W} ${H}">${paths}<text x="${right+6}" y="${H/2+4}" font-size="12" fill="${col}">${code(g)}</text></svg>`;
}
function flow(){
  const g=state.sel,box=$('#ma-flow'),expanded=state.mode==='flow'&&!!g;
  box.hidden=!expanded;
  for(const id of ['#ma-legend','#ma-zoom','#ma-marks'])$(id).hidden=expanded;
  if(!expanded){schedule();return}
  const w=box.clientWidth-(root.clientWidth<760?30:50);
  const hs=historyOf(g),first=hs[0],m=parents(first).filter(o=>major(first,o)),prev=oldOf(g);
  stageTitle(state.month?'월간 종목 이동':'테마 계보',th(g)||cl(g));
  box.innerHTML=`<div class="line"><h2>${esc(name(g))}</h2><button data-mode="map" class="outline">지도에서 보기 ${ico('right')}</button></div>
    <p class="sub">${esc(description(g))}</p>
    ${m.length>1&&!state.month?'<h3>형성 직전 주요 출처</h3>'+merger(first,m,w,true):''}
    ${flowSet(g).length>1?alluvial(g,w,true)+legendFlow():'<p class="sub">첫 관측입니다. 후속 분기 자료로 확인합니다.</p>'}
    <div class="trackline">${flowSet(g).map(x=>`<button data-locate="${x.id}" aria-pressed="${x===g}"><b>${ym(x.n)} · ${code(x)}</b><small>${cl(x)} · ${fmt(x.r)}</small></button>`).join('')}</div>
    ${prev?`<div class="line"><h3>${ym(prev.n)} → ${ym(g.n)}</h3><button class="link" data-tab="members">종목별 확인 ${ico('right')}</button></div>
      ${['keep','enter','exit'].map((k,i)=>{const a=deltas(g,prev)[k];return sumRow(['유지','유입','이탈'][i]+' '+a.length+'개',esc(a.slice(0,w>500?7:3).map(sec).join(' · '))+(a.length>(w>500?7:3)?' 외':'')||'—')}).join('')}`:''}
    <p class="sub">단계별 번호는 관측 당시 번호입니다. 날짜를 선택하면 해당 시점으로 이동합니다.</p>`;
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
function identify(){
  const g=state.sel;
  modal(boxTitle('관측 기록 공유')+`<p>${esc(name(g))} · ${stamp(g.n)}</p>
  ${sumRow('가설 계보',th(g)||'미부여') }${sumRow(keys[g.k],cl(g))}${sumRow('관측 번호',code(g))}
  <p>기준일과 분석 버전을 포함한 관측 ID입니다. 검색창에 붙여 넣으면 해당 시점으로 이동합니다.</p>
  <input readonly aria-label="관측 ID" value="${sid(g)}"><p>관측 구간 ${cur().b} ~ ${cur().d} · 자료판 ${D.digest.slice(0,12)} · 모델 V1</p>
  <button class="cta" data-copy-id>관측 ID 복사 ${ico('copy')}</button>`);
}
function help(){
  modal(boxTitle('시장 지형도 읽는 법')+`<div class="modal-body">
    <h3>시장 탐색</h3><p>휠과 ＋로 대분류에서 기본 테마, 세부 테마, 개별 종목까지 확대합니다. 확대 후 드래그로 이동합니다. 종목 단계에서는 중심성이 높은 순서로 펼칩니다.</p>
    <p>원의 크기는 종목 수, 밝기는 내부 동조성, 색 고리는 변화 유형입니다. 등고선은 투영된 종목 밀도입니다. 점선은 이전 출처, 실선은 같은 ID의 이동입니다.</p>
    <h3>거리와 한계</h3><p>최근 252거래일의 시장 1요인을 제거하고 잔차를 ±3표준편차로 제한했습니다. 군집 평균 잔차 수익률의 상관거리 √((1−ρ)/2)를 가까운 군집에 더 큰 가중치를 둔 다차원척도법으로 투영했습니다. 직전 월과 겹친 종목으로 방향을 정렬했습니다.</p>
    <p>기본 테마의 실제 거리와 화면 거리 간 순위상관은 ${fmt(cur().score)}입니다. 2차원 투영에는 왜곡이 있습니다. 검증 근거의 인접 거리를 함께 보세요.</p>
    <h3>변화와 계보</h3><p>분기말에는 같은 트리의 대분류 80개와 기본 테마 180개를 사용합니다. 보조 탐색 결과는 실제 구성 중첩으로 연결합니다. 월간은 전월 최대 중첩군과 규모를 비교하며 ID를 새로 부여하지 않습니다.</p>
    <p>양쪽 60% 이상, 서로의 단독 최대 중첩, 주요 재편 없음을 모두 충족하면 군집 ID를 이어갑니다. 5종목 이상, 양쪽 25% 이상, 내부 상관 각각 0.20 이상인 주요 연결이 여러 방향으로 생기면 분화·융합으로 봅니다. 복합은 두 필터에서 모두 볼 수 있습니다.</p>
    <p>신규 형성은 5종목 이상, 내부 상관 0.20 이상, 전원 직전 관측, 3개 이상 출처에 최대 40%, 주요 재편 제외입니다.</p>
    <h3>독립 후보와 지속</h3><p>다음 분기에 ID를 유지하고 양쪽 80% 이상 관측된 상태에서 내부 동조성이 인접군보다 높아야 합니다. 분화는 형제와 비교하고 융합은 출처 간 동조성도 확인합니다. 두 분기 이어지면 지속으로 표시합니다. 70% 중첩 또는 80% 잔존과 기본 지도 일치는 우선 검토용 사후 기준입니다.</p>
    <p>테마 이름과 계보는 통계적 가설입니다. 사업 근거와 ETF 출시 적합성은 검증하지 않았습니다. 미국 주식 USD 수정종가 · ${cur().b} ~ ${cur().d} · ${cur().total.toLocaleString()}종목 중 ${cur().n.toLocaleString()}종목 · ${D.ref.slice(0,7)}.</p>
    </div>`);
}
