"use strict";
const token=document.querySelector('meta[name="distiller-token"]').content;
const labels={COLLECTING:"等待素材",READY_FOR_AGENT:"可交給 Agent 提煉",CANDIDATE:"候選能力包",STALE:"來源已更新，需重新提煉"};
const kinds={public_person:"公眾人物",private_person:"身邊的人",knowledge_system:"知識體系"};
let current=null,jobs=[],noticeTimer,navigationEpoch=0;
const $=selector=>document.querySelector(selector);
function el(tag,props={},...children){
  const node=document.createElement(tag);
  for(const [key,value] of Object.entries(props)){
    if(key.startsWith("on"))node.addEventListener(key.slice(2).toLowerCase(),value);
    else if(key==="className")node.className=value;
    else if(key in node&&!key.startsWith("aria-"))node[key]=value;
    else node.setAttribute(key,String(value));
  }
  for(const child of children.flat(Infinity)){if(child!==null&&child!==undefined)node.append(child instanceof Node?child:document.createTextNode(String(child)));}
  return node;
}
function notice(message,error=false){
  clearTimeout(noticeTimer);
  const node=$("#notice");node.textContent=message;node.className="notice visible"+(error?" error":"");
  node.setAttribute("role",error?"alert":"status");
  noticeTimer=setTimeout(()=>{node.className="notice";},error?12000:5000);
}
async function request(path,body){
  let response;
  try{response=await fetch(path,{method:body===undefined?"GET":"POST",headers:{"X-Distiller-Token":token,...(body===undefined?{}:{"Content-Type":"application/json"})},body:body===undefined?undefined:JSON.stringify(body)});}
  catch{throw new Error("本機連線中斷。保留頁面；啟動蒸餾器後重新整理，再試一次。");}
  if(!response.ok){let message="本機處理失敗。";try{message=(await response.json()).error||message;}catch{}throw new Error(message);}
  return response;
}
async function api(path,body){return (await request(path,body)).json();}
async function busy(button,action){
  button.disabled=true;const old=button.textContent;button.textContent="處理中…";
  try{await action();}catch(error){notice(error.message,true);}finally{button.disabled=false;button.textContent=old;}
}
function button(text,action,primary=false){const node=el("button",{type:"button",className:primary?"primary":"",onClick:()=>busy(node,action)},text);return node;}
function field(label,control,hint=""){return el("label",{},label,hint?el("span",{className:"hint"},hint):null,control);}
function section(title,...children){return el("section",{className:"section"},el("h2",{},title),...children);}
function list(items){return el("ul",{},items.map(text=>el("li",{},text)));}
function fileBase64(file){
  if(file.size>2*1024*1024)throw new Error("每份文字材料最多2 MiB。請先分拆文件。");
  return new Promise((resolve,reject)=>{const reader=new FileReader();reader.onerror=()=>reject(new Error("無法讀取所選檔案。"));reader.onload=()=>resolve(reader.result.split(",")[1]);reader.readAsDataURL(file);});
}
async function download(path,filename){
  const response=await request(path);const blob=await response.blob();const url=URL.createObjectURL(blob);
  const link=el("a",{href:url,download:filename});document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),2000);
  notice("下載已送至瀏覽器。");
}
async function refresh(id){
  const epoch=++navigationEpoch;
  const targetId=id||current?.id;
  const nextJobs=await api("/api/jobs");
  const nextJob=targetId?await api("/api/jobs/"+targetId):null;
  if(epoch!==navigationEpoch)return;
  jobs=nextJobs;
  if(nextJob){current=nextJob;localStorage.setItem("distiller-last-job",current.id);renderWorkspace();}
  renderSidebar();
}

function renderSidebar(){
  const nav=el("nav",{"aria-label":"已保存的蒸餾工作"},el("ul",{},jobs.map(job=>el("li",{},el("button",{type:"button","aria-current":String(current?.id===job.id),onClick:()=>refresh(job.id).catch(e=>notice(e.message,true))},job.title,el("small",{},kinds[job.kind]+" · "+labels[job.status]))))));
  $("#sidebar").replaceChildren(button("＋ 新建蒸餾",async()=>showCreate(),true),nav,el("p",{className:"help"},"材料與能力包只存這台 Mac。重新整理會保留已保存進度。"),button("完善蒸餾器",async()=>showImprovements()));
}
function focusWorkspace(){
  const heading=document.querySelector("#workspace h1");
  if(heading){heading.tabIndex=-1;heading.focus({preventScroll:true});}
}

