const themeSeeds={semiconductor:["AVGO","NVDA","MRVL"],cyber:["PANW","NET","CSCO"]};
function atlasOriginLink(origin){
  if(!origin) return "";
  const ids=[origin.lineage_id,origin.cluster_id].filter(Boolean).join(" · ");
  return `<div class="atlas-origin">
    <span>${icon("atlas",17)}지형도 출처</span>
    <strong>${h(origin.title)}</strong>
    <span>${h(origin.as_of)} · ${h(ids)}</span>
    <button type="button" class="link" data-atlas-observation="${h(origin.snapshot_id)}"
      title="${h(origin.snapshot_id)}">지도에서 보기 ${icon("right",14)}</button></div>`;
}
// The target and working basket are independent. Only an explicit save writes an idea.
function createThemeDiscovery(request,saved,open,calculated){
  let draft,saving=false;
  // Each idea keeps its own unsaved basket in this document only.
  const drafts=new Map();
  const draftId=(id,source)=>source?.atlas?JSON.stringify(["atlas",source.atlas.snapshot_id]):id||source?.idea_id||"";
  const reset=()=>{drafts.delete("");draft=null;};
  const tickers=rows=>rows.map(r=>r.symbol);
  const split=s=>s.trim().toUpperCase().split(/[\s,;，]+/).filter(Boolean);
  const marketOf=seeds=>seeds.some(s=>s==="2330.TW"||s==="0981.HK")?"asia":
    seeds.length&&seeds.every(s=>/^\d{4}[A-Z0-9]\d$/.test(s))?"kr":"us";
  const fetchContext=(idea_id,version,seeds)=>request({op:"theme_context",idea_id,version,
    ...(seeds?.length?{seeds}:{})});
  function context(id,version,source){
    const working=drafts.get(draftId(id,source));
    // Preserve a manually switched market on Back. Saved baskets without
    // local edits use the server's original symbols for this exact version.
    const resume=working&&working.version===version&&working.ref===(id?"":source?.ref||"");
    const seeds=source?.inputs?split(source.inputs.seeds):
      resume&&working.calendarSeeds||(!id&&source?.stocks?tickers(source.stocks):undefined);
    return fetchContext(id,version,seeds);
  }
  const errorPct=n=>finite(n)?num(n*100,2)+"%":"—";
  const delta=(before,after)=>{
    if(!finite(before)||!finite(after)) return "—";
    const diff=(after-before)*100;
    return `<span class="${Math.abs(diff)<.005?"":diff<0?"te-less":"te-more"}">${Math.abs(diff)<.005?"0.00":signed(diff,2)}%p</span>`;
  };
  function mount(root,init,id,source){
    const prior=init.selected;
    const windows=[...data.themeWindows];
    if(data.themeLabels[prior?.window]&&!windows.includes(prior.window)){
      windows.push(prior.window);
      windows.sort((a,b)=>a-b);
    }
    const ref=id?"":source?.ref||"";
    const asset=id||source?.idea_id||"", version=String(prior?.version||"");
    const key=draftId(id,source);
    const draftKey=()=>JSON.stringify([key,version,ref,init.snapshot]);
    const origin=prior?.atlas_origin||source?.atlas;
    const members=new Map(source?.atlasMembers||prior?.atlas_members||[]);
    // Membership is known on the observation date only. Never carry ticker
    // matches over a listing change, another market or a different date.
    const sameDay=()=>origin&&state.date===origin.as_of&&init.market==="us";
    const inGroup=r=>sameDay()&&members.has(r.symbol);
    const displayName=r=>inGroup(r)&&/[가-힣]/.test(members.get(r.symbol))?members.get(r.symbol):r.name;
    const demo=source?.demo||Object.keys(init.demos).find(k=>init.demos[k].some(t=>t.idea_id===asset));
    const defaults=source?.stocks?.map(s=>s.symbol)||themeSeeds[demo]||[];
    const legacy=prior?.symbols||[];
    const initial=prior?.seeds.length?prior.seeds:defaults.length?defaults:
      legacy.length>=3&&legacy.length<=5?legacy:[];
    draft=drafts.get(key);
    const fresh=draft?.key!==draftKey();
    if(fresh) draft={key:draftKey(),id:asset,version,ref,pct:prior?.seed_pct??60,mode:prior?.weighting||"optimized",title:prior?.title||source?.title||"",purpose:prior?.investor_value||source?.draft?.investor_value||"",
      input:initial.join(", "),window:windows.includes(prior?.window)?prior.window:252,date:prior?.as_of||origin?.as_of||init.latest,
      symbols:legacy.length?legacy:initial,query:"",history:[],original:initial};
    drafts.set(key,draft);
    let edited=false;
    if(source?.inputs){
      const {seeds,extras,pct,mode}=source.inputs;
      delete source.inputs;
      const tickers=split(seeds),more=split(extras);
      draft.calendarSeeds=tickers;
      const original=draft.spec?.seeds||initial;
      const other=draft.symbols.filter(s=>!original.includes(s));
      const replaced=tickers.join()!==original.join();
      if(marketOf(original)!==marketOf(tickers)&&(draft.date<init.first||draft.date>init.latest)){
        draft.date=init.latest;
      }
      if(replaced||more.join()!==other.join()||pct!==draft.pct||mode!==draft.mode){
        draft.pct=pct;draft.mode=mode;
        draft.input=seeds;
        const retained=replaced?tickers:draft.symbols.filter(s=>tickers.includes(s));
        draft.symbols=[...retained,...more];
        draft.result=null;draft.spec=null;draft.history=[];
        draft.original=tickers;edited=true;
      }
    }
    const state=draft;
    const attached=()=>root.isConnected&&draft===state;
    const selectedTE=s=>state.mode==="optimized"?s.optimized_te:s.tracking_error;
    const demos=!asset&&!source?.demo&&!origin;
    root.innerHTML=`<section id="stockDiscovery" class="card stock-screen">
      <div class="board-head"><h2>대표 종목으로 바스켓 만들기</h2>
        <div class="seed-actions">${asset?`<small title="${h(asset)}">${prior?version+"차":"조사 후보"} · ${h(asset)}</small>`:""}
          <button type="button" class="link" data-reset-draft>새 테마</button></div></div>
      ${atlasOriginLink(origin)}
      <form id="seedForm" autocomplete="off">
        <label class="work-field"><span>테마명</span><input name="title" maxlength="160" placeholder="테마명 입력" value="${h(state.title)}"></label>
        <label class="work-field"><span>대표 종목 3~5개</span><input name="seeds" required maxlength="96" spellcheck="false" placeholder="AVGO, NVDA, MRVL" value="${h(state.input)}"></label>
        <label class="work-field"><span>관측 기간</span><select name="window">${windows.map(n=>`<option value="${n}" ${n===state.window?"selected":""}>${h(data.themeLabels[n])}</option>`).join("")}</select></label>
        <label class="work-field"><span data-date-label>기준일</span><input name="as_of" type="date" required value="${h(state.date)}"></label>
        <button type="submit" class="primary">${icon("search",16)}후보 찾기</button>
      </form>
      ${demos?`<div class="seed-examples"><span>예시</span>
        ${["semiconductor","cyber"].flatMap(k=>init.demos[k].map((t,i)=>
          `<button type="button" data-${k==="cyber"?"cyber":"design"}-example="${i}">${h(t.title)} <small>${h((t.seeds||themeSeeds[k]).join(" · "))}</small></button>`)).join("")}
        </div>`:""}
      <div class="seed-status" role="status"></div>
      <button type="button" class="link" data-reset-members hidden>대표 종목으로 다시 조회</button>
      <div class="stock-body" hidden>
        <div class="screen-list">
          <div class="board-head"><h3>편입 후보</h3>
            <form class="stock-query" autocomplete="off"><label class="work-field">
              <input type="search" name="query" aria-label="후보 종목 검색" placeholder="종목명 또는 티커" maxlength="96" value="${h(state.query)}"></label>
              <button class="outline" type="submit">검색</button></form></div>
          <div class="results"></div>
        </div>
        <form class="theme-draft" autocomplete="off">
          <div class="board-head"><h3>테마 바스켓</h3><button type="button" class="link" data-restore-seeds>대표 종목으로 복원</button></div>
          <div class="te-box" aria-live="polite"></div>
          <div class="chosen"></div>
          <details class="te-history"></details>
          <details><summary>투자 가설</summary><label class="work-field">
            <textarea aria-label="투자 가설" name="purpose" maxlength="2048" placeholder="선택 입력">${h(state.purpose)}</textarea></label></details>
          <button type="submit" class="primary">${version?"새 버전 저장":"바스켓 저장"} 후 전략 연구 ${icon("right",14)}</button>
          <small class="save-status" role="status"></small>
        </form>
      </div></section>`;
    const seed=$("#seedForm",root),fields=seed.elements,form=$(".theme-draft",root),query=$(".stock-query",root);
    const status=$(".seed-status",root),body=$(".stock-body",root),results=$(".results",root);
    const message=$(".save-status",root);
    const spec=()=>({snapshot:init.snapshot,as_of:state.date,window:state.window,seeds:split(state.input)});
    const changed=()=>JSON.stringify(spec())!==JSON.stringify(state.spec);
    function calendar(){
      const market=marketOf(split(state.input)),known=market===(init.market||"us");
      // A date valid on the new exchange must not be blocked by the old one.
      fields.as_of.min=source?.atlas?.as_of||(known?init.first:"");
      fields.as_of.max=known?init.latest:"";
      $("[data-date-label]",root).textContent={us:"미국 기준일",kr:"국내 기준일",asia:"공통 기준일"}[market];
    }
    calendar();
    let busy=false;
    function lock(value){
      busy=value;
      for(const el of root.querySelectorAll("input,select,textarea,button")) el.disabled=value||el.hasAttribute("data-limit");
      const valid=state.result&&!changed();
      body.hidden=!valid;
      form.querySelector("[type=submit]").disabled=value||!valid||!state.symbols.length||saving;
      body.setAttribute("aria-busy",String(value));
    }
    function chosen(s){
      const size=s.members.length,err=selectedTE(s),last=state.history.at(-1);
      const held=new Set(state.symbols),seeds=new Set(tickers(s.seeds));
      const opt=state.mode==="optimized";
      const actual=opt?s.effective_pct:size?100*s.members.filter(r=>seeds.has(r.symbol)).length/size:null;
      $(".te-box",root).innerHTML=`<div class="quota-text">
        <label for="seedShare">대표 <b>${s.seed_pct}%</b></label><span>추가 <b>${100-s.seed_pct}%</b></span></div>
        <input id="seedShare" type="range" min="0" max="100" step="1" value="${s.seed_pct}" aria-label="최적화 대표 종목 비중">
        <div class="te-choices" role="group" aria-label="저장할 비중 방식">
          <button type="button" data-weight="optimized" aria-pressed="${opt}">추적오차 최적화<b>${errorPct(s.optimized_te)}</b></button>
          <button type="button" data-weight="equal" aria-pressed="${!opt}">전체 동일비중<b>${errorPct(s.tracking_error)}</b></button>
        </div>
        <small>연환산 추적오차 · 그룹 내 동일비중 ${errorPct(s.group_equal_te)}</small>
        ${last?`<div class="te-change">${h(last.label)} · ${errorPct(last.before)} → <strong>${errorPct(err)}</strong> ${delta(last.before,err)}</div>`:""}`;
      const restored=s.seeds.filter(r=>!held.has(r.symbol));
      $(".chosen",root).innerHTML=`<div class="basket-count">${size}종목${size?` · 대표 ${num(actual,1)}% · 추가 ${num(100-actual,1)}%`:""}</div>`+
        [...s.members,...restored].map((r,i)=>{
          const remove=held.has(r.symbol);
          const action=remove?"제외":"복원";
          return `<div class="chosen-row ${remove?"":"held-out"}">
            <span>${h(displayName(r))} (${h(r.symbol)})${seeds.has(r.symbol)?'<em>대표</em>':""}</span>
            <b>${remove?errorPct(opt?s.weights[i]:1/size):"—"}</b>
            <button type="button" ${remove?"data-remove-stock":"data-choose-stock"}="${h(r.symbol)}"
              ${!remove&&size>=30?"data-limit":""} aria-label="${h(r.symbol)} ${action}">${remove?"×":"＋"}</button></div>`;
        }).join("");
      const history=$(".te-history",root);
      history.hidden=!state.history.length;
      history.innerHTML=`<summary>변경 내역 · ${state.history.length}회</summary>`+
        [...state.history].reverse().map(e=>`<div><span>${h(e.label)}</span><span>${errorPct(e.after)}　${delta(e.before,e.after)}</span></div>`).join("");
    }
    function render(s){
      const held=new Set(state.symbols);
      const matched=s.rows.filter(inGroup);
      if(state.query||!matched.length) state.groupOnly=false;
      const list=state.query?s.matches:state.groupOnly?matched:s.rows;
      const groupFilter=matched.length&&!state.query?`<button type="button" class="link" data-group-only
        aria-pressed="${!!state.groupOnly}">${state.groupOnly?"전체 후보 보기":"같은 군집 "+matched.length+"개만 보기"}</button>`:"";
      const periods=[21];
      if(state.window>21) periods.push(Math.min(state.window,63));
      const change=(label,n,vol)=>`<td data-period="${label}">${finite(n)?signed(n*100,2)+"%":"—"} <small>(${errorPct(vol)})</small></td>`;
      const row=r=>{
        const active=held.has(r.symbol);
        return `<tr><td><button type="button" data-choose-stock="${h(r.symbol)}" aria-pressed="${active}"
          aria-label="${h(displayName(r)+" "+r.symbol)} ${active?"제외":"추가"}" ${!active&&held.size>=30?"data-limit":""}>${active?"✓":"＋"}</button></td>
          <td class="stock-name"><details data-business="${h(r.symbol)}"><summary><strong>${h(displayName(r))}</strong> (${h(r.symbol)})${inGroup(r)?'<em>같은 군집</em>':""}</summary>
            <div>${h(r.industry||"산업 분류 미확인")}</div></details></td>
          <td class="correlation"><b>${finite(r.corr)?num(r.corr,3):"—"}</b></td>
          ${periods.map(n=>n===state.window?change(data.themeLabels[n],r.change,r.volatility):
            change(data.themeLabels[n],r["change_"+n/21+"m"],r["vol_"+n/21+"m"])).join("")}</tr>`;
      };
      const scroll=$(".stock-rows",root);
      const position=scroll?[scroll.scrollLeft,scroll.scrollTop]:[0,0];
      const expanded=new Set([...results.querySelectorAll("[data-business][open]")].map(el=>el.dataset.business));
      const universe=h(s.universe_label||"미국 주식"),currency=h(s.currency||"USD");
      const sessions=s.market==="asia"?"공통 거래일":"거래일";
      results.innerHTML=`<div class="screen-stats"><span>${universe} ${num(s.eligible,0)}개 · ${currency} · 1요인과 ${h(s.benchmark||"SPY")} 상관 ${num(s.market_corr,3)}</span>
        ${state.query?'<button class="link" type="button" data-clear-query>전체 후보</button>':groupFilter}</div>
        ${list.length?table(["","종목","잔차 상관",...periods.map(n=>data.themeLabels[n]+" 수익률 (변동성)")],list.map(row).join(""),"stock-rows"):boardEmpty("조건에 맞는 후보 없음")}
        <details class="screen-basis"><summary>산출 기준 · ${h(s.start)} ~ ${h(state.date)}</summary>
        <p>${h(s.basis||"미국 주식·ETF 수정종가")} · ${sessions} 수익률 ${state.window}개</p>
        <p>${universe} ${num(s.universe,0)}개 중 전체 구간을 확인한 ${num(s.eligible,0)}개로 SVD 계산. 개별 종목과 대표 종목 동일비중 수익률에서 1요인 제거 후 잔차 상관이 양수인 상위 100개 표시.</p>
        <p>${sessions} 기준 최근 ${periods.map(n=>n+"일").join("·")} 누적 수익률. 괄호는 일수익률의 연환산 변동성.</p>
        <p>추적오차는 대표 종목 동일비중 대비 ${currency} 일수익률 차이의 표본 표준편차 × √252. 비용 차감 전 모의값으로 분기 첫 ${sessions} 종가에 비중 조정.</p>
        <p>최적화는 그룹별 합계 고정, 개별 종목은 0% 이상. 한 그룹만 남으면 해당 그룹에 100% 배분. 전체 동일비중은 그룹 제한 없이 종목마다 같은 비중 적용.</p></details>`;
      results.querySelectorAll("[data-business]").forEach(el=>el.open=expanded.has(el.dataset.business));
      $(".stock-rows",root)?.scrollTo(...position);
      chosen(s);
    }
    async function run(symbols,label="",term=state.query,pct=state.pct,mode=state.mode){
      if(busy||saving) return;
      let p=spec();
      if(p.seeds.length<3||p.seeds.length>5){status.textContent="대표 종목을 3~5개 입력하세요.";return;}
      if(new Set(p.seeds).size!==p.seeds.length){status.textContent="중복 티커를 확인하세요.";return;}
      if(source?.atlas&&(marketOf(p.seeds)!=="us"||p.as_of<origin.as_of)){
        status.textContent="지형도의 관측일부터 미국 종목을 검토할 수 있습니다. 다른 시장은 새 테마에서 시작하세요.";return;
      }
      lock(true);
      const restart=changed();
      status.textContent=restart?"주식 분석 중":"";
      message.textContent="";
      try{
        if(marketOf(p.seeds)!==(init.market||"us")){
          const next=await fetchContext(id,version,p.seeds);
          if(!attached()) return;
          if(state.date===init.latest) fields.as_of.value=state.date=next.latest;
          init=next;
          state.key=draftKey();
          state.calendarSeeds=p.seeds;
          calendar();
          p=spec();
        }
        const result=await request({op:"neighbors",...p,symbols,query:term,seed_pct:pct});
        if(!attached()) return;
        const before=state.result?selectedTE(state.result):null;
        state.mode=mode;
        $("[data-reset-members]",root).hidden=true;
        if(restart) state.history=[];
        else if(label) state.history.push({label,before,after:selectedTE(result)});
        Object.assign(state,{spec:p,pct,result,query:term,symbols:tickers(result.members)});
        if(!source?.atlas) calculated(asset,version);
        status.textContent="";
        body.hidden=false;
        render(result);
        if(!label) $(".stock-rows",root)?.scrollTo(0,0);
      }catch(e){ if(attached()){status.textContent=e.message;if(state.result&&!changed()) chosen(state.result);else $("[data-reset-members]",root).hidden=false;} }
      finally{ if(attached()) lock(false); }
    }
    function sync(){
      state.title=fields.title.value;state.input=fields.seeds.value;
      state.window=Number(fields.window.value);state.date=fields.as_of.value;
      calendar();
      status.textContent="";
      if(!busy) lock(false);
    }
    seed.oninput=seed.onchange=sync;
    seed.onsubmit=e=>{
      e.preventDefault();sync();
      const p=spec();
      const previous=state.spec?.seeds||state.original;
      const extras=state.symbols.filter(k=>!previous.includes(k)&&!p.seeds.includes(k));
      const sameSeeds=p.seeds.join()===previous.join();
      query.elements.query.value="";
      run(sameSeeds?state.symbols:[...p.seeds,...extras],"","");
    };
    form.oninput=e=>{
      if(e.target.id==="seedShare"){
        const [a,b]=root.querySelectorAll(".quota-text b");
        a.textContent=e.target.value+"%";b.textContent=(100-e.target.value)+"%";
      }else state.purpose=form.elements.purpose.value;
    };
    form.onchange=e=>{
      if(e.target.id==="seedShare"){
        const pct=Number(e.target.value);
        run(state.symbols,"대표 "+pct+"%",state.query,pct,"optimized");
      }
    };
    query.onsubmit=e=>{e.preventDefault();run(state.symbols,"",query.elements.query.value.trim());};
    root.onclick=e=>{
      const btn=e.target.closest("button");
      if(!btn||busy||saving) return;
      const a=btn.dataset;
      if("resetDraft" in a) return open();
      if("resetMembers" in a) return run(spec().seeds,"","");
      if("designExample" in a) return open({...init.demos.semiconductor[Number(a.designExample)],demo:"semiconductor"});
      if("cyberExample" in a) return open({...init.demos.cyber[Number(a.cyberExample)],demo:"cyber"});
      if(!state.result||changed()) return;
      if("groupOnly" in a){
        state.groupOnly=!state.groupOnly;
        render(state.result);
        $(".stock-rows",root)?.scrollTo(0,0);
        $("[data-group-only]",root)?.focus({preventScroll:true});
        return;
      }
      if(a.weight&&a.weight!==state.mode){
        const before=selectedTE(state.result);
        state.mode=a.weight;
        state.history.push({label:state.mode==="equal"?"전체 동일비중":"추적오차 최적화",before,after:selectedTE(state.result)});
        chosen(state.result);lock(false);return;
      }
      if("clearQuery" in a){query.elements.query.value="";return run(state.symbols,"","");}
      if("restoreSeeds" in a) return run(state.spec.seeds,"대표 종목 복원");
      const symbol=a.chooseStock||a.removeStock;
      if(!symbol) return;
      const remove=state.symbols.includes(symbol);
      const symbols=remove?state.symbols.filter(k=>k!==symbol):[...state.symbols,symbol];
      run(symbols,symbol+(remove?" 제외":" 추가"));
    };
    form.onsubmit=async e=>{
      e.preventDefault();
      if(busy||saving||!attached()||changed()||!state.symbols.length) return;
      if(!state.title.trim()){message.textContent="테마명을 입력하세요.";fields.title.focus();return;}
      saving=true;lock(true);message.textContent="저장 중";
      try{
        const result=await request({op:"save_basket",confirm:true,values:{...state.spec,
          title:state.title.trim(),investor_value:state.purpose.trim(),idea_id:asset,version,
          ...(source?.atlas?{atlas_snapshot_id:origin.snapshot_id}:{}),
          source_ref:ref,symbols:state.symbols,seed_pct:state.pct,weighting:state.mode}});
        const navigate=attached();
        if(drafts.get(key)===state) drafts.delete(key);
        if(state===draft) draft=null;
        saved(result,state.date,navigate);
      }catch(e){message.textContent=e.message;}
      finally{saving=false;if(attached()) lock(false);}
    };
    if(state.result){render(state.result);lock(false);}
    else if(edited||initial.length&&state.input===initial.join(", ")) run(state.symbols);
  }
  function preview(id){
    const draft=drafts.get(id);
    if(!draft?.id||!draft.result) return null;
    const s=draft.result;
    return {as_of:draft.spec.as_of,id:draft.id,version:draft.version,title:draft.title,seeds:tickers(s.seeds),market:s.market,
      members:s.members,weights:draft.mode==="optimized"?s.weights:s.members.map(()=>1/s.members.length),
      seed_pct:draft.pct,weighting:draft.mode,equal_te:s.tracking_error,optimized_te:s.optimized_te};
  }
  return {context,mount,reset,preview};
}
