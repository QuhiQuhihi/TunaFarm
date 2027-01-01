const filterHints={
  audit_id:"미입력 시 ACE 연구에 사용한 검증 결과",
  date:"현지 거래일 YYYY-MM-DD · 미입력 시 마지막 거래일",
  filing_minimum:"환산 전 원화 또는 달러 금액",
  filing_mode:"사후 조회는 기준일 제출분까지 포함. 연구용 조회는 기준일 0시(KST) 전에 로컬 저장을 확인한 공시로 한정. 당일 제출분·사후 해설·이전 공시 비교 제외. 최초 공개 시각은 별도 확인 필요",
  filing_scope:"감사인 의견·재무제표 주석·반복 법정 문구는 본문과 구분해 검색",
  filing_symbol:"국내 종목 코드 또는 미국 티커",
  filing_text:"공시 문구 또는 종목 코드",
  filing_through:"YYYY-MM-DD · 사후 조회는 당일 포함, 연구용 조회는 당일 0시(KST) 전까지",
  filter:"기준일을 포함한 20거래일 중 거래량이 0인 날 조회",
  listing:"005930.XKRX 형식 · 미입력 시 선택한 ETF 조회",
  recorded_before:"시간대 포함 · 예시 2026-12-26T09:00:00+09:00"
};

function fieldControl(field,value,editing=false){
  const {paramName:key,label,options,description}=field;
  const hint=description&&description!==label?(!editing&&filterHints[key])||deskCopy(description):"";
  const help=editing?`aria-describedby="hint-${h(key)}"`:`title="${h(hint)}"`;
  const name=`name="${h(key)}" ${hint?help:""}`;
  const short=["source_ref","title","source","experiment_id","method_id","cites","source_refs","resource_ids","target_id","handoff_owner","effort"];
  let input;
  if(options){
    input=`<select ${name} ${editing?"required":""}>
      ${field.value==null?'<option value="">항목 선택</option>':""}
      ${options.map(o=>`<option value="${h(o.value)}" ${String(o.value)===String(value)?"selected":""}>${h(o.label)}</option>`).join("")}</select>`;
  } else if(!editing||short.includes(key)){
    input=`<input ${name} value="${h(value)}" placeholder="${h(editing?"":hint)}">`;
  } else {
    input=`<textarea ${name} rows="3">${h(value)}</textarea>`;
  }
  return `<label class="work-field"><span>${h(editing?label:deskCopy(label))}</span>${input}${editing&&hint?`<small id="hint-${h(key)}">${h(hint)}</small>`:""}</label>`;
}

function editorError(message){
  // Match the field validators only. Never rewrite the record or an unknown server response.
  return deskCopy(message)
    .replace(/^(.+) 항목을 입력하세요\.$/,"$1 입력 필요")
    .replace(/^(.+) 항목을 확인하세요\. 최대 ([0-9,]+)자까지 입력할 수 있습니다\.$/,"$1 입력값 확인 필요 · 최대 $2자")
    .replace(/^‘(.+)’ 항목에 1~4,096자로 입력하세요\.$/,"$1 입력 필요 · 1~4,096자");
}

// Group the existing fields without removing unrecognised additions to a form.
const editorGroups={
  idea_form:[
    ["제안 개요","title source_ref investor_value market"],
    ["상품 설계","assets rule reference brand"],
    ["검증과 수요","counterargument next_check demand"]
  ],
  score_form:[
    ["항목별 평가","market investor difference assets construction"],
    ["근거와 반례","rationale contrary missing next_check"],
    ["후속 조사","handoff_owner effort"]
  ],
  decision_form:[
    ["운용 판단","choice finding"],
    ["검토 근거","hypothesis counterargument next_check"],
    ["자료 인용","source_refs resource_ids"]
  ],
  note_form:[["연구 설계","question method"],["관찰과 반례","finding challenge"],["후속 조사","next_check cites"]]
};

