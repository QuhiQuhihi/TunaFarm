// Only local interface copy is edited here. Keep analyst text and citations intact.
function deskCopy(text){
  return ({
    "투자자에게 줄 이점 항목을 입력하세요.":"투자자에게 줄 이점 입력 필요",
    "아이디어 이름 항목을 입력하세요.":"아이디어 이름 입력 필요",
    "ETF와 검토 단계를 확인하세요.":"ETF와 검토 단계 확인 필요",
    "아이디어 ID와 제안 버전을 확인하세요.":"아이디어 ID와 제안 버전 확인 필요",
    "현재 ETF와 검토 단계의 실행 ID를 확인하세요.":"현재 ETF와 검토 단계의 실행 ID 확인 필요",
    "여러 ID는 쉼표로 구분하세요.":"여러 ID 입력 시 쉼표로 구분",
    "기존 아이디어 ID를 확인하세요. 처음 저장할 때는 ID를 비워 두세요.":"기존 아이디어 ID 확인 필요 · 새 제안은 ID 없이 저장",
    "Tuna Farm Explorer 실행 파일로 대시보드를 다시 열어 주세요.":"접근 권한 만료 · Tuna Farm Explorer.cmd 재실행 필요",
    "로컬 연구 기록을 열 수 없습니다. 자료와 폴더 접근 권한을 확인하세요.":"연구 기록 조회 불가 · 자료와 폴더 접근 권한 확인 필요",
    "화면과 입력 항목을 다시 확인하세요.":"선택한 화면과 입력 항목 확인 필요",
    "기존 상품과 개선점":"경쟁 상품 대비 개선점",
    "여러 ID는 쉼표로 구분합니다.":"여러 ID는 쉼표로 구분",
    "자료와 제안 검색":"제목·내용 검색",
    "테마 번호 또는 아이디어 ID":"테마 번호·아이디어 ID",
    "이름·코드·방법 · 쉼표로 구분":"상품명·코드·운용 방식",
    "비우면 현재 연구에 연결된 공시 자료를 표시합니다.":"미입력 시 현재 연구의 공시 자료",
    "날짜를 확인하세요.":"날짜 확인 필요",
    "선택한 ETF의 검증을 통과한 실행만 인용할 수 있습니다.":"선택한 ETF의 검증 통과 기록만 인용 가능",
    "로컬 연결이 끊겼습니다.":"로컬 연결 종료"
  })[text]||text;
}

const boardDate=s=>s&&s.includes("T")?kst(s).slice(0,10):h(s||"—");
const pill=(label,color="")=>`<span class="desk-tag ${color}">${h(label)}</span>`;
const proofLink=(label="상세 근거")=>`<button class="desk-jump" data-proof>${label}${icon("down",15)}</button>`;
function boardHead(title,info="",action=""){
  return `<div class="board-head"><h2>${h(title)}${info?`<small>${h(info)}</small>`:""}</h2>${action}</div>`;
}
function boardMetric(title,value,extra="",color="",attrs=""){
  const tag=attrs?"button":"div";
  return `<${tag} ${attrs} class="board-metric ${color}"><small>${h(title)}${attrs?icon("right",14):""}</small>
    <strong>${value}</strong>${extra?`<span>${h(extra)}</span>`:""}</${tag}>`;
}
const boardEmpty=(text,action="")=>`<div class="board-empty">${icon("file",19)}<span>${h(text)}</span>${action}</div>`;
const boardGroup=(key,options,current)=>`<div class="group">${options.map(([k,label])=>
  choice("mode",k,h(label),k===current).replace("data-mode=",`data-scope="${key}" data-mode=`)).join("")}</div>`;
function boardList(title,rows,action=""){
  return `<section class="card">${boardHead(title,"",action)}${rows.join("")}</section>`;
}
const boardText=(label,value)=>`<div class="board-text"><h3>${h(label)}</h3><p>${h(value||"미작성")}</p></div>`;
const boardShort=(s,n=98)=>String(s||"").length>n?h(s.slice(0,n))+"…":h(s);
function researchNotes(rows,ui){
  if(!rows.length) return "";
  const index=Number(ui.memo||0),item=rows[index];
  return `<div class="board-pair">${boardList("연구 메모",[
    `<div class="board-scroll">${rows.map((r,i)=>`<button class="desk-row" data-scope="memo" data-mode="${i}" aria-pressed="${i===index}">
      <span><strong>${boardShort(r.question,60)}</strong><small>${h(r.actor)} · ${boardDate(r.recorded_at)}</small></span>${icon("right",16)}</button>`).join("")}</div>`])}
    <section class="card">${boardHead("메모 상세","",proofLink("전체 기록"))}
    <h3>${h(item.question)}</h3><code>${h(item.experiment_id)}</code>
    ${boardText("관찰과 해석",item.finding)}${boardText("반례와 한계",item.challenge)}${boardText("다음 확인",item.next_check)}</section></div>`;
}
function peerCards(rows,ui){
  if(!rows.length) return "";
  const group=ui.region||(rows.some(r=>r.id.endsWith(".XKRX"))?"KR":"US");
  const products=rows.filter(r=>r.id.endsWith(".XKRX")===(group==="KR"));
  return `<section class="card">${boardHead("상품별 운용 방식",`${products.length}개`,
    boardGroup("region",[["KR","국내 경쟁 상품"],["US","해외 참고 상품"]],group))}
    ${products.length?table(["ETF · 코드","운용 방식","선정 기준","보수 기준","자료 기준일"],products.map(r=>
      `<tr><td>${external(r.url,r.name)}<small class="board-code">${h(r.id)}</small></td>
      <td>${h(r.style)}</td><td class="prose-cell">${h(r.method)}</td><td>${finite(r.fee_pct)?h(r.fee_label)+" "+r.fee_pct+"%":"비용 미확인"}</td><td>${h(r.as_of)}</td></tr>`).join(""),"board-scroll"):boardEmpty("해당 지역의 비교 상품 없음")}
    <div class="foot">국내 총보수와 미국 총비용률의 산정 기준 상이 ${proofLink("현지 통화별 관측")}</div></section>`;
}

