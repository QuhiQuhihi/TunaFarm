const $ = (s,root=document)=>root.querySelector(s);
const data=JSON.parse($("#data").textContent);
const dialog=$("#overlay");
const tabs={overview:"ETF 개요",price:"가격 · NAV",basket:"설정 바스켓",risk:"위험 기여도",
  compare:"ETF 비교",study:"전략 비교",hypothesis:"연구 가설",sources:"자료 출처"};
const screens={overview,price:pricePanel,basket:()=>basketView(false),risk:()=>basketView(true),
  compare:compareView,study:studyView,hypothesis,sources};
const finite=Number.isFinite;
const h=v=>String(v??"").replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;").replaceAll("'","&#39;");
const num=(v,n=2)=>finite(v)?v.toLocaleString("ko-KR",{minimumFractionDigits:n,maximumFractionDigits:n}):"—";
const percent=v=>finite(v)?num(v)+"%":"—";
const weight=v=>finite(v)?percent(v*100):"—";
const signed=(v,n=2)=>finite(v)?(v>0?"+":"")+num(v,n):"—";
function points(v,n=2){
  if(!finite(v)) return "—";
  const pp=v*100;
  if(n===2 && Math.abs(pp)<.005 && pp!==0) return (pp>0?"+":"")+pp.toPrecision(2)+"%p";
  return signed(pp,n)+"%p";
}
const tone=(v,base)=>!finite(v)||!finite(base)?"flat":v>base?"up":v<base?"down":"flat";
const kst=v=>h(new Date(v).toLocaleString("sv-SE",{timeZone:"Asia/Seoul"}));
const asset=r=>({Stock:"보통주",Preferred:"우선주",DR:"주식예탁증서",Cash:"현금",Future:"선물",ETF:"ETF"}[r.asset_type]||"미확인");
const empty=t=>`<div class="empty">${h(t)}</div>`;
const note=t=>`<div class="warning">${icon("info",17)}${h(t)}</div>`;
const stat=(name,value)=>`<div><small>${name}</small><strong>${value}</strong></div>`;
const external=(url,text)=>url.startsWith("https://")?`<a href="${h(url)}" target="_blank" rel="noopener noreferrer">${h(text)}${icon("external",15)}</a>`:h(text);
const choice=(key,value,label,pressed,title)=>`<button data-${key}="${h(value)}" aria-pressed="${pressed}" ${title?`title="${h(title)}" aria-label="${h(title)}"`:""}>${label}</button>`;
const filterRows=(rows,q)=>rows.filter(r=>`${r.name} ${r.id}`.toLowerCase().includes(q.trim().toLowerCase()));
const byId=id=>data.funds.find(f=>f.id===id);
let fund=data.funds[0],peer=data.funds[1],view="develop",query="",sortKey="weight",sortDir=-1;
let windowSize=fund?.studies["60"]?"60":Object.keys(fund?.studies||{})[0],chartType="candle",months=6,filter="전체",toastTimer;
const work=createWorkspace();
if(!work.connected&&fund) view="overview";
const saved=new Set();
try {
  for(const id of JSON.parse(localStorage.getItem("tuna.explorer.saved")||"[]")) if(byId(id)) saved.add(id);
} catch { /* Browsers can disable local file storage. Keep this session usable. */ }

function toast(message){
  clearTimeout(toastTimer);
  $("#notice").textContent=message;
  toastTimer=setTimeout(()=>$("#notice").textContent="",2600);
}

function star(f,full=false){
  const on=saved.has(f.id);
  const label=on?"관심 ETF 해제":"관심 ETF 추가";
  return `<button data-favorite="${h(f.id)}" class="star ${full?"outline":"icon"}" title="${label}" aria-label="${label}" aria-pressed="${on}">${icon("star",18)}${full?"<span>관심 ETF</span>":""}</button>`;
}

function themeButton(){
  const light=document.body.classList.contains("light");
  $("#theme").innerHTML=icon(light?"moon":"sun",21);
  $("#theme").title=light?"어두운 테마":"밝은 테마";
  $("#theme").setAttribute("aria-label",$("#theme").title);
}