async function showImprovements(){
  const epoch=++navigationEpoch;
  const entries=await api("/api/v1/improvements");
  if(epoch!==navigationEpoch)return;
  const title=el("input",{required:true,maxLength:100,placeholder:"例如：直接接入片語選定材料"});
  const kind=el("select",{},el("option",{value:"feature"},"新能力"),el("option",{value:"bug"},"問題修復"),el("option",{value:"improvement"},"使用改善"));
  const expectation=el("textarea",{required:true,maxLength:4000,placeholder:"完成後，你應該能做甚麼？如何確認有效？"});
  const context=el("textarea",{maxLength:8000,placeholder:"可留空。預設不附加來源、私人材料或健康資料。"});
  const submit=el("button",{type:"submit",className:"primary"},"保存改進需求");
  const form=el("form",{onSubmit:event=>{event.preventDefault();busy(submit,async()=>{
    await api("/api/v1/improvements",{title:title.value,kind:kind.value,expectation:expectation.value,context:context.value});
    if(navigationEpoch===epoch)await showImprovements();notice("已存本機改進佇列，沒有寄出或自動執行。");
  });}},field("想完善甚麼",title),field("類型",kind),field("期待結果與驗收",expectation),field("補充說明",context),el("div",{className:"actions"},submit));
  $("#workspace").replaceChildren(el("h1",{},"讓蒸餾器持續完善"),el("p",{className:"intro"},"保存下一步的問題與驗收期待。開發接口有版本，材料與能力包保持可移轉；所有需求只存在本機。"),
    el("div",{className:"actions"},button("下載接口契約",async()=>download("/api/v1/guide","蒸餾器接口.md")),button("下載候選格式",async()=>download("/api/v1/draft-schema","draft-schema.json"))),
    section("提出改進",form),section("已保存需求",entries.length?entries.map(e=>el("article",{className:"source"},el("h3",{},e.title),el("p",{},e.expectation),el("small",{},"待評估 · "+new Date(e.created_at).toLocaleString("zh-Hant-HK",{timeZone:"Asia/Hong_Kong",hour12:false})))):el("p",{className:"empty"},"尚未提出需求。可先記錄一個能驗收的改善。")));
  focusWorkspace();
}

