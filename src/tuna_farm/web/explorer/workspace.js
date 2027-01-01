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

function createWorkspace(){
  const token=sessionKey();
  const modes={develop:"신상품 개발",manage:"출시 상품 관리"};
  const tabs={develop:"inbox",manage:"brief"};
  const widgets={},filters={};
  const shared={fund_id:fund?.id||"",stage:"monitor",idea_id:"",version:"",experiment_id:""};
  let directory,serial=0,current,example,receipt="";
  const active=()=>view==="manage"||view==="develop";
  const tabKey=()=>tabs[view]?.replace(/_m$/,"");
  const hasFund=id=>directory?.funds.some(f=>f.id===id);
  const selectFund=id=>{
    if(id===shared.fund_id) return;
    shared.fund_id=id;
    shared.stage="monitor";
    for(const tab of directory?.tabs||[]) if(tab.manage) for(const w of tab.widgets) delete filters[w.id];
  };
  const cancelView=()=>{ document.body.classList.remove("proof-wide"); serial++; current=null; example=null; receipt=""; };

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

  function open(key){
    const mode=key==="manage"||(["filings","knowledge"].includes(key)&&view==="manage")?"manage":"develop";
    if(key==="proposal") {
      tabs.develop="inbox";
      selectIdea("");
    } else if(!modes[key]) tabs[mode]=key+(mode==="manage"?"_m":"");
    go(mode);
    if(key==="proposal") example=exampleDraft(fund);
  }

  function selectIdea(id){
    shared.idea_id=id;
    shared.version=shared.experiment_id="";
    delete filters.inbox;
  }

  function context(){
    const pages=directory.tabs.filter(t=>t.manage===(view==="manage"));
    const tab=pages.find(t=>t.id===tabs[view])||pages[0];
    tabs[view]=tab.id;
    const widget=tab.widgets.find(w=>w.id===widgets[tab.id])||tab.widgets[0];
    const item=directory.funds.find(f=>f.id===shared.fund_id);
    const uses=key=>widget.params.some(field=>field.paramName===key);
    const stage=item?.stages.find(s=>s.id===(uses("stage")?shared.stage:"monitor"));
    const idea=directory.ideas.find(i=>i.id===shared.idea_id);
    return {pages,tab,widget,uses,item,stage,idea,owner:directory.owner};
  }

  const option=(value,label,choice)=>`<option value="${h(value)}" ${String(choice)===String(value)?"selected":""}>${h(label)}</option>`;
  function selectors({item,idea,uses,stage}){
    if(uses("fund_id")){
      const products=directory.funds.map(f=>option(f.id,f.name+" · "+f.id,item?.id)).join("");
      const phases=uses("stage")&&item?`<select id="workStage" aria-label="검토 단계">
        ${item.stages.map(s=>option(s.id,s.label,shared.stage)).join("")}</select>`:"";
      const stamp=stage&&uses("stage")?`<span class="work-date">${icon("calendar",16)}${kst(stage.as_of).slice(0,16)} KST</span>`:"";
      return `<select id="workFund" aria-label="관리 ETF"><option value="">ETF 선택</option>${products}</select>${phases}${stamp}`;
    }
    if(!uses("idea_id")) return "";
    const options=directory.ideas.map(i=>option(i.id,(i===idea&&i.titles[shared.version]||i.title)+" · "+i.id,shared.idea_id)).join("");
    const named=shared.idea_id&&!idea?option(shared.idea_id,shared.idea_id,shared.idea_id):"";
    const versions=idea&&uses("version")?`<select id="workVersion" aria-label="제안 버전">
      ${option("",`최신 · ${idea.version}차`,shared.version)}
      ${idea.versions.map(v=>option(v,v+"차",shared.version)).join("")}</select>`:"";
    return `<select id="workIdea" aria-label="아이디어 선택"><option value="">모든 아이디어</option>
      ${options}${named}<option value=":lookup">테마 번호 또는 ID 입력…</option></select>${versions}`;
  }

  function workspaceHeader(ctx){
    const {pages,tab,widget,uses,idea,item,stage}=ctx;
    const actions=widget.params.filter(p=>p.type==="form").map((f,index)=>{
      const proposal=f.paramName==="idea_form";
      const revision=proposal&&idea?`<button class="outline" data-edit="${h(f.paramName)}" data-revise>새 버전 작성</button>`:"";
      const disabled=uses("fund_id")&&(!item||!stage) || (!proposal&&uses("idea_id")&&!idea);
      return `${revision}<button class="${index?"outline":"primary"}" data-edit="${h(f.paramName)}"
        ${disabled?'disabled title="검토 대상 선택 필요"':""}>${icon("plus",16)}${h(proposal?"새 아이디어":f.label)}</button>`;
    }).join("");
    $("#instrument").innerHTML=`<div class="wrap work">
      <div class="work-head"><h1>${icon(tab.manage?"book":"flask",23)}${modes[view]}</h1>${selectors(ctx)}
        <div class="work-actions">${actions}<button class="icon" title="연구 기록 새로고침" aria-label="연구 기록 새로고침" data-reload>${icon("refresh",18)}</button></div>
      </div><nav id="tabs" aria-label="${modes[view]} 탭">${pages.map(t=>
        `<button data-tab="${h(t.id)}" ${t===tab?'aria-current="page"':""}>${h(t.name)}</button>`).join("")}</nav></div>`;
    const selected=$("#tabs [aria-current]");
    if(selected.offsetLeft+selected.offsetWidth>$("#tabs").clientWidth) $("#tabs").scrollLeft=selected.offsetLeft-55;
    const choices=tab.widgets.length<2?"":`<nav class="work-switch" aria-label="${h(tab.name)} 세부 화면">${tab.widgets.map(w=>
      choice("widget",w.id,h(w.name),w===widget)).join("")}</nav>`;
    const help=uses("idea_id")&&!idea&&widget.params.some(p=>p.type==="form"&&p.paramName!=="idea_form")?
      `<p class="work-help">검토할 제안 선택 필요 <button class="link" data-tab="inbox">아이디어 발굴</button></p>`:"";
    const banner=receipt?`<div role="status" class="receipt">${h(receipt)}</div>`:"";
    $("#content").innerHTML=`<div class="work">${banner}${choices}${help}${filterBar(ctx)}
      <section id="workResult" aria-label="${h(widget.name)}"></section></div>`;
    const activeChoice=$(".work-switch [aria-pressed=true]");
    if(activeChoice&&activeChoice.offsetLeft+activeChoice.offsetWidth>$(".work-switch").clientWidth){
      $(".work-switch").scrollLeft=activeChoice.offsetLeft-50;
    }
  }

  function filterBar({widget}){
    if(widget.id==="inbox"&&shared.idea_id) return "";
    const fields=widget.params.filter(p=>p.type!=="form"&&!["fund_id","stage","idea_id","version"].includes(p.paramName));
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
    const ticket=++serial;
    current=null;
    document.title=modes[view]+" | Tuna Farm";
    const content=$("#content");
    if(!token){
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
        directory=loaded;
      }
      const ctx=context();
      workspaceHeader(ctx);
      const result=$("#workResult");
      if(ctx.uses("fund_id")&&(!ctx.item||ctx.uses("stage")&&!ctx.stage)){
        result.innerHTML=empty("등록된 공시와 일치하는 ETF 및 검토 단계 선택 필요");
        return;
      }
      result.innerHTML=waiting;
      const params=paramsFor(ctx.widget);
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
      const period=ctx.widget.id==="funds"&&params.view==="nav"?String(params.window==="all"?overview?.nav?.length:params.window):"60";
      current={...ctx,params,overview,ui:{period},unavailable:response.overview_unavailable,
        targets:response.targets,version:shared.version||String(ctx.idea?.version||"")};
      if(overview?.ideas) current.library=ideaLibrary(current);
      if(overview?.fund?.date){
        const stamp=document.createElement("span");
        stamp.className="work-date";
        stamp.innerHTML=icon("calendar",16)+boardDate(overview.fund.date)+" 기준";
        $(".work-actions").before(stamp);
      }
      reportShell(current,frame);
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
        tabs.develop="strategy";
        widgets.strategy="strategy";
      }
      if(name==="study_form") shared.experiment_id=values.experiment_id;
      const label={idea_form:"아이디어 초안",report_form:"보고서 초안",study_form:"실험",method_form:"실험 단계",
        decision_form:"운용 판단",review_form:"독립 검토",outcome_form:"사후 결과",score_form:"독립 평가",verdict_form:"개발 판단",note_form:"연구 메모"}[name];
      const outcome=result.status?.endsWith("failed")?" 실패 사유 기록":result.added===false?" · 동일 기록 유지":" 저장 완료";
      receipt=[label+outcome,result.version&&result.version+"차",result.id||result.experiment_id||result.idea_id,
        name==="method_form"&&form.inputParams.find(f=>f.paramName==="operation")?.options.find(o=>o.value===values.operation)?.label]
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

  function teamSearch(value){
    current.ui.search=value;
    const rows=[...document.querySelectorAll("[data-team-name]")];
    for(const row of rows) row.hidden=!row.dataset.teamName.toLowerCase().includes(value.trim().toLowerCase());
    $("#teamNone").hidden=rows.some(row=>!row.hidden);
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
    if(d.panel){
      switchPanel(d.panel,d.section);
    } else if("proof" in d){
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
      if(row.kind==="sample") edit("idea_form",false,row.draft,true);
      else if(row.ref) edit("idea_form",false,{title:row.title,...row.draft,source_ref:row.ref});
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
      if(widget.id==="inbox") switchPanel("strategy");
      else go(view);
    } else if(d.version){
      shared.version=d.version;
      shared.experiment_id="";
      go(view);
    } else if(d.trial){
      shared.experiment_id=d.trial;
      switchPanel(widget.id==="incubation"?"incubation":"validation");
    } else if(d.kindFilter){
      filters.inbox={kind:d.kindFilter,query:""};
      go(view);
    } else if(d.teamFund){
      selectFund(d.teamFund);
      go("manage",byId(d.teamFund)||fund);
    } else if(d.issuer){
      filters.issuer={...filters.issuer,issuer:d.issuer};
      switchPanel("issuer","issuer");
    } else if(d.reviewCase){
      shared.stage=d.reviewCase;
      switchPanel("report","followup");
    } else if(d.record){
      filters.history={query:d.record};
      switchPanel("knowledge_m","history");
    } else {
      const scroll=$(".candidate-table,.candidate-cards");
      const previous=scroll?.scrollTop||0;
      if(d.scope){
        ui[d.scope]=d.mode;
        if(d.scope==="kind") delete ui.candidate;
      } else if(d.teamOrder){
        ui.asc=(ui.sort||"name")===d.teamOrder?ui.asc===false:d.teamOrder==="name";
        ui.sort=d.teamOrder;
      } else if(d.register) ui.progress=d.register;
      else if(d.review) ui.review=d.review;
      else return false;
      updateOverview(current);
      if(ui.search&&$("#teamSearch")) teamSearch(ui.search);
      const list=$(".candidate-table,.candidate-cards");
      if(list&&d.scope!=="kind") list.scrollTop=previous;
      if(d.register) $("#ideaRegister").scrollIntoView({block:"start"});
      else if(d.review) $("#reviewLog").scrollIntoView({block:"start"});
      else if(mobile.matches&&d.scope==="candidate") $(".preview-card").scrollIntoView({block:"start"});
      else if(button&&d.scope) $(`[data-scope="${d.scope}"][data-mode="${CSS.escape(d.mode)}"]`)?.focus({preventScroll:true});
    }
    return true;
  }

  document.addEventListener("click",e=>{
    if(!active()) return;
    const d=e.target.closest("button")?.dataset;
    if(!d){
      const row=e.target.closest("[data-candidate-row]");
      if(row&&current) boardAction({scope:"candidate",mode:row.dataset.candidateRow});
      return;
    }
    if(d.edit) return edit(d.edit,"revise" in d);
    if(current&&boardAction(d,e.target.closest("button"))) return;
    if("reload" in d){ receipt=""; return show(true); }
    if(!("clear" in d||d.tab||d.widget)) return;
    if(d.tab) tabs[view]=d.tab;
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
    if(id==="workFund"){
      selectFund(value);
      return go("manage",byId(value)||fund);
    }
    if(id==="workStage") shared.stage=value;
    else if(id==="workVersion"){ shared.version=value; shared.experiment_id=""; }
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
    if(e.target.id==="teamSearch"&&current) return teamSearch(e.target.value);
    if(e.target.closest("#workFilters")) $("#workFilters .pending").textContent="조건 적용 전 · 이전 조회 결과";
  });
  document.addEventListener("submit",e=>{
    if(e.target.id==="lookupIdea"){
      e.preventDefault();
      selectIdea(e.target.elements.ident.value.trim());
    } else if(e.target.id==="workFilters"){
      e.preventDefault();
      const values=Object.fromEntries(new FormData(e.target));
      if("experiment_id" in values) shared.experiment_id=values.experiment_id.trim();
      filters[context().widget.id]=values;
    } else return;
    go(view);
  });
  return {active,show,open,tabKey,selectFund,hasFund,cancelView};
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
