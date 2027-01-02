function exampleDraft(product){
  const draft=proposalCopy(product.proposal);
  const prefix=product.name+" · ";
  if(draft.reference?.startsWith(prefix)){
    draft.reference=draft.reference.slice(prefix.length);
    draft.brand=product.name;
  }
  return draft;
}
const seedCompanies={AVGO:"브로드컴",NVDA:"엔비디아",MRVL:"마벨 테크놀로지",PANW:"팔로알토 네트웍스",NET:"클라우드플레어",CSCO:"시스코 시스템즈"};
function ideaLibrary(ctx){
  const {themes,sources,demos={},ideas}=ctx.overview;
  const latest=new Map(ideas.map(r=>[r.id,r]));
  const byRef=new Map(sources.filter(r=>r.ref).map(r=>[r.ref,r]));
  const compact=s=>s.toLowerCase().replace(/[\s·-]/g,"");
  const q=compact(ctx.params.query||"");
  const examples=ctx.params.idea_id?[]:["semiconductor","cyber"].flatMap(demo=>(demos[demo]||[])
    .filter(t=>!q||byRef.has(t.ref)||compact(t.title).includes(q))
    .map(t=>({...byRef.get(t.ref),...t,demo})));
  const seen=new Set(examples.map(t=>t.idea_id));
  // A case code is assigned only to a matching source version. Keep older
  // investigations separate, and keep the source ref for stock discovery.
  const linked=new Set();
  const intake=[...examples,...sources.filter(t=>!seen.has(t.idea_id))].map(t=>{
    if(!t.code||!t.idea_id||t.kind==="sample") return t;
    const matches=themes.filter(v=>v.idea_id===t.idea_id&&v.code===t.code);
    if(matches.length!==1) return t;
    const analysis=matches[0];
    linked.add(analysis);
    return {...t,analysis,summary:t.summary||analysis.summary,next_check:t.next_check||analysis.next_check};
  });
  const rows=[...intake,...themes.filter(t=>!linked.has(t)).map(t=>({...t,kind:"batch",date:t.as_of}))].map(t=>{
    const saved=latest.get(t.idea_id);
    const edit=ctx.ui.preview(t.idea_id);
    const draft=t.idea_id&&edit?.id===t.idea_id&&edit.version===String(saved?.version||"")?edit:null;
    const basket=draft||saved?.basket;
    return {...t,title:t.stocks?t.title:draft?.title||saved?.title||t.title,category:"아이디어 후보",
      date:basket?.as_of||t.date||t.edited_at||(t.kind==="sample"&&byId(t.code)?.date)||t.checked,version:saved?.version||t.version,basket,
      status:draft?"편집 중":t.saved?"저장":t.status||"검토 전",
      seeds:basket?.seeds||t.stocks?.map(s=>s.symbol)||themeSeeds[t.demo]||[]};
  });
  // Keep prompts from ETF research separate from analyst records.
  if(!ctx.overview.curated&&!ctx.params.idea_id&&!ctx.params.query&&(!ctx.params.kind||ctx.params.kind==="all")){
    for(const f of data.funds){
      if(!f.proposal) continue;
      const draft=exampleDraft(f);
      rows.push({category:"예시 가설",kind:"sample",title:draft.title,code:f.id,date:f.date,status:"검증 전",
        summary:draft.investor_value,next_check:draft.next_check,observation:draft.counterargument,draft});
    }
  }
  return rows;
}

function stockLabel(s){
  return s.name+" ("+s.symbol+")";
}

function candidateStocks(row){
  return `<section class="stock-references"><h3>대표 종목${row.checked?`<small>자료 확인 · ${boardDate(row.checked)}</small>`:""}</h3>
    ${row.stocks.map(s=>`<div><strong>${h(s.name)} <b>(${h(s.symbol)})</b></strong>
      <span>${h(s.role)}</span><a href="${h(s.url)}" target="_blank" rel="noopener noreferrer"
        aria-label="${h(s.name)} 선정 근거 열기">출처 ↗</a></div>`).join("")}
    ${row.note?`<p>${h(row.note)}</p>`:""}</section>`;
}

