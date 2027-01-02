// Only the launcher's tab receives the session. Exports stay usable offline.
function sessionKey(){
  if(location.protocol!=="http:"||location.hostname!=="127.0.0.1") return "";
  const token=new URLSearchParams(location.hash.slice(1)).get("session");
  if(token) history.replaceState(null,"",location.pathname);
  try {
    if(token) sessionStorage.setItem("tuna.session",token);
    return sessionStorage.getItem("tuna.session");
  } catch { return token; }
}

// FINOS keeps its registered widgets. Explorer groups them by what the analyst
// is doing and offers each shared lookup once, regardless of the entry point.
// ETF pages are rendered from the local snapshot, without a server widget.
const libraryPages=[
  {id:"etf",name:"ETF 리서치"}, {id:"compare",name:"시장·전략 비교"},
  {id:"knowledge",name:"팀 연구 기록"}, {id:"filings",name:"공시 검색"}, {id:"venture",name:"VC 투자 동향"}
];

function workspacePages(placed){
  const byId=Object.fromEntries(placed.map(tab=>[tab.id,tab]));
  const single=(id,name,params)=>({id,name,widgets:[{id,name,params}]});
  const discovery=single("discovery","종목 발굴 · SVD",[{paramName:"idea_id"},{paramName:"version"}]);
  return {
    develop:[byId.inbox,single("atlas","시장 지형도",[]),discovery,byId.strategy,{...byId.timing,name:"출시 타이밍"}],
    library:libraryPages.map(({id})=>byId[id]).filter(Boolean)
  };
}