function researchCards(ctx){
  const {widget,overview:info,ui}=ctx;
  if(widget.id==="timing") return timingCards(info,ui);
  if(["filings","filings_m"].includes(widget.id)) return filingPresets(ctx.params);
  if(!info) return "";
  if(info.ideas) return ideaCards(ctx);
  if(info.notes) return researchNotes(info.notes,ui);
  if(info.peers) return peerCards(info.peers,ui);
  return "";
}

function filingPresets(params){
  const dated=params.filing_mode==="point_in_time";
  return `<section class="card filing-tools">${boardHead("국내외 공시 검색","DART · SEC",pill(dated?"연구 시점 기준":"사후 조회",dated?"blue":"gold"))}
    <div class="issuer-picks"><strong>검색 조건 예시</strong>
      <button data-preset="revenue">클라우드 · 매출액</button><button data-preset="center">미국 · data center</button>
      <button data-preset="audit">감사인 의견</button></div>
    <p class="caption">${dated?"기준일 0시(KST) 전 로컬 저장 확인분만 조회 · 당일 제출분, 사후 해설, 이전 공시 대조 제외 · 최초 공개 시각 별도 확인 필요":
      "기준일 당일 제출분까지 포함 · 기준일 미입력 시 수집한 전체 기간 조회"} · 검색 예시 선택 후 조회 버튼으로 적용</p></section>`;
}

// Inspect only inert headings to index the original document. Its markup stays in the sandbox.
function reportIndex(proof,frame,html){
  const inert=document.createElement("template");
  inert.innerHTML=html;
  const body=inert.content.querySelector("main.tf");
  if(!body) return;
  const parts=[...body.children];
  const starts=parts.map((n,i)=>n.matches(".section-head")?i:-1).filter(i=>i>=0);
  if(starts.length<2) return;
  const menu=document.createElement("select");
  menu.setAttribute("aria-label","근거 항목 선택");
  menu.add(new Option("전체 근거",""));
  for(const i of starts){
    const label=$("h2",parts[i])?.textContent||"";
    if(label) menu.add(new Option(label,String(i)));
  }
  if(menu.length<3) return;
  const original=frame.srcdoc;
  menu.onchange=()=>{
    const hidden=[];
    let section;
    for(let i=0;i<parts.length;i++){
      if(parts[i].matches(".section-head")) section=String(i);
      if(!section||!menu.value||section===menu.value) continue;
      // Keep alerts visible even when a single source section is selected.
      if(parts[i].matches("style,.notice,[role=alert]")||$(".alert,[role=alert]",parts[i])) continue;
      hidden.push("main.tf>:nth-child("+(i+1)+")");
    }
    frame.srcdoc=original+(hidden.length?"<style>"+hidden.join(",")+"{display:none!important}</style>":"");
  };
  $(".controls",proof).prepend(menu);
}

function reportShell(ctx,frame){
  const result=$("#workResult");
  const overview=document.createElement("div");
  overview.id="researchOverview";
  if(["inbox","strategy"].includes(ctx.widget.id)&&ctx.overview?.selected){
    result.replaceChildren(overview);
    updateOverview(ctx);
    return;
  }
  const proof=document.createElement("section");
  proof.className="desk-proof";
  proof.innerHTML=`<div class="board-head"><h2>${h(ctx.widget.name)} <small>상세 근거·원문</small></h2>
    <div class="controls"><button class="desk-jump" data-top>맨 위로</button>
    <button class="icon" data-wide aria-label="자료 확대" title="자료 확대">${icon("expand",17)}</button></div></div>`;
  reportIndex(proof,frame,frame.srcdoc);
  proof.append(frame);
  if(ctx.widget.id==="timing"||(["inbox","strategy"].includes(ctx.widget.id)&&ctx.overview?.ideas)){
    const disclosure=document.createElement("details");
    const label=ctx.widget.id==="timing"?"분석 근거와 자료 출처":"자료 출처";
    disclosure.innerHTML=`<summary>${label}</summary>`;
    disclosure.append(proof);
    result.replaceChildren(overview,disclosure);
  }else result.replaceChildren(overview,proof);
  updateOverview(ctx);
}

function updateOverview(ctx){
  const root=$("#researchOverview");
  observer.disconnect();
  try{
    root.innerHTML=ctx.unavailable?note("요약 보류 · 아래 상세 자료의 기준일과 출처 확인 필요"):researchCards(ctx);
  }catch{
    root.innerHTML=note("요약 표시 보류 · 아래 원자료 확인 필요");
  }
  if(ctx.widget.id==="timing"){
    timingScrollTo(3);
    attachRegimePlot(ctx);
  }
  if(ctx.widget.id==="strategy"&&ctx.overview?.selected?.study) bindStrategy(root,ctx);
}