function allocationEditor(basket,seeds=[]){
  const equal=basket&&basket.weighting!=="optimized";
  return `<div class="idea-allocation">
    <label class="work-field"><span>대표 종목</span><input name="idea_seeds" maxlength="96" value="${h(seeds.join(", "))}" placeholder="티커 3~5개" spellcheck="false"></label>
    <label class="work-field"><span>추가 종목</span><input name="idea_extras" maxlength="320" value="${h((basket?.members||[]).filter(r=>!seeds.includes(r.symbol)).map(r=>r.symbol).join(", "))}" placeholder="선택 입력" spellcheck="false"></label>
    <label class="work-field"><span>비중 방식</span><select name="idea_mode"><option value="optimized">추적오차 최적화</option>
      <option value="equal" ${equal?"selected":""}>전체 동일비중</option></select></label>
    <label class="work-field"><span>최적화 대표 비중 (%)</span><input name="idea_pct" type="number" required min="0" max="100" step="1" value="${basket?.seed_pct??60}"></label>
    ${basket?basketSummary(basket):""}
  </div>`;
}

function ideaKey(r){
  return JSON.stringify([r.kind,r.idea_id||r.code||r.ref,r.ref||r.code||r.title]);
}

function candidatePreview(row,index,ctx){
  const sample=row.kind==="sample",basket=row.basket,seeds=row.seeds||[];
  const canWrite=row.kind!=="demo"&&!row.saved&&!row.choices&&(sample||row.ref);
  const edit=row.idea_id&&(row.saved||row.ref&&["theme","task","demo","local","sample"].includes(row.kind));
  const linked=row.saved?`<button class="primary" data-strategy-id="${h(row.idea_id)}" data-version-id="${h(row.version)}">전략 연구 ${icon("right",15)}</button>
    ${basket?timingIdeaLink({...row,id:row.idea_id}):""}`:
    (row.choices||[]).map(id=>`<button class="outline" data-pick-idea="${h(id)}">${h(ctx.overview.ideas.find(v=>v.id===id)?.title||id)}</button>`).join("");
  const selected=ctx.params.idea_id===row.code;
  const names=seeds.map(s=>{const name=basket?.members?.find(m=>m.symbol===s)?.name||seedCompanies[s];
    return `<span>${name?h(name)+" ":""}<b>${name?"("+h(s)+")":h(s)}</b></span>`;}).join("");
  const example=row.kind==="demo"&&{
    semiconductor:"반도체 설계 기업의 주가가 미국 주식시장 전체의 움직임을 제외한 뒤에도 함께 움직이는지 검토",
    cyber:"양자내성암호 전환과 관련된 보안 기업 사이에 공통된 주가 흐름이 있는지 검토"
  }[row.demo];
  const info=selected&&row.analysis||row;
  const evidence=sample
    ? (byId(row.code)?.proposal?`<button class="outline" data-example="${h(row.code)}">가설 원문</button>`:"")
    : row.kind==="demo"||row.kind==="local"?""
    : row.code&&!selected?`<button class="outline" data-case="${h(row.code)}">분석 근거 ${icon("right",14)}</button>`:proofLink("원자료");
  const detail=`${info.summary?boardText("투자 가설",info.summary):example?boardText("검토 가설",example):""}
    ${info.observation?boardText(sample?"반론":"관측 근거",info.observation):""}
    ${info.next_check?boardText("다음 확인",info.next_check):""}
    ${info.gate?`<div class="desk-gate">${h(info.gate)}</div>`:""}`;
  return `<div class="idea-detail ${edit?"can-build":""}">
    <section class="card preview-card">
      <div class="idea-meta">${pill(row.saved?"저장 · "+row.version+"차":row.status||"검토 전",row.saved?"violet":"aqua")}
        ${row.date?`<small>${boardDate(row.date)}</small>`:""}</div>
      <h2>${h(row.title)}</h2>
      ${row.stocks?candidateStocks(row):names?`<div class="idea-seeds">${names}</div>`:""}
      ${detail}
      ${!row.ref&&!sample&&!row.saved?note("원본 확인 필요"):""}
      <div class="preview-actions">${linked}
      ${canWrite?`<button class="${edit&&seeds.length?"outline":"primary"}" data-draft="${index}">제안 작성</button>`:""}
      ${evidence}</div>
    </section>
    ${edit?`<section class="card idea-design">${boardHead(basket?"바스켓 수정":"바스켓 설계")}
      ${allocationEditor(basket,seeds)}
      <button class="primary" data-build-source="${index}">SVD 종목 발굴 ${icon("right",15)}</button>
    </section>`:""}
  </div>`;
}

