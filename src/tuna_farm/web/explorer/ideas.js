function exampleDraft(product){
  const draft=proposalCopy(product.proposal);
  const prefix=product.name+" · ";
  if(draft.reference?.startsWith(prefix)){
    draft.reference=draft.reference.slice(prefix.length);
    draft.brand=product.name;
  }
  return draft;
}
function ideaLibrary(ctx){
  const {themes,sources}=ctx.overview;
  const rows=[
    ...themes.map(t=>({...t,kind:"batch",category:"자동 초안",date:t.as_of})),
    ...sources.map(t=>({...t,category:t.kind==="theme"?"테마 후보":"리서치 작업",date:t.date||t.edited_at}))
  ];
  // Keep prompts from ETF research separate from analyst records.
  if(!ctx.params.idea_id&&!ctx.params.query&&(!ctx.params.kind||ctx.params.kind==="all")){
    for(const f of data.funds){
      if(!f.proposal) continue;
      const draft=exampleDraft(f);
      rows.push({category:"예시 가설",kind:"sample",title:draft.title,code:f.id,date:f.date,status:"검증 전",
        summary:draft.investor_value,next_check:draft.next_check,observation:draft.counterargument,draft});
    }
  }
  return rows;
}

function candidatePreview(row,index,ctx){
  const sample=row.kind==="sample";
  const proposal=["inbox","strategy"].includes(ctx.widget.id);
  const canWrite=proposal&&(sample||row.ref);
  const selected=ctx.params.idea_id===row.code;
  return `<section class="card preview-card">
    ${boardHead("선택한 자료","",pill(row.category,sample?"violet":"aqua"))}
    <div class="preview-meta">${icon("calendar",15)}${boardDate(row.date)}<code>${h(row.code||row.ref)}</code></div>
    <h3>${h(row.title)}</h3>
    ${row.gate?`<div class="desk-gate">${h(row.gate)}</div>`:""}
    ${boardText(sample||row.kind==="batch"?"투자 가설":"조사 내용",row.summary)}
    ${row.observation?boardText(sample?"반론":"관측 근거",row.observation):""}
    ${boardText("다음 확인",row.next_check)}
    ${row.ref?`<code class="ref-label">${h(row.ref)}</code>`:""}
    ${!row.ref&&!sample?note("자료 버전 확인 전 제안 인용 보류"):""}
    <div class="preview-actions">${canWrite?`<button class="primary" data-draft="${index}">${icon("plus",16)}이 자료로 제안 작성</button>`:""}
      ${sample?`<button class="outline" data-example="${h(row.code)}">가설 원문</button>`:
        row.code&&!selected?`<button class="outline" data-case="${h(row.code)}">분석 근거 ${icon("right",14)}</button>`:proofLink("원자료")}</div>
  </section>`;
}