function createWorkspace(){
  const token=sessionKey();
  const modes={develop:"신상품 개발",library:"연구 자료"};
  const tabs={develop:"inbox",library:"etf"};
  const timingTitles={launch:"출시 판단",outlook:"종합 전망",analysis:"타이밍 분석"};
  let timingPage="launch",timingMonth="1",source=null,etfPage="overview";
  const pendingAllocations=new Map();
  const editKey=(id,version)=>JSON.stringify([id,String(version||"")]);
  function allocationKey(){
    const record=current.overview.selected;
    if(record) return editKey(record.id,record.version);
    const item=current.library[current.ui.candidate??0];
    return editKey(item.idea_id,item.version);
  }
  function resumeAllocation(){
    const editor=$(".idea-allocation");
    if(!editor||current.widget.id!=="inbox") return;
    const values=pendingAllocations.get(allocationKey());
    if(!values) return;
    for(const field of editor.querySelectorAll("[name]")) field.value=values[field.name];
    const recap=$(".basket-recap",editor);
    if(recap) recap.hidden=true;
    current.ui.allocationEdited=true;
  }
  const discovery=createThemeDiscovery(request,(result,asOf,navigate)=>{
    if(!navigate) return toast("바스켓 저장 완료 · 연구 기록 새로고침");
    directory=null;
    // Back from a just-saved report opens that revision for further work.
    const page=trail[cursor];
    if(page?.screen==="discovery"){
      const detail=trail[cursor-1];
      if(detail?.screen==="inbox"&&!detail.shared.idea_id&&page.landing.detail&&
         detail.landing.detail===page.landing.detail&&page.source?.idea_id===result.idea_id){
        detail.shared={idea_id:result.idea_id,version:String(result.version),experiment_id:""};
        detail.landing.detail="";
        detail.source=null;
      }
      page.shared={idea_id:result.idea_id,version:String(result.version),experiment_id:""};
      page.landing.detail="";
      page.source=null;
    }
    selectIdea(result.idea_id);
    shared.version=String(result.version);
    filters.timing={...filters.timing,timing_date:asOf,timing_method:""};
    tabs.develop=widgets.strategy="strategy";
    go("develop");
    toast("신상품 개발에 저장 · "+result.version+"차");
  },openDiscovery,(id,version)=>pendingAllocations.delete(editKey(id,version)));
  const widgets={},filters={};
  const shared={idea_id:"",version:"",experiment_id:""};
  let directory,serial=0,current,example,receipt="";
  const active=()=>Object.hasOwn(modes,view);
  const isTiming=()=>view==="develop"&&tabs.develop==="timing";
  const tabKey=()=>isTiming()?timingPage:tabs[view];
  let leaveAtlas,lastAtlas;
  const cancelView=()=>{ leaveAtlas?.(); document.body.classList.remove("proof-wide"); serial++; current=null; example=null; receipt=""; };

  // The browser stores an index only. Queries, local IDs and unfinished edits
  // are kept in memory and discarded when this document is closed.
  const landing={progress:"candidates",layout:"list",search:"",detail:""};
  const trail=[];
  let cursor=-1,restoring=false,pendingScroll=null;
  const keyForHistory=crypto.randomUUID();
  const replaceFields=(obj,values)=>{
    for(const key of Object.keys(obj)) delete obj[key];
    Object.assign(obj,structuredClone(values));
  };
  function rememberList(){
    if(cursor>=0&&current?.widget.id==="inbox"){
      trail[cursor].landing={...landing};
      trail[cursor].y=window.scrollY;
    }
  }
  function track(){
    if(!token||restoring) return;
    const screen=tabKey();
    const state=structuredClone({view,screen,tabs,widgets,filters,shared,source,landing,
      timingPage,timingMonth,etfPage,fund:fund?.id,y:0});
    const last=trail[cursor];
    if(last) last.y=window.scrollY;
    const same=last&&last.view===view&&last.screen===screen&&last.landing.detail===landing.detail&&
      last.shared.idea_id===shared.idea_id&&last.fund===fund?.id&&last.source?.idea_id===source?.idea_id;
    if(same){
      if(screen==="launch") state.launchLevel=last.launchLevel;
      trail[cursor]=state;
      return;
    }
    const first=cursor<0;
    trail.splice(++cursor,Infinity,state);
    history[first?"replaceState":"pushState"]({page:cursor,session:keyForHistory},"");
  }
  function returnScroll(){
    if(pendingScroll===null) return;
    const y=pendingScroll;
    pendingScroll=null;
    window.scrollTo(0,y);
  }
  if(token){
    history.scrollRestoration="manual";
    window.addEventListener("popstate",e=>{
      const marker=e.state;
      if(marker?.session!==keyForHistory||!trail[marker.page]) return;
      if(trail[cursor]) trail[cursor].y=window.scrollY;
      cursor=marker.page;
      const state=trail[cursor];
      for(const [key,value] of Object.entries({tabs,widgets,filters,shared,landing})) replaceFields(value,state[key]);
      source=structuredClone(state.source);
      timingPage=state.timingPage;
      timingMonth=state.timingMonth;
      etfPage=state.etfPage;
      pendingScroll=state.y;
      restoring=true;
      try{
        go(state.view,byId(state.fund)||fund);
        if(!active()) returnScroll();
      }finally{restoring=false;}
    });
  }
  function trailNav(){
    if(view!=="develop") return "";
    const inbox=tabs.develop==="inbox";
    if(inbox&&!landing.detail&&!shared.idea_id) return "";
    const prev=trail[cursor-1];
    const step=prev?.screen;
    const names={inbox:prev?.landing.detail||prev?.shared.idea_id?"아이디어 상세":"아이디어 목록",
      atlas:"시장 지형도",discovery:"종목 발굴",strategy:"전략 연구",...timingTitles};
    const title=prev?.view==="develop"?names[step]:"연구 자료";
    return `<nav class="idea-trail" aria-label="이전 화면">
      ${prev&&title!=="아이디어 목록"?`<button data-route-back><span>${icon("right",14)}</span>${title}</button>`:""}
      <button data-idea-list>${icon("table",15)}아이디어 목록</button>
    </nav>`;
  }
  function returnToList(){
    for(let i=cursor-1;i>=0;i--){
      const page=trail[i];
      if(page.screen==="inbox"&&!page.landing.detail&&!page.shared.idea_id){
        return history.go(i-cursor);
      }
    }
    selectIdea("");
    tabs.develop="inbox";
    go("develop");
  }
  function chooseCandidate(index){
    const row=current?.library?.[index];
    if(!row) return;
    rememberList();
    if(row.saved&&row.idea_id&&!row.stocks){
      selectIdea(row.idea_id);
      shared.version=String(row.version||"");
      tabs.develop="inbox";
      return go("develop");
    }
    landing.detail=ideaKey(row);
    current.ui.detail=landing.detail;
    current.ui.candidate=index;
    track();
    updateOverview(current);
    resumeAllocation();
    $("#workResult").insertAdjacentHTML("beforebegin",trailNav());
    window.scrollTo(0,0);
    $("#content").focus({preventScroll:true});
  }

  async function request(body){
    let response;
    try{
      response=await fetch("/api/workspace",{
        method:"POST",credentials:"omit",mode:"same-origin",redirect:"error",cache:"no-store",
        headers:{"Content-Type":"application/json","X-Explorer-Session":token},body:JSON.stringify(body)
      });
    } catch {
      throw new Error("로컬 연결 종료 · Tuna Farm Explorer.cmd 재실행 필요. 저장 중 연결이 끊긴 경우 이력부터 확인");
    }
    const result=await response.json();
    if(!response.ok) throw new Error(deskCopy(result.error)||"연구 자료 조회 불가");
    return result;
  }

  function libraryTabs(){
    return `<nav id="tabs" class="library-tabs" aria-label="연구 자료 탭">${libraryPages.map(t=>
      `<button data-tab="${t.id}" ${t.id===tabs.library?'aria-current="page"':""}>${t.name}</button>`).join("")}</nav>`;
  }

  function etfHeader(){
    tabs.library="etf";
    etfPage=view;
    return libraryTabs();
  }

  function open(key){
    if(key==="home"){
      Object.assign(landing,{progress:"candidates",search:"",detail:""});
      selectIdea("");
      key="inbox";
    }
    if(key==="inbox"&&view==="develop"&&tabs.develop==="inbox"&&(landing.detail||shared.idea_id)) return returnToList();
    if(key==="library") key=tabs.library;
    if(key==="etf") return go(etfPage);
    if(key==="discovery"&&current?.widget.id==="inbox"){
      // Carry explicit edits and selections through either navigation route.
      // The initial preview alone is not a request to load the example.
      const build=$("#researchOverview [data-build-idea],#researchOverview [data-build-source]");
      if(build&&(current.idea||current.ui.candidate!=null||current.ui.allocationEdited)){
        return boardAction(build.dataset,build);
      }
    }
    if(key==="timing") key="launch";
    if(Object.hasOwn(timingTitles,key)){
      if(isTiming()&&current) return showTiming(key);
      tabs.develop="timing";
      timingPage=key;
      return go("develop");
    }
    const mode=modes[key]?key:libraryPages.some(t=>t.id===key)?"library":"develop";
    if(key==="proposal") {
      tabs.develop="inbox";
      selectIdea("");
    } else if(!modes[key]){
      tabs[mode]=key;
      if(key==="discovery"&&shared.idea_id&&!directory?.ideas.some(i=>i.id===shared.idea_id)) selectIdea("");
    }
    go(mode);
    if(key==="proposal") example=exampleDraft(fund);
  }

  function selectIdea(id){
    source=null;
    landing.detail="";
    shared.idea_id=id;
    shared.version=shared.experiment_id="";
    if(filters.timing) filters.timing.timing_method="";
    delete filters.inbox;
  }

  function openDiscovery(row=null){
    const id=row?.idea_id||"";
    selectIdea(row?.saved?id:"");
    if(row?.saved) shared.version=String(row.version||"");
    source=row;
    if(row&&!row.saved&&!row.atlas) landing.detail=ideaKey(row);
    tabs.develop="discovery";
    if(!row) discovery.reset();
    go("develop");
  }

  function context(){
    const pages=directory.pages[view];
    const tab=pages.find(t=>t.id===tabs[view])||pages[0];
    tabs[view]=tab.id;
    const widget=tab.widgets.find(w=>w.id===widgets[tab.id])||tab.widgets[0];
    const uses=key=>widget.params.some(field=>field.paramName===key);
    const idea=directory.ideas.find(i=>i.id===shared.idea_id);
    return {pages,tab,widget,uses,idea,owner:directory.owner};
  }

  const option=(value,label,choice)=>`<option value="${h(value)}" ${String(choice)===String(value)?"selected":""}>${h(label)}</option>`;
  function selectors({idea,uses}){
    if(!uses("idea_id")) return "";
    const titles=directory.ideas.map(i=>i===idea&&i.titles[shared.version]||i.title);
    const options=directory.ideas.map((i,n)=>{
      const name=titles[n],duplicate=titles.indexOf(name)!==titles.lastIndexOf(name);
      return option(i.id,duplicate?name+" · "+i.id:name,shared.idea_id);
    }).join("");
    const named=shared.idea_id&&!idea?option(shared.idea_id,shared.idea_id,shared.idea_id):"";
    const versions=idea&&uses("version")?`<select id="workVersion" aria-label="제안 버전">
      ${option("",`최신 · ${idea.version}차`,shared.version)}
      ${idea.versions.map(v=>option(v,v+"차",shared.version)).join("")}</select>`:"";
    const builder=tabs[view]==="discovery";
    const label=builder?(source?.atlas?"지형도에서 가져온 테마":source?.ref?source.title||"리서치 연결":"새 테마"):isTiming()?"시장만 보기 · 바스켓 선택":
      !shared.idea_id&&tabs.develop==="inbox"?"저장한 제안 바로가기":"모든 아이디어";
    return `<select id="workIdea" aria-label="아이디어 선택"><option value="">${h(label)}</option>
      ${options}${named}${builder?"":'<option value=":lookup">테마 번호 또는 ID 입력…</option>'}</select>${versions}`;
  }

  function workspaceHeader(ctx){
    const {pages,tab,widget,uses,idea}=ctx;
    const actions=widget.params.filter(p=>p.type==="form").map((f,index)=>{
      const proposal=f.paramName==="idea_form";
      const revision=proposal&&idea?`<button class="outline" data-edit="${h(f.paramName)}" data-revise>새 버전 작성</button>`:"";
      const disabled=(!proposal&&uses("idea_id")&&!idea);
      return `${revision}<button class="${index?"outline":"primary"}" data-edit="${h(f.paramName)}"
        ${disabled?'disabled title="검토 대상 선택 필요"':""}>${icon("plus",16)}${h(proposal?"새 아이디어":f.label)}</button>`;
    }).join("");
    const heading=isTiming()?timingTitles[timingPage]:view==="develop"?tab.name:modes[view];
    const productTabs=`<nav id="tabs" aria-label="신상품 개발 탭">${pages.map(t=>
      `<button data-tab="${h(t.id)}" ${t===tab?'aria-current="page"':""}>${h(t.name)}</button>`).join("")}</nav>`;
    const timingTabs=isTiming()?`<nav id="timingTabs" class="work-switch" aria-label="출시 타이밍">${timingNav(timingPage)}</nav>`:"";
    $("#instrument").innerHTML=`<div class="wrap work ${view==="library"?"":"workflow"}">
      <div class="work-head"><h1>${icon(view==="library"?"book":isTiming()?"line":tab.id==="atlas"?"atlas":"flask",23)}<span>${heading}</span></h1>${selectors(ctx)}
        <div class="work-actions">${actions}<button class="icon" title="연구 기록 새로고침" aria-label="연구 기록 새로고침" data-reload>${icon("refresh",18)}</button></div>
      </div>${view==="library"?libraryTabs():productTabs+timingTabs}</div>`;
    const selected=$("#tabs [aria-current]");
    if(selected.offsetLeft+selected.offsetWidth>$("#tabs").clientWidth) $("#tabs").scrollLeft=selected.offsetLeft-55;
    const choices=tab.widgets.length<2?"":`<nav class="work-switch" aria-label="${h(tab.name)} 세부 화면">${tab.widgets.map(w=>
      choice("widget",w.id,h(w.id==="strategy"?"전략 요약":w.name),w===widget)).join("")}</nav>`;
    const help=uses("idea_id")&&!idea&&widget.params.some(p=>p.type==="form"&&p.paramName!=="idea_form")?
      `<p class="work-help">검토할 제안 선택 필요 <button class="link" data-tab="inbox">아이디어 발굴</button></p>`:"";
    const banner=receipt?`<div role="status" class="receipt">${h(receipt)}</div>`:"";
    $("#content").innerHTML=`<div class="work">${trailNav()}${banner}${choices}${help}${filterBar(ctx)}
      <section id="workResult" aria-label="${h(widget.name)}"></section></div>`;
    const activeChoice=$(".work-switch [aria-pressed=true]");
    if(activeChoice&&activeChoice.offsetLeft+activeChoice.offsetWidth>$(".work-switch").clientWidth){
      $(".work-switch").scrollLeft=activeChoice.offsetLeft-50;
    }
  }

  function filterBar({widget}){
    if(widget.id==="inbox") return "";
    if(widget.id==="timing") return timingFilters(widget,shared,filters.timing||{});
    const fields=widget.params.filter(p=>p.type!=="form"&&!["idea_id","version"].includes(p.paramName)&&!(widget.id==="inbox"&&p.paramName==="kind"));
    if(!fields.length) return "";
    const values=filters[widget.id]||{};
    const field=p=>fieldControl(p,p.paramName==="experiment_id"?shared.experiment_id:values[p.paramName]??p.value);
    const more=fields.length<=4?"":`<details ${fields.slice(3).some(p=>values[p.paramName]!==undefined&&values[p.paramName]!==p.value)?"open":""}>
      <summary>상세 조건</summary><div>${fields.slice(3).map(field).join("")}</div></details>`;
    return `<form id="workFilters" autocomplete="off">${fields.slice(0,more?3:4).map(field).join("")}${more}
      <div><button type="submit" class="outline">${icon("search",15)}조회</button>
      <button type="button" class="link" data-clear>초기화</button></div>
      <span class="pending" role="status"></span></form>`;
  }

  function paramsFor(widget){
    const params={theme:document.body.classList.contains("light")?"light":"dark"};
    for(const field of widget.params){
      if(field.type==="form") continue;
      const key=field.paramName;
      params[key]=String(shared[key]??filters[widget.id]?.[key]??field.value??"");
    }
    return params;
  }

  function failure(root,message){
    root.innerHTML=`<section class="card page">${note(message)}<button class="outline" data-reload>다시 조회</button></section>`;
  }

  async function show(refresh=false){
    leaveAtlas?.();
    const ticket=++serial;
    current=null;
    document.title=modes[view]+" | Tuna Farm";
    const content=$("#content");
    if(!token){
      if(view==="library") $("#instrument").innerHTML=`<div class="wrap">${libraryTabs()}</div>`;
      content.innerHTML=`<section class="card page prose"><h1>${modes[view]}</h1><p>현재 화면은 ETF 조회용 저장본</p>
        <p>연구 자료 조회와 기록 저장에는 프로젝트 폴더의 <strong>Tuna Farm Explorer.cmd</strong> 실행 필요</p>
        <button class="outline" data-go="overview">ETF 리서치</button></section>`;
      return;
    }
    const waiting=`<div class="work-wait" role="status">연구 자료 조회 중</div>`;
    try{
      if(!directory||refresh) {
        content.innerHTML=waiting;
        $("#instrument").innerHTML="";
        const loaded=await request({op:"catalog"});
        if(serial!==ticket) return;
        directory={...loaded,pages:workspacePages(loaded.tabs)};
      }
      const ctx=context();
      workspaceHeader(ctx);
      const result=$("#workResult");
      result.innerHTML=waiting;
      const params=paramsFor(ctx.widget);
      if(ctx.widget.id==="atlas"){
        const page=trail[cursor];
        const {atlas}=await request({op:"market_atlas"});
        if(serial!==ticket) return;
        const host=document.createElement("div");
        host.className="market-atlas";
        const shadow=host.attachShadow({mode:"open"});
        shadow.append($("#atlasView").content.cloneNode(true));
        result.replaceChildren(host);
        const dispose=mountMarketAtlas(shadow.querySelector("#tuna-atlas"),atlas,{
          view:page.atlas||lastAtlas,observationId:page.observationId,
          review(origin,members){
            if(serial!==ticket||!host.isConnected) return;
            openDiscovery({atlas:origin,atlasMembers:members,snapshot:atlas.digest,title:origin.title,
              stocks:origin.seeds.map(symbol=>({symbol}))});
          }
        });
        leaveAtlas=()=>{
          page.atlas=lastAtlas=dispose();
          delete page.observationId;
          leaveAtlas=null;
        };
        returnScroll();
        return;
      }
      if(ctx.widget.id==="discovery"){
        const key=ctx.idea?.id||"";
        const init=await discovery.context(key,key?shared.version:"",source);
        if(serial!==ticket) return;
        if(source?.atlas&&(init.snapshot!==source.snapshot||init.market!=="us"||
           source.atlas.as_of<init.first||source.atlas.as_of>init.latest)){
          return failure(result,"지형도의 미국 시세 자료판 또는 기준일이 현재 분석 자료와 다릅니다. 같은 자료판을 등록한 뒤 다시 조회하세요.");
        }
        discovery.mount(result,init,key,source);
        // The editor consumes its initial values once. Back should resume
        // subsequent edits instead of overwriting them with that first form.
        trail[cursor].source=structuredClone(source);
        returnScroll();
        return;
      }
      const response=await request({op:"view",widget:ctx.widget.id,params});
      if(serial!==ticket) return;
      const frame=document.createElement("iframe");
      frame.title=ctx.widget.name;
      frame.setAttribute("sandbox","allow-popups allow-popups-to-escape-sandbox");
      frame.referrerPolicy="no-referrer";
      // Only the trusted controls in the parent page can call the workspace.
      const style=`<style>${reportTheme()}</style>`;
      frame.srcdoc=response.html.replace("<head>",`<head><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">`)+style;
      const overview=response.overview;
      if(overview?.selected&&ctx.idea&&!params.version&&ctx.idea.version!==overview.selected.version&&!refresh){
        return show(true);
      }
      current={...ctx,params,overview,ui:{preview:discovery.preview},unavailable:response.overview_unavailable,
        targets:response.targets,version:shared.version||String(ctx.idea?.version||"")};
      if(ctx.widget.id==="timing"){
        current.ui.timingPage=timingPage;
        current.ui.month=timingMonth;
        current.ui.launchLevel=trail[cursor]?.launchLevel;
        timingChoices(overview?.timing);
      }
      if(overview?.ideas) current.library=ideaLibrary(current);
      if(ctx.widget.id==="inbox"&&current.library){
        Object.assign(current.ui,landing);
        const chosen=current.library.findIndex(r=>ideaKey(r)===landing.detail);
        if(chosen>=0) current.ui.candidate=chosen;
      }
      reportShell(current,frame);
      resumeAllocation();
      returnScroll();
      if(example){
        const values=example;
        example=null;
        edit("idea_form",false,values,true);
      }
    } catch(e){
      if(serial===ticket) failure($("#workResult")||content,e.message);
    }
  }

  async function edit(name,revise,exampleValues,fromExample=false){
    if(!current) return toast("조회 완료 후 작성 가능");
    if($("#workFilters .pending")?.textContent) return toast("작성 전 조회 조건 적용 또는 초기화 필요");
    const ctx=current;
    const form=ctx.widget.params.find(p=>p.type==="form"&&p.paramName===name);
    if(!form) return;
    if(ctx.targets&&!ctx.targets.length) return toast("선택한 단계까지 기록한 판단 없음 · 판단 기록에서 작성 가능");
    if(name==="review_form"&&!ctx.targets.some(t=>t.independent)) return toast("다른 작성자의 판단만 독립 검토 가능");
    let initial=exampleValues||{};
    if(revise){
      try{
        const draft=await request({op:"prefill",idea_id:ctx.idea.id,version:ctx.version});
        if(current!==ctx) return;
        initial=draft.values;
      } catch(e){ toast(e.message); return; }
    }
    if($("#editor").open) return;
    openEditor(ctx,form,initial,fromExample,async values=>{
      const result=await request({op:"submit",widget:ctx.widget.id,params:ctx.params,form:name,values,confirm:true});
      if(name==="idea_form"){
        selectIdea(result.idea_id);
        shared.version=String(result.version);
        tabs.develop="inbox";
        track();
        navigation();
      }
      const label={idea_form:"아이디어 초안",report_form:"보고서 초안",
        decision_form:"운용 판단",review_form:"독립 검토",outcome_form:"사후 결과",note_form:"연구 메모"}[name];
      const outcome=result.status?.endsWith("failed")?" 실패 사유 기록":result.added===false?" · 동일 기록 유지":" 저장 완료";
      receipt=[label+outcome,result.version&&result.version+"차",name!=="idea_form"&&(result.id||result.experiment_id||result.idea_id)]
        .filter(Boolean).join(" · ");
      window.scrollTo(0,0);
      show(true);
    });
  }


  function switchPanel(tab,widget=""){
    tabs[view]=tab;
    if(widget) widgets[tab]=widget;
    else delete widgets[tab];
    go(view);
  }

  function openProof(wide){
    const proof=$(".desk-proof");
    document.body.classList.toggle("proof-wide",wide);
    const button=$("[data-wide]",proof);
    button.title=wide?"확대 종료":"자료 확대";
    button.setAttribute("aria-label",button.title);
    button.innerHTML=icon(wide?"close":"expand",17);
    if(!wide) proof.scrollIntoView({block:"start"});
    button.focus({preventScroll:true});
  }
  document.addEventListener("keydown",e=>{
    if(e.key==="Escape"&&document.body.classList.contains("proof-wide")) openProof(false);
  });

  function boardAction(d,button){
    const {ui,widget}=current;
    if(d.strategyId){
      selectIdea(d.strategyId);
      shared.version=d.versionId||"";
      switchPanel("strategy","strategy");
    } else if(d.timingIdea){
      selectIdea(d.timingIdea);
      shared.version=d.timingVersion||"";
      open("launch");
    } else if("themeDevelop" in d){
      tabs.develop="strategy";
      widgets.strategy="strategy";
      go("develop");
    } else if("themeEdit" in d){
      const b=current.overview.timing.basket;
      openDiscovery(b.idea_id?{idea_id:b.idea_id,version:b.version,saved:true}:null);
    } else if("buildIdea" in d||"buildSource" in d){
      const row=d.buildIdea?{idea_id:d.buildIdea,version:d.buildVersion,saved:true}:current.library[Number(d.buildSource)];
      if(!row?.idea_id) return true;
      const pct=$("[name=idea_pct]");
      if(pct&&!pct.reportValidity()) return true;
      const inputs=pct?{seeds:$("[name=idea_seeds]").value.trim(),extras:$("[name=idea_extras]").value.trim(),
        pct:pct.valueAsNumber,mode:$("[name=idea_mode]").value}:null;
      openDiscovery({...row,inputs});
    } else if(d.timingColumn){
      timingScrollTo(Number(d.timingColumn));
    } else if(d.basketDay){
      $("#workFilters [name=timing_date]").value=d.basketDay;
      $("#workFilters").requestSubmit();
    } else if("proof" in d){
      const disclosure=$(".desk-proof").closest("details");
      if(disclosure) disclosure.open=true;
      openProof(false);
    } else if("wide" in d){
      openProof(!document.body.classList.contains("proof-wide"));
    } else if("top" in d) {
      if(document.body.classList.contains("proof-wide")) openProof(false);
      window.scrollTo(0,0);
      $("#content").focus({preventScroll:true});
    } else if(d.draft){
      const row=current.library[Number(d.draft)];
      if(!row) return true;
      if(row.kind==="sample"&&!row.ref) edit("idea_form",false,row.draft,true);
      else if(row.ref){
        const proposal=current.params.idea_id===row.code&&row.analysis?.ref?row.analysis:row;
        const initial={title:proposal.title,...proposal.draft,source_ref:proposal.ref};
        if(row.stocks&&!initial.assets) initial.assets=row.stocks.map(stockLabel).join(", ");
        edit("idea_form",false,initial);
      }
    } else if(d.example){
      go("hypothesis",byId(d.example));
    } else if(d.preset){
      const filters=$("#workFilters");
      const preset={
        revenue:{filing_text:"클라우드",filing_unit:"KRW",filing_metric:"revenue",filing_scope:"body"},
        center:{filing_text:"data center",filing_unit:"USD",filing_metric:"any",filing_scope:"body"},
        audit:{filing_text:"감사의견",filing_unit:"KRW",filing_metric:"any",filing_scope:"audit"}
      }[d.preset];
      for(const [k,v] of Object.entries({...preset,filing_symbol:"",filing_period:"all",filing_minimum:""}))
        filters.elements.namedItem(k).value=v;
      $("details",filters).open=true;
      $(".pending",filters).textContent="조건 적용 전 · 이전 조회 결과";
      filters.elements.filing_text.focus();
    } else if("case" in d){
      selectIdea(d.case);
      go("develop");
    } else if(d.pickIdea){
      selectIdea(d.pickIdea);
      go(view);
    } else if(d.scope==="candidate"){
      chooseCandidate(Number(d.mode));
    } else if("clearSearch" in d){
      landing.search=ui.search="";
      rememberList();
      updateOverview(current);
      $("#ideaSearch")?.focus();
    } else {
      if(d.scope) ui[d.scope]=d.mode;
      else if(d.register) ui.progress=d.register;
      else return false;
      if(d.scope==="launchLevel") trail[cursor].launchLevel=ui.launchLevel;
      if(d.scope==="month") trail[cursor].timingMonth=timingMonth=ui.month;
      if(widget.id==="inbox"){
        Object.assign(landing,{layout:ui.layout,progress:ui.progress});
        rememberList();
      }
      updateOverview(current);
      if(d.register) $(`[data-register="${d.register}"]`)?.focus({preventScroll:true});
      else if(button&&d.scope) $(`[data-scope="${d.scope}"][data-mode="${CSS.escape(d.mode)}"]`)?.focus({preventScroll:true});
    }
    return true;
  }

  function showTiming(key,month){
    timingPage=key;
    document.body.classList.remove("drawer");
    updateMenu();
    for(const b of document.querySelectorAll("#timingTabs [data-timing-page],#rail [data-step]")){
      if((b.dataset.timingPage||b.dataset.step)===key) b.setAttribute("aria-current","page");
      else b.removeAttribute("aria-current");
    }
    $(".work-head h1 span").textContent=timingTitles[key];
    if(month) timingMonth=month;
    track();
    $(".idea-trail")?.remove();
    $("#content .work").insertAdjacentHTML("afterbegin",trailNav());
    if(current){
      current.ui.timingPage=key;
      if(key==="launch") trail[cursor].launchLevel=current.ui.launchLevel;
      if(month) current.ui.month=timingMonth=month;
      updateOverview(current);
      window.scrollTo(0,0);
    }
  }

  document.addEventListener("click",e=>{
    const destination=e.target.closest("#rail [data-step],button[data-tab]")?.dataset;
    if(destination) return open(destination.step||destination.tab);
    if(!active()) return;
    const d=e.target.closest("button")?.dataset;
    if(!d){
      const row=e.target.closest("[data-candidate-row]");
      if(row&&current) boardAction({scope:"candidate",mode:row.dataset.candidateRow});
      return;
    }
    if("routeBack" in d) return history.back();
    if(d.atlasObservation){
      open("atlas");
      trail[cursor].observationId=d.atlasObservation;
      return;
    }
    if("ideaList" in d) return returnToList();
    if(d.edit) return edit(d.edit,"revise" in d);
    if(d.timingPage) return showTiming(d.timingPage,d.month);
    if(isTiming()&&d.scope==="month") timingMonth=d.mode;
    if(current&&boardAction(d,e.target.closest("button"))) return;
    if("reload" in d){ receipt=""; return show(true); }
    if(!("clear" in d||d.widget)) return;
    if(d.widget) widgets[tabs[view]]=d.widget;
    if("clear" in d){
      const {widget,uses}=context();
      delete filters[widget.id];
      if(uses("experiment_id")) shared.experiment_id="";
    }
    go(view);
  });
  document.addEventListener("change",e=>{
    const {id,value}=e.target;
    if(id==="workVersion"){
      shared.version=value; shared.experiment_id="";
      if(filters.timing) filters.timing.timing_method="";
    }
    else if(isTiming()&&e.target.closest("#workFilters")&&e.target.matches("select")){
      if(e.target.name==="experiment_id"){
        const method=$("#workFilters [name=timing_method]");
        if(method) method.value="";
      }
      return $("#workFilters").requestSubmit();
    }
    else if(id==="workIdea"){
      if(value===":lookup"){
        e.target.value=shared.idea_id;
        return openPanel("테마 번호 또는 아이디어 ID",`<form id="lookupIdea" autocomplete="off">
          <label class="lookup">${icon("search")}<input name="ident" aria-label="테마 번호 또는 아이디어 ID" required maxlength="96"></label>
          <button type="submit" class="primary">조회</button></form>`);
      }
      selectIdea(value);
    } else return;
    go(view);
  });
  document.addEventListener("input",e=>{
    if(e.target.id==="ideaSearch"&&current?.widget.id==="inbox"){
      landing.search=current.ui.search=e.target.value;
      rememberList();
      $("#ideaResults").innerHTML=ideaResults(current);
      const recent=$(".idea-resume");
      if(recent) recent.hidden=!!landing.search;
      return;
    }
    const editor=e.target.closest(".idea-allocation");
    if(editor){
      if(current) current.ui.allocationEdited=true;
      if(e.target.name==="idea_pct") $("[name=idea_mode]",editor).value="optimized";
      if(current?.widget.id==="inbox"){
        const fields=Array.from(editor.querySelectorAll("[name]"),v=>[v.name,v.value]);
        pendingAllocations.set(allocationKey(),Object.fromEntries(fields));
      }
      const recap=$(".basket-recap",editor);
      if(recap) recap.hidden=true;
    }
    if(e.target.closest("#workFilters")) $("#workFilters .pending").textContent="조건 적용 전 · 이전 조회 결과";
  });
  document.addEventListener("submit",e=>{
    if(e.target.id==="lookupIdea"){
      e.preventDefault();
      selectIdea(e.target.elements.ident.value.trim());
    } else if(e.target.id==="workFilters"){
      e.preventDefault();
      const values=Object.fromEntries(new FormData(e.target));
      if("experiment_id" in values){
        if(filters.timing&&shared.experiment_id!==values.experiment_id.trim()) filters.timing.timing_method="";
        shared.experiment_id=values.experiment_id.trim();
      }
      filters[context().widget.id]=values;
    } else return;
    go(view);
  });
  return {active,show,open,tabKey,track,cancelView,etfHeader,connected:!!token};
}