function showCreate(){
  const epoch=++navigationEpoch;
  const name=el("input",{required:true,maxLength:100,placeholder:"例如：一位教練、一門課程"});
  const kind=el("select",{},...Object.entries(kinds).map(([value,text])=>el("option",{value},text)));
  const purpose=el("textarea",{required:true,maxLength:1000,placeholder:"你希望用這個視角處理哪些問題？"});
  const consent=el("input",{type:"checkbox"});
  const consentRow=el("label",{className:"consent",hidden:true},consent,"我確認該對象已同意使用這些材料，且本次用途在其同意範圍內。");
  kind.addEventListener("change",()=>{consentRow.hidden=kind.value!=="private_person";consent.required=kind.value==="private_person";});
  const submit=el("button",{type:"submit",className:"primary"},"建立蒸餾工作");
  const form=el("form",{className:"new-form",onSubmit:event=>{event.preventDefault();busy(submit,async()=>{const job=await api("/api/jobs",{title:name.value,kind:kind.value,purpose:purpose.value,consent:consent.checked});if(navigationEpoch===epoch)await refresh(job.id);notice("已建立。下一步加入素材。");});}},
    el("h1",{},"把材料，變成可用的思考方式"),
    el("p",{className:"help"},"先定對象與用途。思想、表達、來源與未知會分開保存。"),
    field("蒸餾對象",name),field("類型",kind),field("用途",purpose),consentRow,
    el("p",{className:"help"},"身邊的人只使用已獲同意的本地材料。第一版不自動搜尋或上傳內容。"),
    el("div",{className:"actions"},submit,button("返回工作",async()=>{if(current)renderWorkspace();})));
  $("#workspace").replaceChildren(form);name.focus();
}
function refs(ids){
  return el("div",{className:"references"},ids.map(id=>button(id,async()=>showEvidence(id))));
}
function showEvidence(id){
  const unit=current.evidence.find(item=>item.id===id);if(!unit)return;
  const target=$("#evidence-detail");
  const time=unit.start_s===undefined?"文字材料":`${unit.start_s.toFixed(2)}–${unit.end_s.toFixed(2)} 秒`;
  const content=el("article",{className:"evidence",tabIndex:-1},el("h3",{},id),el("small",{},(unit.speaker||"未標註講者")+" · "+time),el("blockquote",{},unit.text),el("small",{},"來源類型："+unit.kind));
  target.replaceChildren(content);content.scrollIntoView({block:"center"});content.focus({preventScroll:true});
}
function sourceSection(){
  const files=el("input",{type:"file",accept:".txt,.md,.srt,.json",multiple:true,required:true});
  const author=el("input",{maxLength:2000,placeholder:"可留空；不推測身份"});
  const url=el("input",{type:"url",maxLength:2000,placeholder:"原文或影片網址（可留空）"});
  const date=el("input",{type:"date"});
  const submit=el("button",{type:"submit"},"加入所選材料");
  const form=el("form",{onSubmit:event=>{event.preventDefault();busy(submit,async()=>{
    const jobId=current.id,operationEpoch=navigationEpoch;
    const metadata={author:author.value,url:url.value,date:date.value};
    const selected=[...files.files];if(!selected.length)throw new Error("請先選擇材料。");
    for(const file of selected){const data_b64=await fileBase64(file);await api(`/api/jobs/${jobId}/materials`,{filename:file.name,data_b64,metadata});}
    if(current.id===jobId&&navigationEpoch===operationEpoch)await refresh(jobId);notice("材料已保存至原工作。原始內容與來源警告保留。");
  });}},
    field("選擇文字、字幕或片語工作記錄",files,"TXT、MD、SRT；片語請選定一支影片的 job.json。每份最多2 MiB。"),
    el("details",{},el("summary",{},"補充作者與來源"),field("作者／講者",author),field("原始來源網址",url),field("來源日期",date)),
    el("div",{className:"actions"},submit));
  const sourceRows=current.materials.map(material=>el("article",{className:"source"},el("h3",{},material.filename),
    el("small",{},material.unit_count+" 個來源單元 · "+(material.metadata.author||"作者未確認")),
    el("details",{},el("summary",{className:"compact"},"來源完整性與辨識狀態"),el("small",{},"SHA256："+material.sha256),material.warnings.length?list(material.warnings):el("p",{className:"help"},"沒有附加警告；不代表內容已核實。"))));
  return section("材料與來源",el("p",{},"選定材料後才提煉。原文、摘要與推論保持分開。"),
    current.materials.length?sourceRows:el("p",{className:"empty"},"還沒有材料。先加入你有權使用的原文或逐字稿。"),
    el("details",{},el("summary",{},"加入材料"),form),el("div",{id:"evidence-detail"}));
}
function draftSection(){
  const taskDownload=button("下載 Agent 提煉任務",async()=>download(`/api/jobs/${current.id}/task`,"蒸餾任務.md"),!current.draft);
  taskDownload.disabled=current.evidence.length===0;
  const copy=button("複製提煉任務",async()=>{
    const text=await (await request(`/api/jobs/${current.id}/task`)).text();
    try{await navigator.clipboard.writeText(text);notice("已複製。交給你選定的 Agent，完成後匯入結果。");}
    catch{throw new Error("瀏覽器未允許複製；請下載 Agent 提煉任務。");}
  });copy.disabled=current.evidence.length===0;
  const studyDownload=button("下載分批精讀包",async()=>download(`/api/v1/jobs/${current.id}/study`,"分批精讀-"+current.title+".zip"));
  studyDownload.disabled=current.evidence.length===0;
  const report=el("div",{"aria-live":"polite"});
  const quality=button("檢查覆蓋與缺口",async()=>{
    const jobId=current.id,operationEpoch=navigationEpoch;
    const data=await api(`/api/v1/jobs/${jobId}/quality`);
    if(current.id!==jobId||navigationEpoch!==operationEpoch)return;
    report.replaceChildren(el("p",{className:"quality-note"},data.notice),
      el("p",{},data.candidate_current?`當前候選引用 ${data.cited_evidence} / ${data.total_evidence} 個單元（${(data.citation_coverage*100).toFixed(1)}%）`: "尚無當前來源的有效候選；舊候選不計入覆蓋。"),
      el("p",{},`當前版本 ${data.current_evaluation_entries} 筆評估；另有 ${data.historical_evaluation_entries} 筆歷史評估。`),
      el("details",{},el("summary",{},"逐材料引用與來源警告"),data.materials.map(m=>el("article",{className:"source"},el("h3",{},m.filename),el("p",{},`引用 ${m.cited_evidence} / ${m.total_evidence} 個單元`),m.warnings.length?list(m.warnings):el("p",{},"沒有附加警告；不代表內容已核實。")))),
      el("details",{},el("summary",{},`未引用來源 ${data.uncited_evidence_ids.length} 個（前10個；完整列表請下載品質報告）`),refs(data.uncited_evidence_ids.slice(0,10))),
      ...data.models.map(m=>el("p",{className:"help"},m.title+"："+m.notice)));
  });
  const qualityDownload=button("下載品質報告",async()=>download(`/api/v1/jobs/${current.id}/quality`,"品質報告.json"));
  const file=el("input",{type:"file",accept:".json",required:true});
  const submit=el("button",{type:"submit"},"驗證並保存候選");
  const form=el("form",{onSubmit:event=>{event.preventDefault();busy(submit,async()=>{
    const jobId=current.id,operationEpoch=navigationEpoch;
    if(file.files[0].size>500000)throw new Error("候選檔最多500 KB。");
    let data;try{data=JSON.parse(await file.files[0].text());}catch{throw new Error("候選不是有效 JSON。請使用 Agent 回傳的檔案。");}
    await api(`/api/jobs/${jobId}/draft`,data);if(current.id===jobId&&navigationEpoch===operationEpoch)await refresh(jobId);notice("候選已保存。引用通過，語義仍須獨立評估。");
  });}},field("選擇 Agent 回傳的候選檔",file),el("div",{className:"actions"},submit));
  const items=[el("p",{},"工作台整理來源與檢查引用。思想提煉由你選定的 Agent 完成；沒有自動呼叫模型服務。"),
    el("div",{className:"actions"},studyDownload,taskDownload,copy),
    el("p",{className:"help"},"大材料使用分批精讀包：逐批保留機制、條件、反例與未知，再跨批整合。產生任務不代表已讀或已完成；仍由 Agent 執行。"),
    el("div",{className:"actions"},quality,qualityDownload),report,
    el("p",{className:"help"},"將任務檔交給 Codex 等 Agent，要求依檔案完成並保存候選 JSON，再回來選取結果。私密材料只交予獲准的本機環境。"),
    el("details",{},el("summary",{},"匯入提煉結果"),form)];
  if(!current.draft)items.push(el("p",{className:"empty"},"素材已準備後，可產生第一份思想框架。"));
  else{
    const draft=current.draft.content;
    items.push(el("p",{className:"compact"},`版本 ${current.draft.version} · ${draft.models.length} 個模型 · ${draft.heuristics.length} 條啟發式`));
    if(current.status==="STALE")items.push(el("p",{className:"quality-note"},"已加入新材料。以下是舊版本；重新提煉前不可匯出。"));
    for(const model of draft.models)items.push(el("details",{className:"model"},el("summary",{},model.title),el("p",{},model.principle),el("p",{},"適用："+model.when),el("ol",{},model.steps.map(s=>el("li",{},s))),el("p",{},"失效與限制"),list(model.limits),refs(model.evidence)));
    if(draft.heuristics.length)items.push(el("details",{className:"model"},el("summary",{},"判斷啟發式"),draft.heuristics.map(h=>el("article",{className:"source"},el("h3",{},h.condition),el("p",{},h.action),list(h.limits),refs(h.evidence)))));
    items.push(el("details",{className:"model"},el("summary",{},"保留的分歧與誠實邊界"),draft.contradictions.map(c=>el("article",{className:"source"},el("h3",{},c.title),el("p",{},c.description),refs(c.evidence))),list(draft.limitations)));
    items.push(el("details",{className:"model"},el("summary",{},"回答流程與表達方式"),el("ol",{},draft.answer_protocol.map(s=>el("li",{},s))),list(draft.voice.features)));
  }
  return section("思想與表達",items);
}
function querySection(){
  const question=el("input",{required:true,maxLength:1000,placeholder:"例如：什麼時候可以把新書上架？"});
  const result=el("div",{className:"query-result","aria-live":"polite"});
  const submit=el("button",{type:"submit"},"查來源");
  const form=el("form",{onSubmit:event=>{event.preventDefault();busy(submit,async()=>{
    const data=await api(`/api/jobs/${current.id}/query`,{question:question.value});
    result.replaceChildren(el("p",{className:"help"},data.notice));
    if(!data.results.length)result.append(el("p",{},"所選材料沒有找到相關片段。不能據此推定答案或個人許可。"));
    for(const unit of data.results)result.append(el("article",{className:"evidence"},el("h3",{},unit.id),el("p",{},unit.text),refs([unit.id])));
  });}},field("用問題回查材料",question),el("div",{className:"actions"},submit));
  const exportButton=button("下載能力包 ZIP",async()=>download(`/api/jobs/${current.id}/export`,"能力包-"+current.title+".zip"),true);
  exportButton.disabled=!current.draft||current.status==="STALE";
  return section("試問與匯出",el("p",{},"此處只檢索來源片段。框架推理需交由 Agent 使用能力包，另保存實際答卷。"),form,result,
    el("div",{className:"actions"},exportButton),el("p",{className:"help"},"包含 Skill、思想模型、原始材料、引用、版本雜湊與評估。匯出為候選包，安裝由使用者決定。"));
}
function evaluationSection(){
  const jobId=current.id,operationEpoch=navigationEpoch,sourceDigest=current.source_digest,draftVersion=current.draft?.version;
  const inputs={};
  for(const [key,label] of [["question","問題"],["answer","實際回答"],["answerer","回答者"],["reviewer","獨立評審者"],["reason","對照來源的判定理由"]])inputs[key]={label,node:el(key==="answer"||key==="reason"?"textarea":"input",{required:true,maxLength:20000})};
  const verdict=el("select",{},el("option",{value:"PASS"},"通過本題"),el("option",{value:"PARTIAL"},"部分通過"),el("option",{value:"FAIL"},"未通過"));
  const submit=el("button",{type:"submit"},"保存本題評估");submit.disabled=!current.draft||current.status==="STALE";
  const form=el("form",{className:"evaluation-form",onSubmit:event=>{event.preventDefault();busy(submit,async()=>{
    const entry=Object.fromEntries(Object.entries(inputs).map(([key,{node}])=>[key,node.value]));entry.verdict=verdict.value;entry.source_digest=sourceDigest;entry.draft_version=draftVersion;
    await api(`/api/jobs/${jobId}/evaluations`,entry);if(current.id===jobId&&navigationEpoch===operationEpoch)await refresh(jobId);notice("已保存答卷與評審；不會自動提高發布資格。");
  });}},Object.values(inputs).map(({label,node})=>field(label,node)),field("判定",verdict),el("div",{className:"actions"},submit));
  return section("問答驗證記錄",el("p",{},`已保存 ${current.evaluations.length} 題。回答者與評審者身份為自述，不能單憑分數證明專業資格。`),
    el("details",{},el("summary",{},"記錄一題實答與評審"),form),
    current.evaluations.map(e=>el("details",{className:"evaluation"},el("summary",{},e.verdict+" · "+e.question),el("p",{},e.answer),el("p",{},"評審："+e.reason),el("small",{},`候選版本 ${e.draft_version} · 回答 ${e.answerer} · 評審 ${e.reviewer}`))));
}
function renderWorkspace(){
  const status=el("span",{className:"status"+(current.status==="STALE"?" stale":"")},labels[current.status]);
  const intro=el("div",{className:"intro"},el("div",{className:"status-line"},status,el("small",{},kinds[current.kind])),el("h1",{},current.title),el("p",{},current.purpose));
  if(current.kind==="private_person")intro.append(el("p",{className:"quality-note"},"私密材料：只限已確認同意的用途，不自動搜尋、分享或上傳。"));
  const steps=el("div",{className:"steps"},el("span",{},"1 選材料"),el("span",{},"2 提煉框架"),el("span",{},"3 試問與匯出"));
  $("#workspace").replaceChildren(intro,steps,el("div",{className:"columns"},el("div",{},sourceSection(),querySection()),el("div",{},draftSection(),evaluationSection())));
  focusWorkspace();
}
(async()=>{
  try{
    jobs=await api("/api/jobs");
    const saved=localStorage.getItem("distiller-last-job");
    const selected=jobs.find(j=>j.id===saved)||jobs[0];
    if(selected)await refresh(selected.id);else{renderSidebar();showCreate();}
  }catch(error){$("#workspace").replaceChildren(el("h1",{},"本機工作暫時無法讀取"),el("p",{},error.message),button("重新讀取",async()=>location.reload()));notice(error.message,true);}
})();