function ideaCandidates(ctx){
  const {ui}=ctx,items=ctx.library;
  if(!items.length) return boardEmpty("조건에 맞는 조사 자료 없음",ctx.params.idea_id?
      '<button class="link" data-case="">전체 후보</button>':'<button class="link" data-clear>검색 초기화</button>');
  const kinds=["batch","theme","task","sample"].filter(kind=>items.some(r=>r.kind===kind));
  const kind=kinds.includes(ui.kind)?ui.kind:kinds[0];
  const rows=items.map((row,i)=>({row,i})).filter(x=>x.row.kind===kind);
  const index=rows.find(x=>x.i===Number(ui.candidate))?.i??rows[0].i;
  const grouped=kinds.map(k=>[k,`${items.find(r=>r.kind===k).category} ${items.filter(r=>r.kind===k).length}`]);
  const cards=ui.layout==="cards";
  const active=items[index];
  const rowButton=({row:r,i})=>`<button data-scope="candidate" data-mode="${i}" class="candidate-name"
    aria-pressed="${i===index}"><b>${h(r.title)}</b><small>${h(r.code||r.ref)}</small></button>`;
  const list=cards?`<div class="candidate-cards">${rows.map(({row:r,i})=>`<button data-scope="candidate" data-mode="${i}"
    aria-pressed="${i===index}"><span>${pill(r.status||r.category)}<small>${boardDate(r.date)}</small></span>
    <strong>${h(r.title)}</strong><span>${boardShort(r.summary,85)}</span></button>`).join("")}</div>`:
    table(["주제·자료 번호","구분·상태","자료 기준일",""],rows.map(x=>`<tr ${x.i===index?'class="is-chosen"':""} data-candidate-row="${x.i}">
      <td>${rowButton(x)}</td><td>${pill(x.row.status||x.row.category,x.i===index?"aqua":"")}</td>
      <td>${boardDate(x.row.date)}</td><td>${icon("right",16)}</td></tr>`).join(""),"candidate-table");
  return `<div class="board-pair candidates"><section class="card">
    ${boardHead("조사 후보","",`<div class="group switches">
      <button data-scope="layout" data-mode="list" aria-pressed="${!cards}" aria-label="후보 표" title="후보 표">${icon("table",16)}</button>
      <button data-scope="layout" data-mode="cards" aria-pressed="${cards}" aria-label="후보 카드" title="후보 카드">${icon("grid",16)}</button></div>`)}
    ${boardGroup("kind",grouped,kind)}${list}<div class="foot"><span>${kind==="sample"?"ETF 리서치의 검증 전 예시 · 저장한 제안과 별도":kind==="batch"?"자료 수집 당시의 가설 · 검토 전":"노션 원본의 상태와 자료 기준일"}</span>${proofLink()}</div>
  </section>${candidatePreview(active,index,ctx)}</div>`;
}
function ideaRegister(ctx){
  const {ideas}=ctx.overview;
  const title=ctx.params.query?"검색된 제안":"저장한 제안";
  if(!ideas.length) return `<section class="card" id="ideaRegister">${boardHead(title,"0건")}
    ${boardEmpty(ctx.params.query?"일치하는 제안 없음":"ETF 코드 없이 투자자와 사용 목적부터 기록 가능",toPanel("inbox","아이디어 발굴"))}</section>`;
  const mode=ctx.ui.progress||"all";
  const rows=ideas.filter(r=>mode==="all"||(mode==="missing")===(r.missing.length>0));
  const action=boardGroup("progress",[["all","전체"],["missing","작성 중"],["ready","필수 항목 작성"]],mode);
  const entries=rows.map(r=>{
    const ready=4-r.missing.length;
    return `<tr><td><button class="candidate-name" data-pick-idea="${h(r.id)}"><b>${h(r.title)}</b><small>${h(r.id)}</small></button></td>
      <td>${r.version}차</td><td><span class="check-segments" title="${h(r.missing.join(" · ")||"필수 항목 작성")}">${[1,2,3,4].map(i=>`<i class="${i<=ready?"filled":""}"></i>`).join("")}</span>${ready}/4</td>
      <td>${h(r.owner)}</td><td>${boardDate(r.recorded_at)}</td><td><button class="desk-jump" data-pick-idea="${h(r.id)}">선택 ${icon("right",14)}</button></td></tr>`;
  }).join("");
  return `<section class="card" id="ideaRegister">${boardHead(title,`${ideas.length}건`,action)}
    ${rows.length?table(["제안명 · ID","최신 버전","실험 전 필수 항목","작성자","기록일 (KST)",""],entries,"board-scroll"):boardEmpty("해당 상태의 제안 없음")}
    <div class="foot">필수 항목은 경쟁 상품 조사, 검증 규칙, 기각 조건, 검증 방법의 작성 여부</div></section>`;
}

