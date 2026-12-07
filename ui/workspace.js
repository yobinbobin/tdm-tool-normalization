"use strict";
const $ = id => document.getElementById(id);
let state = {imports: [], attempts: [], counts: {}};
let staged = null, busy = false;
const sourceNames = {ERP_1C:"1С / ERP", NX_CAM:"NX CAM", CAM_SHOP:"Таблицы технологов", PLM_XML:"PLM", VENDOR_CATALOG:"Каталог производителя"};
function el(tag, value) {const node=document.createElement(tag); if(value!==undefined) node.textContent=String(value); return node;}
function notice(message, error=false){$("notice").textContent=message;$("notice").hidden=false;$("notice").classList.toggle("error",error);}
function clearNotice(){$("notice").hidden=true;}
async function api(url, options={}){
  const res=await fetch(url,options); const data=await res.json();
  if(!res.ok) throw new Error(typeof data.detail==="string"?data.detail:"Не удалось выполнить операцию.");
  return data;
}
function table(container, headers, rows){
  container.replaceChildren();
  if(!rows.length){container.append(el("p","Нет данных."));return;}
  const t=el("table"),thead=el("thead"),tr=el("tr");
  for(const v of headers) tr.append(el("th",v));
  thead.append(tr);t.append(thead);const body=el("tbody");
  for(const row of rows){const line=el("tr");for(const v of row){const cell=el("td");cell.append(v instanceof Node?v:el("span",v??""));line.append(cell);}body.append(line);}
  t.append(body);container.append(t);
}
function showSample(container, info){
  container.replaceChildren();
  const width=Math.max(1,...info.rows.map(r=>r.length));
  const warnings=el("ul");for(const w of info.warnings) warnings.append(el("li",w));
  container.append(warnings);
  const wrapper=el("div");container.append(wrapper);
  table(wrapper,Array.from({length:width},(_,i)=>"Поле "+(i+1)),info.rows.map(r=>Array.from({length:width},(_,i)=>r[i]??"")));
}
function showPage(){
  const allowed=["overview","sources","import","history","normalize","matching","catalog"];
  const route=location.hash.slice(1);const page=allowed.includes(route)?route:"overview";
  document.querySelectorAll(".page").forEach(s=>s.hidden=s.id!==page);
  document.querySelectorAll("nav a").forEach(a=>{const on=a.getAttribute("href")==="#"+page;a.classList.toggle("active",on);if(on)a.setAttribute("aria-current","page");else a.removeAttribute("aria-current");});
}
function importRows(rows){return rows.map(r=>{const button=el("button","Просмотр");button.addEventListener("click",()=>viewImport(r.id));return [r.file_name,sourceNames[r.source]||r.source,r.scope,r.created_at,button];});}
function render(){
  for(const key of ["imports","originals","duplicates"]) $("count-"+key).textContent=state.counts[key]??"—";
  const heads=["Файл","Источник","Область","Дата UTC",""];
  table($("recent"),heads,importRows(state.imports.slice(0,5)));
  const query=$("filter").value.trim().toLowerCase();
  table($("source-table"),heads,importRows(state.imports.filter(r=>[r.file_name,r.source,sourceNames[r.source],r.scope].join(" ").toLowerCase().includes(query))));
  table($("history-table"),["Файл","Источник","Область","Результат","Дата UTC"],state.attempts.map(r=>[r.file_name,sourceNames[r.source]||r.source,r.scope,r.outcome==="accepted"?"Принят":"Точный повтор",r.created_at]));
}
async function refresh(){state=await api("/api/state");render();}
async function viewImport(id){
  try{const r=await api("/api/imports/"+id);location.hash="sources";$("source-detail").hidden=false;$("detail-title").textContent=r.file_name;$("detail-meta").textContent=(sourceNames[r.source]||r.source)+" · "+r.scope+" · SHA-256: "+r.sha256;$("download").href="/api/imports/"+id+"/original";showSample($("detail-preview"),r.preview);$("source-detail").scrollIntoView({block:"start"});}catch(e){notice(e.message,true);}
}
function setBusy(value){busy=value;$("preview-button").disabled=value;$("confirm").disabled=value;$("cancel").disabled=value;}
function resetPreview(){staged=null;$("preview-panel").hidden=true;}
function fileChanged(){resetPreview();const f=$("file").files[0];$("file-info").textContent=f?f.name+" · "+Math.ceil(f.size/1024)+" КиБ":"Файл не выбран";}
function currentData(){const f=$("file").files[0];if(!f) throw new Error("Выберите файл.");if(f.size>20*1024*1024) throw new Error("Файл превышает 20 МиБ.");return new FormData($("upload-form"));}
$("file").addEventListener("change",fileChanged);$("source").addEventListener("change",resetPreview);$("scope").addEventListener("input",resetPreview);
$("drop").addEventListener("dragover",e=>{e.preventDefault();$("drop").classList.add("drag");});
$("drop").addEventListener("dragleave",()=>$("drop").classList.remove("drag"));
$("drop").addEventListener("drop",e=>{e.preventDefault();$("drop").classList.remove("drag");if(e.dataTransfer.files.length){$("file").files=e.dataTransfer.files;fileChanged();}});
$("upload-form").addEventListener("submit",async e=>{
  e.preventDefault();if(busy)return;clearNotice();resetPreview();setBusy(true);
  try{const data=currentData();const r=await api("/api/preview",{method:"POST",headers:{"X-TDM-Local":"1"},body:data});
    // Если поля были изменены во время запроса, нельзя сохранить устаревший предпросмотр.
    const now=currentData();if(now.get("source")!==data.get("source")||now.get("scope")!==data.get("scope")||now.get("file")!==data.get("file") && (now.get("file").name!==data.get("file").name||now.get("file").size!==data.get("file").size||now.get("file").lastModified!==data.get("file").lastModified)) throw new Error("Параметры изменились. Повторите проверку.");
    staged=data;$("preview-panel").hidden=false;$("preview-meta").textContent=r.file_name+" · "+r.byte_count+" байт · SHA-256: "+r.sha256+(r.details.preview_sheet?" · Лист: "+r.details.preview_sheet:"");
    $("duplicate-message").textContent=r.duplicate_id?"Точный повтор в выбранной области. Новая запись загрузки не будет создана; попытка попадёт в историю.":"Точного совпадения файла в этой области нет. Совпадения отдельных строк ещё не проверяются.";
    showSample($("preview-table"),r);
  }catch(e){notice(e.message,true);}finally{setBusy(false);}
});
$("confirm").addEventListener("click",async()=>{
  if(!staged||busy)return;setBusy(true);clearNotice();
  try{const result=await api("/api/imports",{method:"POST",headers:{"X-TDM-Local":"1"},body:staged});resetPreview();$("file").value="";fileChanged();await refresh();notice(result.outcome==="duplicate"?"Повтор зафиксирован; оригинал и загрузка не продублированы.":"Оригинальный файл сохранён. Нормализация пока не запускалась.");location.hash="history";}catch(e){notice(e.message,true);}finally{setBusy(false);}
});
$("cancel").addEventListener("click",()=>{resetPreview();notice("Предпросмотр отменён. В базе ничего не изменено.");});
$("filter").addEventListener("input",render);window.addEventListener("hashchange",showPage);showPage();refresh().catch(e=>notice(e.message,true));