function ideaCatalog(ctx){
  const {library,ui,overview}=ctx;
  const saved=[...overview.ideas].sort((a,b)=>b.recorded_at.localeCompare(a.recorded_at));
  const recent=overview.curated?null:saved[0],mode=ui.progress||"candidates",cards=ui.layout==="cards";
  const resume=recent&&mode==="candidates"?`<section class="idea-resume" aria-label="최근 제안" ${ui.search?"hidden":""}>
    <div class="resume-mark">${icon("flask",21)}</div>
    <button class="resume-title" data-pick-idea="${h(recent.id)}"><small>최근 제안 · ${recent.version}차</small><strong>${h(recent.title)}</strong></button>
    <div class="resume-seeds">${h(recent.basket?.seeds?.join(" · ")||"")}</div>
    <div class="resume-actions">${recent.basket?`<button class="outline" data-strategy-id="${h(recent.id)}" data-version-id="${h(recent.version)}">전략 연구</button>${timingIdeaLink(recent)}`:
      `<button class="outline" data-pick-idea="${h(recent.id)}">이어서 작업 ${icon("right",14)}</button>`}</div>
    </section>`:"";
  const filters=[["candidates","아이디어 후보",library.length],["all","저장한 제안",saved.length],["missing","작성 중",saved.filter(r=>r.missing.length).length]];
  return `<div class="idea-hub">${resume}
    <div class="card idea-board">
      <div class="idea-tools">
        <div class="idea-counts" role="group" aria-label="아이디어 구분">${filters.map(([key,label,n])=>
          `<button class="board-metric" data-register="${key}" aria-pressed="${mode===key}">${label} <b>${num(n,0)}</b></button>`).join("")}</div>
        <label class="idea-search">${icon("search",16)}<input id="ideaSearch" type="search" maxlength="256" autocomplete="off"
          value="${h(ui.search||"")}" placeholder="아이디어, 종목 검색" aria-label="아이디어, 종목 검색"></label>
        <div class="group switches">${[["list","표","table"],["cards","카드","grid"]].map(([k,t,g])=>
          `<button data-scope="layout" data-mode="${k}" aria-pressed="${cards===(k==="cards")}" aria-label="후보 ${t}" title="후보 ${t}">${icon(g,16)}</button>`).join("")}</div>
      </div>
      <div id="ideaResults">${ideaResults(ctx)}</div>
    </div></div>`;
}