// One rail for every screen. The ETF-only controls live alongside the selected ETF.
function installRail(){
  const shortcut=(key,glyph,title)=>`<button data-step="${key}" title="${title}">
    <span>${icon(glyph,22)}</span>${title}</button>`;
  $("#rail").innerHTML=shortcut("inbox","idea","아이디어 발굴")+shortcut("atlas","atlas","시장 지형도")+
    shortcut("discovery","grid","종목 발굴")+
    shortcut("strategy","flask","전략 연구")+"<hr>"+
    shortcut("launch","calendar","출시 판단")+shortcut("outlook","line","종합 전망")+
    shortcut("analysis","compare","타이밍 분석")+"<hr>"+
    shortcut("etf","candle","ETF 리서치")+shortcut("knowledge","book","연구 기록")+
    `<button data-action="help"><span>${icon("help",22)}</span>도움말</button>`;
}

function navigation() {
  for(const btn of $("#globalNav").children) {
    if(btn.dataset.desk===(work.active()?view:"library")) btn.setAttribute("aria-current","page");
    else btn.removeAttribute("aria-current");
  }
  const active=work.active()?work.tabKey():"etf";
  for(const btn of document.querySelectorAll("#rail [data-step]")){
    if(btn.dataset.step===active) btn.setAttribute("aria-current","page");
    else btn.removeAttribute("aria-current");
  }
  if(work.active()){ $("#instrument").innerHTML=""; return; }
  const library=work.etfHeader();
  if(!fund){
    $("#instrument").innerHTML=`<div class="wrap">${library}</div>`;
    return;
  }
  $("#instrument").innerHTML=`<div class="wrap">${library}
    ${view==="list"||view==="favorites"?"":`<div class="fund-head">
      <h1><button data-action="search" title="다른 ETF 선택"><span class="badge" aria-hidden="true">ACE</span>
        <span>${h(fund.name)}</span>${icon("down",19)}</button></h1>
      <span class="ticker">${h(fund.id)}</span><span class="style">${h(fund.style)}</span>
      <span class="date">${icon("calendar",16)}${h(fund.date.replaceAll("-","."))}</span>
      ${star(fund,true)}
      <button data-go="compare" class="primary">${icon("plus",17)}ETF 비교</button>
    </div>`}
    <nav id="fundTabs" aria-label="ETF 분석 탭">${Object.entries({...tabs,list:"ETF 목록",favorites:"관심 ETF"}).map(([id,t])=>
      `<button data-go="${id}" ${id===view?'aria-current="page"':""}>${t}</button>`).join("")}</nav></div>`;
  const tab=$("#fundTabs [aria-current]");
  if(tab.offsetLeft+tab.offsetWidth>$("#fundTabs").clientWidth) $("#fundTabs").scrollLeft=tab.offsetLeft-55;
}

function listRows(){
  const funds=filterRows(data.funds,query).filter(f=>(view!=="favorites"||saved.has(f.id)) && (filter==="전체"||f.style===filter));
  if(!funds.length) return empty(view==="favorites"&&!saved.size?"관심 ETF 없음 · ETF 개요의 별표로 추가 가능":"검색 조건에 맞는 ETF 없음");
  return table(["관심","ETF 이름","방식","기준일","종가 (원)","NAV (원)","괴리율 (bp)","상위 3개","공시 항목"],
    funds.map(f=>{
      const r=f.nav.at(-1);
      return `<tr><td>${star(f)}</td><td><button class="security" data-fund="${h(f.id)}">${h(f.name)} <small>${h(f.id)}</small></button></td>
        <td>${h(f.style)}</td><td>${h(f.date)}</td><td>${num(r.close,0)}</td>
        <td>${num(r.nav)}</td><td>${signed(r.premium_bps)}</td>
        <td>${bar(f.top3,100)}${percent(f.top3)}</td><td>${f.basket.length}개</td></tr>`;
    }).join(""),"fundlist");
}

function catalog(){
  return `<section class="card page">
    ${heading(view==="favorites"?"관심 ETF":"ETF 목록")}
    <div class="filter"><label>${icon("search",17)}<input type="search" id="fundSearch" placeholder="ETF 이름 또는 코드 검색" aria-label="ETF 이름 또는 코드 검색" value="${h(query)}"></label>
      <div class="group">${["전체","패시브","액티브"].map(k=>choice("filter",k,k,k===filter)).join("")}</div></div>
    <div id="listRows">${listRows()}</div>
  </section>`;
}