function editorSections(ctx,form,initial,fixed){
  const name=form.paramName;
  const fields=form.inputParams.filter(f=>f.type!=="button"&&!(f.paramName in fixed));
  const byName=new Map(fields.map(f=>[f.paramName,f]));
  const groups=(editorGroups[name]||[]).map(([title,keys])=>{
    const items=keys.split(" ").map(k=>byName.get(k)).filter(Boolean);
    for(const f of items) byName.delete(f.paramName);
    return {title,items};
  }).filter(g=>g.items.length);
  if(byName.size) groups.push({title:"추가 항목",items:[...byName.values()]});
  const hints={
    source_refs:"미입력 시 해당 단계의 전체 입력 자료 인용 · 여러 ID는 쉼표로 구분",
    resource_ids:"여러 ID는 쉼표로 구분",
    target_id:"같은 사례에서 선택한 검토 단계까지 기록한 판단",
    reason:"방법론 고정·탈락·중단 시 입력",
    source:name==="method_form"?"미사용 구간 검증 또는 모의 운용 관측 시에만 입력":""
  };
  const labels={};
  if(name==="idea_form"){
    Object.assign(labels,{title:"아이디어 이름",source_ref:"자료 번호 · 선택",market:"시장과 시점",
      assets:"투자 대상과 기초자산",brand:"ACE 브랜드 적합성과 상품 중복",reference:"경쟁 상품과 개선점"});
    Object.assign(hints,{
      source_ref:fixed.idea_id?"노션 원문 인용 시 N-으로 시작하는 자료 번호 입력":"자동 초안 전체 번호(T01-…) 또는 노션 자료 번호(N-…)",
      title:"이름 생략 시 인용 자료의 제목 사용",
      investor_value:"대상 투자자가 해결하려는 문제",
      market:"지금 이 시장을 검토하는 이유",
      assets:"대상 기업과 기초자산을 선정한 근거",
      reference:"국내 경쟁 상품과 해외 참고 상품 대비 차이",
      rule:"편입 기준, 종목별 비중과 정기 변경 원칙",
      brand:"자사 상품과의 차이 및 중복 범위"
    });
  }
  function control(f){
    const key=f.paramName;
    const field={...f,label:labels[key]||f.label,description:hints[key]||""};
    if(key==="target_id"){
      field.options=ctx.targets.filter(t=>name!=="review_form"||t.independent);
      field.value=null;
    }
    return fieldControl(field,initial[key]??field.value,true);
  }
  const jumps=groups.length>1?`<nav class="editor-jumps" aria-label="작성 항목 이동">${groups.map(({title},i)=>
    `<button type="button" data-jump="${i}" aria-controls="editor-section-${i}">${h(title)}</button>`).join("")}</nav>`:"";
  const sections=groups.map(({title,items},i)=>`<fieldset id="editor-section-${i}">
    ${jumps?`<legend><span>0${i+1}</span>${h(title)}</legend>`:""}
    <div class="editor-fields">${items.map(control).join("")}</div></fieldset>`).join("");
  return {jumps,sections};
}

function editorNavigation(editor){
  const jumps=Array.from(editor.querySelectorAll("[data-jump]"));
  if(!jumps.length) return;
  const body=$(".editor-body",editor);
  const sections=Array.from(body.querySelectorAll("fieldset"));
  const select=i=>jumps.forEach((b,k)=>{
    if(k===i) b.setAttribute("aria-current","location");
    else b.removeAttribute("aria-current");
  });
  let jumpTop=null;
  jumps.forEach((b,i)=>b.onclick=()=>{
    body.scrollTop=i?sections[i].offsetTop-16:0;
    jumpTop=body.scrollTop;
    $("input,textarea,select",sections[i]).focus({preventScroll:true});
    select(i);
  });
  body.onscroll=()=>{
    if(body.scrollTop===jumpTop) return;
    jumpTop=null;
    const bottom=body.scrollTop+body.clientHeight>=body.scrollHeight-1;
    const i=sections.findLastIndex(s=>s.offsetTop<=body.scrollTop+24);
    select(bottom?sections.length-1:Math.max(0,i));
  };
  select(0);
}