function ideaResults(ctx){
  const {ui,overview,library}=ctx,mode=ui.progress||"candidates",cards=ui.layout==="cards";
  const proposals=mode!=="candidates";
  if(!proposals&&overview.candidate_error) return boardEmpty(overview.candidate_error);
  const norm=v=>String(v||"").toLowerCase().replace(/[\s·-]/g,"");
  const q=norm(ui.search);
  const values=proposals?[...overview.ideas].sort((a,b)=>b.recorded_at.localeCompare(a.recorded_at)):library;
  const entries=values.map((row,i)=>({row,i})).filter(({row:r})=>
    (mode!=="missing"||r.missing.length)&&(!q||[r.title,r.id,r.idea_id,r.code,r.summary,r.investor_value,r.next_check,r.observation,
      r.analysis?.summary,r.analysis?.observation,...(r.seeds||r.basket?.seeds||[]).flatMap(s=>[s,seedCompanies[s]]),
      ...(r.stocks||[]).flatMap(s=>[s.name,s.symbol]),...(r.basket?.members||[]).flatMap(m=>[m.name,m.symbol])].some(t=>norm(t).includes(q))));
  if(!entries.length) return boardEmpty(q?"검색 결과 없음":proposals?"해당 제안 없음":"아이디어 후보 없음",
    q?'<button class="link" data-clear-search>검색 초기화</button>':'<button class="link" data-edit="idea_form">새 아이디어</button>');
  const list=entries.map(({row:r,i})=>{
    const status=proposals?(r.basket?"바스켓 저장":r.missing.length?"작성 중":"작성 완료"):r.status||r.category;
    const date=r.recorded_at||r.date;
    const seeds=r.seeds||r.basket?.seeds||[];
    const line=seeds.length?seeds.join("  ·  "):r.summary||r.investor_value||r.next_check||"";
    const attrs=proposals?`data-pick-idea="${h(r.id)}"`:`data-scope="candidate" data-mode="${i}"`;
    const meta=pill(status,r.saved||r.basket?"aqua":r.kind==="sample"?"violet":"");
    const text=`<strong>${h(r.title)}${proposals?` <small>${r.version}차</small>`:""}</strong>
      ${r.stocks?`<small class="stock-line">${r.stocks.map(s=>`<span>${h(stockLabel(s))}</span>`).join("")}</small>`:
        line?`<small class="${seeds.length?"seedline":""}">${boardShort(line,118)}</small>`:""}`;
    if(cards) return `<button ${attrs}><span>${meta}<small>${date?boardDate(date):""}</small></span>${text}</button>`;
    return `<div class="idea-line" ${!proposals?`data-candidate-row="${i}"`:""}>
      <button class="candidate-name" ${attrs}>${text}</button>${meta}<small>${date?boardDate(date):"—"}</small>${icon("right",17)}</div>`;
  }).join("");
  return `<div ${proposals?'id="ideaRegister"':""} class="${cards?"candidate-cards":"idea-list"}">${cards?"":`<div class="idea-line idea-list-head"><span>${proposals?"제안":"아이디어"}</span><span>상태</span><span>${proposals?"저장일":"기준일"}</span></div>`}${list}</div>`;
}

function ideaCandidates(ctx){
  const index=ctx.library.findIndex(r=>ideaKey(r)===ctx.ui.detail);
  if(index>=0) return candidatePreview(ctx.library[index],index,ctx);
  if(ctx.params.idea_id&&ctx.library.length) return candidatePreview(ctx.library[0],0,ctx);
  return ideaCatalog(ctx);
}
function basketSummary(b){
  const labels=b.members.map((m,i)=>m.symbol+" "+timingPct(b.weights?.[i]??1/b.members.length,2));
  return `<div class="basket-recap">${h(b.weighting==="optimized"?"추적오차 최적화":"동일비중")} · ${h(labels.join(" / "))}
    ${finite(b.optimized_te)?`<br>추적오차　최소화 ${timingPct(b.optimized_te,2)} · 전체 동일비중 ${timingPct(b.equal_te,2)}`:""}</div>`;
}
function timingIdeaLink(row){
  if(row.basket?.market&&row.basket.market!=="us") return '<small>출시 타이밍은 미국 주식만 지원합니다.</small>';
  return `<button class="desk-jump" data-timing-idea="${h(row.id)}" data-timing-version="${row.version}">출시 타이밍 ${icon("right",14)}</button>`;
}