function searchResults(q) {
  const matches=[];
  for(const f of data.funds){
    if(filterRows([f],q).length) matches.push(`<button class="result" data-fund="${h(f.id)}">
      <span class="badge">ACE</span><span>${h(f.name)} <small>${h(f.id)}</small></span><small>${h(f.style)}</small>${icon("right",17)}</button>`);
    if(q.trim()){
      for(const r of filterRows(f.basket,q)){
        matches.push(`<button class="result" data-match="${h(r.id)}" data-from="${h(f.id)}"><span>${h(r.name)}
          <small>${h(r.id)}</small><small class="block">${h(f.name)}</small></span>
          <b>${weight(r.weight)}</b>${icon("right",17)}</button>`);
      }
    }
  }
  return matches.join("")||empty("검색어와 일치하는 ETF·공시 종목 없음");
}

function openPanel(title,content){
  dialog.innerHTML=`<div class="modal-head"><h2 id="dialogTitle">${h(title)}</h2>
    <button class="icon" data-action="close" aria-label="닫기">${icon("close")}</button></div>${content}`;
  if(!dialog.open) dialog.showModal();
  dialog.scrollTop=0;
  (dialog.querySelector("input")||dialog.querySelector("button")).focus();
}

function search(){
  openPanel("ETF 및 종목 검색",`<label class="lookup">${icon("search")}<input type="search" id="lookup" aria-label="ETF 및 종목 검색" placeholder="ETF, 공시 종목명 또는 코드" autocomplete="off"></label>
    <div id="matches">${searchResults("")}</div>`);
}

const observer=new ResizeObserver(drawChart);
function render(){
  observer.disconnect();
  const content=$("#content");
  document.title=`${!fund?"ETF 리서치":tabs[view]?fund.name+" · "+tabs[view]:view==="list"?"ETF 목록":"관심 ETF"} | Tuna Farm`;
  navigation();
  work.track();
  if(work.active()){ work.show(); return; }
  if(!fund){
    content.innerHTML=empty("등록된 ETF 공시 없음 · 신상품 개발에서 ETF 없이도 제안 작성 가능");
    return;
  }
  content.innerHTML=(screens[view]?screens[view]():catalog());
  if($("#plot")){ drawChart(); observer.observe($("#plot")); }
}

function go(next,f=fund){
  work.cancelView();
  if(dialog.open) dialog.close();
  document.body.classList.remove("expanded","drawer");
  if(f!==fund){
    fund=f;
    if(fund===peer) peer=data.funds.find(v=>v!==fund);
    if(!fund.studies[windowSize]) windowSize=Object.keys(fund.studies)[0]||"60";
  }
  view=next;
  query=""; filter="전체";
  sortKey=view==="risk"?"risk":"weight"; sortDir=-1;
  render();
  window.scrollTo(0,0);
  $("#content").focus({preventScroll:true});
  updateMenu();
}

function updateMenu(){
  $("#menu").setAttribute("aria-expanded",getComputedStyle($("#rail")).display!=="none");
}

const mobile=matchMedia("(max-width: 760px)");
mobile.addEventListener("change",updateMenu);
const actions={
  search,
  close:()=>dialog.close(),
  theme:()=>{ document.body.classList.toggle("light"); themeButton(); if(work.active()) work.show(); },
  expand:()=>{
    const expanded=document.body.classList.toggle("expanded");
    const btn=$(".expand");
    btn.title=expanded?"크게 보기 닫기":"크게 보기";
    btn.setAttribute("aria-label",btn.title);
    btn.innerHTML=icon(expanded?"close":"expand",17);
  },
  help:()=>openPanel("연구 화면 사용법",`<h3>연구 자료 · ETF 리서치</h3><p>상단 검색 또는 / 키로 ETF·공시 종목 검색. 좌우 방향키로 날짜 이동, 표 버튼으로 같은 기간의 가격 확인. 공개 설정 바스켓과 실제 보유 내역은 구분 필요</p>
    <h3>신상품 개발</h3><p>조사 후보 선택 후 자료를 바탕으로 제안 작성. 기존 제안의 수정은 같은 아이디어 ID에 새 버전으로 추가</p>
    <h3>시장 지형도</h3><p>미국 시장에서 분화·융합한 테마를 고르고 바스켓 검토를 누르세요. 선택한 날짜와 대표 3종목으로 후보를 찾습니다. 저장 후에도 지형도 출처에서 당시 군집으로 돌아올 수 있습니다.</p>
    <h3>출시 타이밍</h3><p>시장·섹터·바스켓별 출시 시점 비교. 종합 전망과 타이밍 분석에서 국면별 근거 확인</p>
    <h3>그 밖의 연구 자료</h3><p>시장·전략 비교, 팀 연구 기록, 공시 검색과 VC 투자 동향</p>
    <p class="caption">이 PC의 연구 원장에 저장 버튼으로 기록 추가. ETF 리서치 저장본 갱신 명령 <code>&amp; ".\\Tuna Farm Explorer.cmd" --refresh</code></p>`)
};