function openEditor(ctx,form,initial,fromExample,save){
  const dialog=$("#editor");
  const {params,idea,item,stage,owner,version}=ctx;
  const {paramName:name,inputParams:fields}=form;
  const proposal=name==="idea_form";
  const revision=proposal&&initial.idea_id;
  const title=revision?"아이디어 새 버전 작성":name==="note_form"?"연구 메모 작성":form.label;
  const button=fields.find(f=>f.type==="button");
  const fixed={};
  const contains=key=>fields.some(f=>f.paramName===key);
  let selection="";
  if(contains("run_id")){
    fixed.run_id=stage.run_id;
    selection=`<strong>${h(item.name)} · ${h(item.id)}</strong> ${h(stage.label)} · ${kst(stage.as_of)} KST
      <code>${h(stage.run_id)}</code>`;
  } else if(contains("idea_id")){
    fixed.idea_id=proposal?initial.idea_id||"":idea.id;
    if(contains("version")) fixed.version=version;
    if(fixed.idea_id) selection=`<strong>${h(idea.titles[version])}</strong> ${h(version)}차${revision?" 기준 수정":""}
      <code>${h(fixed.idea_id)}</code>`;
    else if(fromExample) selection="검증 전 예시 가설 · 투자자와 전략 확인 후 새 제안으로 저장";
  }
  if(params.experiment_id&&contains("experiment_id")&&name!=="study_form"){
    fixed.experiment_id=params.experiment_id;
    selection+=`<code>실험 ${h(params.experiment_id)}</code>`;
  }
  const guidance={
    idea_form:revision?"기존 버전 보존 · 노션 자료 인용 시 자료 번호 재확인":
      "직접 작성 시 아이디어 이름, 대상 투자자, 사용 목적 필수. 자동 초안 인용 시 빈 항목만 보완",
    report_form:"선택한 실행의 근거와 검토 상태를 초안으로 저장 · 내용이 같으면 기존 버전 유지",
    study_form:"선택한 제안 버전에 새 실험 등록",
    method_form:"실험 담당자만 진행 가능 · 선택한 검토 단계에 맞는 사유 또는 자료 필요",
    verdict_form:"해당 제안 버전에 검토 결과와 재검토 조건 기록",
    score_form:"제안 작성자를 제외한 평가자의 항목별 1~5점 평가 · 재평가 이력 보존",
    note_form:"특정 상품이나 제안 없이 연구 방법과 반례 기록 가능",
    decision_form:"선택한 ETF와 검토 단계에 운용 판단 또는 보류 사유 기록",
    review_form:"다른 작성자가 남긴 판단에 대한 독립 검토",
    outcome_form:"원래 판단에 사후 결과와 후속 검토 사항 추가"
  };
  const {jumps,sections}=editorSections(ctx,form,initial,fixed);
  dialog.innerHTML=`<form id="workEditor" autocomplete="off">
    <div class="modal-head"><h2 id="editorTitle">${icon(proposal?"idea":"file",21)}${h(title)}</h2>
      <button type="button" class="icon" data-dismiss aria-label="닫기">${icon("close")}</button></div>
    ${jumps}
    <div class="editor-body">
      ${selection?`<div class="editor-context">${selection}</div>`:""}
      <p class="editor-guide">${h(guidance[name]||deskCopy(form.description))}</p>
      ${sections}
    </div>
    <footer><div class="editor-status" role="alert"></div>
      <div class="editor-buttons"><small>작성자 · ${h(owner)}</small>
        <button type="button" class="outline" data-dismiss>취소</button>
        <button type="submit" class="primary">${h(revision?"새 버전 저장":button.label)}</button></div>
    </footer></form>`;
  const editor=$("#workEditor");
  const submit=$("button[type=submit]",editor);
  let dirty=false,busy=false;
  const close=()=>{
    if(!busy&&(!dirty||window.confirm("저장하지 않은 변경 사항을 버리고 닫기"))) dialog.close();
  };
  const warn=e=>{ if(dirty||busy){e.preventDefault(); e.returnValue=true;} };
  window.addEventListener("beforeunload",warn);
  dialog.onclose=()=>{
    window.removeEventListener("beforeunload",warn);
    dialog.replaceChildren();
  };
  dialog.oncancel=e=>{e.preventDefault();close();};
  editor.querySelectorAll("[data-dismiss]").forEach(b=>b.onclick=close);
  editorNavigation(editor);
  editor.oninput=()=>{ dirty=true; };
  editor.onkeydown=e=>{ if(e.key==="Enter"&&e.target.matches("input")&&!e.isComposing) e.preventDefault(); };
  editor.onsubmit=async e=>{
    e.preventDefault();
    if(busy||e.submitter!==submit) return;
    const values={...Object.fromEntries(new FormData(editor)),...fixed};
    const status=$(".editor-status",editor);
    busy=true;
    editor.inert=true;
    status.textContent="저장 중";
    try{
      await save(values);
      dirty=false;
      dialog.close();
    } catch(error){
      status.textContent=editorError(error.message);
    } finally {
      busy=false;
      editor.inert=false;
      if(dialog.open) submit.focus({preventScroll:true});
    }
  };
  dialog.showModal();
  ($("input,textarea,select",editor)||$("[data-dismiss]",editor)).focus({preventScroll:true});
}