function ideaRegister(ctx){
  const {ideas}=ctx.overview;
  const title=ctx.params.query?"검색된 제안":"저장한 제안";
  if(!ideas.length) return `<section class="card" id="ideaRegister">${boardHead(title,"0건")}
    ${boardEmpty(ctx.params.query?"일치하는 제안 없음":"저장한 제안 없음")}</section>`;
  const mode=ctx.ui.progress||"all";
  const rows=ideas.filter(r=>mode==="all"||(mode==="missing")===(r.missing.length>0));
  const action=boardGroup("progress",[["all","전체"],["missing","작성 중"],["ready","작성 완료"]],mode);
  const entries=rows.map(r=>{
    const ready=4-r.missing.length;
    return `<tr><td><button class="candidate-name" data-pick-idea="${h(r.id)}" title="${h(r.id)}"><b>${h(r.title)}</b></button></td>
      <td>${r.version}차</td><td><span class="check-segments" title="${h(r.missing.join(" · ")||"필수 항목 작성")}">${[1,2,3,4].map(i=>`<i class="${i<=ready?"filled":""}"></i>`).join("")}</span>${ready}/4</td>
      <td>${h(r.owner)}</td><td>${boardDate(r.recorded_at)}</td><td>${timingIdeaLink(r)}</td></tr>`;
  }).join("");
  return `<section class="card" id="ideaRegister">${boardHead(title,`${ideas.length}건`,action)}
    ${rows.length?table(["제안명","버전","작성률","작성자","기록일",""],entries,"board-scroll"):boardEmpty("해당 상태의 제안 없음")}</section>`;
}

function ideaRecord(ctx){
  const r=ctx.overview.selected;
  if(ctx.widget.id==="strategy"&&r.basket?.seeds) return strategyPage(ctx,r);
  const draft=ctx.ui.preview(r.id);
  const editing=ctx.widget.id==="inbox"&&draft?.id===r.id&&draft.version===String(r.version);
  const working=editing?draft:r.basket;
  const members=r.basket?.members.map(m=>m.name+" ("+m.symbol+")").join(", ");
  const inbox=ctx.widget.id==="inbox";
  const allocation=inbox&&(!working||working.seeds);
  const thesis=`
    ${boardHead(r.title,r.version+"차")}
    ${atlasOriginLink(r.basket?.atlas_origin)}
    <div class="desk-lead">${h(r.investor_value)}</div>
    ${members?boardText(`저장한 바스켓 · ${r.basket.as_of} · SVD ${r.basket.period}`,members):""}
    ${members&&(!allocation||editing)?basketSummary(r.basket):""}
    <div class="idea-fields">${[["시장과 시점",r.market],["기업·기초자산",r.assets===members?"":r.assets],["경쟁 상품 대비 개선점",r.reference],
      ["편입·비중 규칙",r.rule],["반론과 기각 조건",r.counterargument],["다음 검증",r.next_check],["예상 수요와 근거",r.demand],["자사 상품과의 중복",r.brand]].filter(([,value])=>value).map(([label,value])=>boardText(label,value)).join("")}</div>
    ${r.missing.length?boardText("보완할 항목",r.missing.join(", ")):""}`;
  const build=`<button class="primary" data-build-idea="${h(r.id)}" data-build-version="${r.version}">SVD 종목 발굴 ${icon("right",15)}</button>`;
  const study=inbox&&r.basket?.seeds?`<button class="outline" data-strategy-id="${h(r.id)}" data-version-id="${h(r.version)}">전략 연구 ${icon("right",14)}</button>`:"";
  const timing=r.basket||r.experiments?.length?timingIdeaLink(r):"";
  if(!allocation) return `<section class="card">${thesis}<div class="preview-actions">${build}${timing}</div></section>`;
  return `<div class="idea-detail can-build"><section class="card preview-card">${thesis}
    ${study||timing?`<div class="preview-actions">${study}${timing}</div>`:""}</section>
    <aside class="card idea-design">${boardHead(editing?"편집 중인 바스켓":working?"바스켓 수정":"바스켓 설계")}
      ${allocationEditor(working,working?.seeds)}${build}</aside></div>`;
}

function ideaCards(ctx){
  const {overview:r,params,widget}=ctx;
  if(r.selected) return ideaRecord(ctx);
  if(params.idea_id&&!ctx.library.length) return "";
  if(params.idea_id) return ideaCandidates(ctx);
  if(widget.id!=="inbox") return ideaRegister(ctx);
  return ideaCandidates(ctx);
}