document.addEventListener("click",e=>{
  if(e.target===dialog && !e.target.closest("button")){
    const r=dialog.getBoundingClientRect();
    if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom) dialog.close();
  }
  const button=e.target.closest("button");
  if(!button) return;
  const d=button.dataset;
  if(button.classList.contains("brand")) return work.connected?work.open("home"):go("overview");
  if(button.id==="menu"){ document.body.classList.toggle(mobile.matches?"drawer":"collapsed"); updateMenu(); return; }
  if(d.go) return go(d.go);
  if(d.fund) return go(tabs[view]?view:"overview",byId(d.fund));
  if(d.basket) return go("basket",byId(d.basket));
  if(d.action) return actions[d.action]();
  if(d.desk) return work.open(d.desk);
  if(d.stock||d.match){
    const f=byId(d.from)||fund;
    const r=f.basket.find(row=>row.id===(d.stock||d.match));
    if(d.match) go("basket",f);
    return openPanel(r.name,stockDetail(f,r));
  }
  if(d.favorite){
    const id=d.favorite;
    if(saved.has(id)) saved.delete(id); else saved.add(id);
    let suffix="";
    try { localStorage.setItem("tuna.explorer.saved",JSON.stringify([...saved])); }
    catch { suffix=" (현재 창에서만 유지)"; }
    toast((saved.has(id)?"관심 ETF에 추가했습니다.":"관심 ETF에서 해제했습니다.")+suffix);
    // Keep pending comparison choices and table scroll positions intact.
    if(view!=="favorites"){
      button.setAttribute("aria-pressed",saved.has(id));
      button.title=saved.has(id)?"관심 ETF 해제":"관심 ETF 추가";
      button.setAttribute("aria-label",button.title);
      return;
    }
  } else if(d.filter) filter=d.filter;
  else if(d.months) months=Number(d.months);
  else if(d.chart) chartType=d.chart;
  else if(d.window) windowSize=d.window;
  else if(d.sort){
    sortDir=sortKey===d.sort?-sortDir:-1;
    sortKey=d.sort;
  } else return;
  const [key,value]=Object.entries(d)[0];
  render();
  document.querySelector(`[data-${key}="${CSS.escape(value)}"]`)?.focus({preventScroll:true});
});
document.addEventListener("input",e=>{
  const {id,value}=e.target;
  if(id==="lookup") $("#matches").innerHTML=searchResults(value);
  if(id==="memberSearch"){query=value; $("#stockTable").innerHTML=basketRows(view==="risk");}
  if(id==="fundSearch"){query=value; $("#listRows").innerHTML=listRows();}
  if(id==="peerSelect") $(".pending").textContent=value===peer.id?"":"적용 전 · 이전 비교 결과 표시 중";
});
document.addEventListener("submit",e=>{
  e.preventDefault();
  if(e.target.id!=="peerForm") return;
  peer=byId($("#peerSelect").value);
  render();
  $("#peerSelect").focus({preventScroll:true});
});
document.addEventListener("reset",e=>{ if(e.target.id==="peerForm") $(".pending").textContent=""; });
document.addEventListener("keydown",e=>{
  if(e.key==="Escape"&&!dialog.open){
    if(document.body.classList.contains("expanded")) actions.expand();
    document.body.classList.remove("drawer");
    updateMenu();
  }
  if(e.target.id==="lookup" && e.key==="Enter" && !e.isComposing){
    e.preventDefault();
    $("#matches button")?.click();
  }
  if(e.key==="/"&&!$("dialog[open]")&&!e.ctrlKey&&!e.metaKey&&!e.altKey&&!e.target.matches("input,select,textarea")){
    e.preventDefault(); search();
  }
});
$("#globalNav").innerHTML=`<button data-desk="develop">신상품 개발</button>
  <button data-desk="library">${icon("book",16)}연구 자료</button>`;
$("#menu").innerHTML=icon("menu",22);
$("#search").innerHTML=icon("search",18)+"<span>ETF · 종목명 또는 코드 검색</span><kbd>/</kbd>";
installRail();
themeButton();
render();
updateMenu();