function reportTheme(){
  const colors=getComputedStyle(document.body);
  const mapping={bg:"panel",panel:"surface",track:"track",line:"line",ink:"fg",quiet:"secondary",accent:"mint",blue:"blue",warn:"warn",hint:"strip",hold:"down"};
  const variables=Object.entries(mapping).map(([k,v])=>`--${k}:${colors.getPropertyValue("--"+v)};`).join("");
  return `html,body {margin:0;background:${colors.getPropertyValue("--panel")};scrollbar-width:thin}
  body .tf,body .tf.light {${variables} font:14px/1.65 "Segoe UI","Malgun Gothic",sans-serif;padding:clamp(12px,1.6vw,24px)}
  body .tf .origin {background:var(--hint);border-radius:10px}
  body .tf :is(h1,h2,h3) {letter-spacing:-.5px} body .tf h1{font-size:20px}
  body .tf :is(code,.mono) {user-select:all;font-size:13px}
  body .tf .section-head {padding:8px 0;margin:16px 0 4px;gap:10px}
  body .tf .section-head h2{font-size:16px}
  body .tf .metrics{margin:12px 0;border-radius:9px;background:var(--hint);border:1px solid var(--line);padding:16px 12px}
  body .tf .metrics .metric {padding-inline:13px}
  body .tf .notice{border-radius:0 6px 6px 0;line-height:1.7;padding-block:12px}
  body .tf .scroll {max-height:52vh;border:1px solid var(--line);border-radius:8px}
  body .tf th{background:var(--panel);color:var(--quiet);font-weight:550}
  body .tf td,body .tf th{padding:11px 12px}
  body .tf details.evidence>summary{padding:11px 4px}
  body .tf .panel,body .tf article.card{border-radius:10px}
  body .tf .origin{padding:17px 18px}
  body .tf .origin h3{line-height:1.55;font-size:16px}
  body .tf .intake{gap:14px}`;
}