function ideaRecord(ctx){
  const r=ctx.overview.selected;
  const reviewing=ctx.widget.id==="verdict";
  const testing=["validation","incubation"].includes(ctx.widget.id);
  const timeline=r.versions.map(v=>`<button class="desk-row" data-version="${v.version}" aria-pressed="${v.version===r.version}">
    ${pill(v.version+"차",v.version===r.version?"aqua":"")}<span><strong>${h(v.title)}</strong>
    <small>${h(v.owner)} · ${kst(v.recorded_at).slice(0,16)} KST</small></span>${icon("right",15)}</button>`).join("");
  const thesis=`<div class="board-pair"><section class="card">
    ${boardHead(r.title,r.version+"차",proofLink("원문·수정 내역"))}
    <div class="desk-lead">${h(r.investor_value)}</div>
    <div class="idea-fields">${[["시장과 시점",r.market],["기업·기초자산",r.assets],["경쟁 상품 대비 개선점",r.reference],
      ["편입·비중 규칙",r.rule],["반론과 기각 조건",r.counterargument],["다음 검증",r.next_check],["예상 수요와 근거",r.demand],["자사 상품과의 중복",r.brand]].map(([label,value])=>boardText(label,value)).join("")}</div>
    </section><aside class="card">
    ${boardHead("제안 이력",`${r.versions.length}건`)}<div class="board-scroll">${timeline}</div>
    ${boardText("실험 전 확인",r.missing.length?"미작성 · "+r.missing.join(", "):"필수 항목 작성 완료 · 검증 결과와 별도")}
    <div class="foot">${toPanel("validation","전략 검증")}${toPanel("verdict","검토와 결과")}</div>
    </aside></div>`;
  const studies=`<section class="card">${boardHead("연결된 실험",`${r.experiments.length}건`,toPanel(testing?"strategy":"validation",testing?"전략 연구":"전략 검증"))}
    ${r.experiments.length?table(["실험 ID","자료 구분","단계","고정 방법론","기준일"],r.experiments.map(s=>
      `<tr><td><button class="link" data-trial="${h(s.id)}">${h(s.id)}</button></td><td>${h(s.kind)}</td><td>${pill(s.status)}</td>
      <td>${h(s.method_id||"—")}</td><td>${boardDate(s.as_of)}</td></tr>`).join("")):boardEmpty("이 제안 버전에 연결된 실험 없음")}
    ${r.missing.length?note("실험 전 미작성 항목 · "+r.missing.join(", ")):""}</section>`;
  const reviews=`<div class="board-pair">${boardList("개발 판단",r.reviews.length?r.reviews.map(v=>
    `<article class="record-line">${pill(v.label,"aqua")} <small>${h(v.owner)} · ${boardDate(v.recorded_at)} · ${v.independent?"독립 검토":"자체 검토"}</small>
    <p>${h(v.rationale)}</p>${boardText("다음 확인",v.next_check)}</article>`):[boardEmpty("이 버전의 검토 기록 없음")],toPanel("verdict","검토와 결과"))}
    ${boardList("독립 평가",r.scores.length?r.scores.map(v=>`<div class="record-line"><strong>${num(v.total,1)}점 · ${h(v.band)}</strong>
    <p>${h(v.next_check)}</p><small>${h(v.owner)} · ${boardDate(v.recorded_at)}</small></div>`):[boardEmpty("이 버전의 평가 기록 없음")])}</div>`;
  if(reviewing) return reviews+thesis;
  if(testing) return studies;
  return thesis+studies+reviews;
}

function ideaCards(ctx){
  const {overview:r,params,widget}=ctx;
  if(r.selected) return ideaRecord(ctx);
  if(params.idea_id&&!ctx.library.length) return "";
  if(params.idea_id) return ideaCandidates(ctx);
  const inbox=widget.id==="inbox";
  const count=r.ideas.filter(i=>i.missing.length).length;
  const summary=`<div class="board-strip">
    ${boardMetric("테마 후보",`${r.sources.filter(s=>s.kind==="theme").length}건`,"노션 원본","aqua",'data-kind-filter="theme"')}
    ${boardMetric("리서치 작업",`${r.sources.filter(s=>s.kind==="task").length}건`,"노션 원본","blue",'data-kind-filter="task"')}
    ${boardMetric("저장한 제안",`${r.ideas.length}건`,"아이디어 ID 기준","violet",'data-register="all"')}
    ${boardMetric("작성 중인 제안",`${count}건`,"실험 전 필수 항목 미작성","gold",'data-register="missing"')}
  </div>`;
  if(!inbox) return ideaRegister(ctx)+(r.themes.length?ideaCandidates(ctx):"");
  const hasResearch=r.ideas.length||r.sources.length||r.themes.length;
  return (hasResearch&&params.kind==="all"&&!params.query?summary:"")+ideaCandidates(ctx)+ideaRegister(ctx);
}
