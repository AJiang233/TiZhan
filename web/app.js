"use strict";
const $ = s => document.querySelector(s);
const all = s => [...document.querySelectorAll(s)];
const icons = {
  home: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  db: "M3 6a9 3.5 0 1 0 18 0a9 3.5 0 1 0-18 0 M3 6v12a9 3.5 0 0 0 18 0V6 M3 12a9 3.5 0 0 0 18 0",
  settings: "M3 7h5m5 0h8M3 17h9m5 0h4 M8 7a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0-5 0 M12 17a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0-5 0",
  search: "M18 10.5a7.5 7.5 0 1 1-15 0a7.5 7.5 0 1 1 15 0 M16 16l5 5",
  refresh: "M20 10a8.5 8.5 0 1 0-1 7 M20 4v6h-6",
  copy: "M9 9h12v12H9z M15 6V3H3v12h3"
};
all("[data-icon]").forEach(el => {
  el.innerHTML = '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="'+icons[el.dataset.icon]+'"/></svg>';
});
const kinds = {single:"单选题", multiple:"多选题", judgement:"判断题", completion:"填空题", unknown:"其他"};
const providers = {
  "OpenAI":"https://api.openai.com/v1", "DeepSeek":"https://api.deepseek.com",
  "Ollama · 本机":"http://127.0.0.1:11434/v1", "LM Studio · 本机":"http://127.0.0.1:1234/v1",
  "自定义兼容接口":""
};
const modes = {cache:"缓存优先",model:"每次调用模型",offline:"仅查缓存"};
const source = {model:"模型",cache:"缓存",error:"失败"};
const conf = $("#settingsForm").elements, entry = $("#entry").elements;
let settings, page = 1, toastTimer, version = 0;
function node(tag, text="", cls=""){
  const el=document.createElement(tag);
  el.textContent=text;
  el.className=cls;
  return el;
}
function notify(text, bad=false){
  clearTimeout(toastTimer);
  const el=$("#toast");
  el.textContent=text;
  el.className=bad?"bad":"";
  el.hidden=false;
  toastTimer=setTimeout(()=>el.hidden=true, 4000);
}
function fail(e){ notify(e.message,true); }
async function api(path, method="GET", body){
  let res;
  try {
    res=await fetch("/api/"+path,{method,headers:{"X-Local-UI":"1","Content-Type":"application/json"},body:JSON.stringify(body)});
  } catch {
    $("#state").textContent="服务未连接";
    $("#state").className="bad";
    throw Error("无法连接本地服务，请检查运行窗口和端口");
  }
  const data=await res.json().catch(()=>({msg:"请求失败，HTTP "+res.status}));
  if(!res.ok) throw Error(data.msg);
  return data;
}
for(const [key,name] of Object.entries(kinds)){
  const label=node("label",name), radio=node("input");
  radio.type="radio";radio.name="type";radio.value=key;radio.checked=radio.defaultChecked=key==="single";
  label.prepend(radio);
  $("#kinds").append(label);
  entry.type.add(new Option(name,key));
}
for(const [name,url] of Object.entries(providers)) $("#provider").add(new Option(name,url));
function toolInfo(tools=[]){
  return tools.map(t=>(t.name==="run_python"?"Python":"搜索")+(t.error?"（"+t.error+"）":"")).join("、");
}
function overview(data){
  settings=data.settings;
  $("#count").textContent=data.total;
  $("#addr").textContent=location.host;
  $("#state").textContent="服务运行中";
  $("#state").className="";
  $("#strategy").textContent=modes[settings.mode];
  $("#model").textContent=settings.model||"尚未设置";
  $("#search").textContent={off:"关闭",searxng:"SearXNG",brave:"Brave",tavily:"Tavily"}[settings.search];
  $("#python").textContent=settings.python?"已启用":"关闭";
  const history=$("#recent");
  history.replaceChildren();
  if(!data.recent.length) history.append(node("p","暂无请求，试答或接入 OCS 后将在这里显示。","empty"));
  for(const item of data.recent){
    const row=node("div","","request"), title=node("span",item.title);
    title.title=item.title;
    row.append(node("time",item.time),title,node("small",item.ms+" ms"),node("b",source[item.source]));
    if(item.msg||item.tools?.length) row.append(node("p",item.msg||toolInfo(item.tools)));
    history.append(row);
  }
}
function showOptions(){
  const s=conf.search.value;
  $("#searchKey").hidden=!["brave","tavily"].includes(s);
  $("#searx").hidden=s!=="searxng";
  conf.search_key.placeholder=settings.has_search_key&&s===settings.search?"已保存，留空保持不变":"填写搜索服务密钥";
  conf.key.placeholder=settings.has_key&&conf.base.value===settings.base?"已保存，留空保持不变":"本地模型可留空";
  $("#modeHelp").textContent={
    cache:"先查本地，未命中时调用模型并缓存答案。",
    model:"每次都请求模型，成功后覆盖已有答案，包括手动纠错记录。",
    offline:"仅使用本地记录，未命中时不调用模型或工具。"
  }[conf.mode.value];
  $("#portHelp").textContent=Number(conf.port.value)!==Number(location.port||80)?"修改端口后请重启服务，再复制新的 OCS 配置。":"";
}
function fillSettings(){
  for(const [k,v] of Object.entries(settings)){
    if(!conf[k])continue;
    if(k==="python")conf[k].checked=v;
    else conf[k].value=k==="extra"?JSON.stringify(v,null,2):v??"";
  }
  conf.key.value=conf.search_key.value="";
  $("#clearKey").checked=false;
  $("#provider").value=Object.values(providers).includes(settings.base)?settings.base:"";
  showOptions();
}
$("#provider").onchange=e=>{
  conf.base.value=e.target.value;
  conf.key.value="";
  conf.model.value="";
  showOptions();
  if(!conf.base.value)conf.base.focus();
};
conf.base.oninput=()=>{
  $("#provider").value=Object.values(providers).includes(conf.base.value)?conf.base.value:"";
  showOptions();
};
conf.search.onchange=()=>{conf.search_key.value="";showOptions();};
conf.mode.onchange=conf.port.oninput=showOptions;
$("#settingsForm").onsubmit=async e=>{
  e.preventDefault();
  try{
    const data=Object.fromEntries(new FormData(e.target));
    for(const k of ["port","timeout","max_tokens","temperature","top_p"])data[k]=data[k]===""?null:Number(data[k]);
    data.python=conf.python.checked;
    if($("#clearKey").checked)data.key="";
    else if(!data.key)delete data.key;
    if(!data.search_key||$("#searchKey").hidden)delete data.search_key;
    try{ data.extra=JSON.parse(data.extra.trim()||"{}"); } catch { throw Error("额外请求参数必须是有效 JSON"); }
    overview(await api("config","PUT",data));
    fillSettings();
    notify("设置已保存"+($("#portHelp").textContent?"，新端口重启后生效":""));
  }catch(err){fail(err);}
};
$("#copy").onclick=async()=>{
  try{
    const text=JSON.stringify(await api("ocs"),null,2);
    try{await navigator.clipboard.writeText(text);notify("已复制，请粘贴到 OCS 的题库配置中");}
    catch{$("#manual textarea").value=text;$("#manual").showModal();$("#manual textarea").select();}
  }catch(e){fail(e);}
};
$("#stop").onclick=async()=>{
  if(!confirm("确定停止本地题库服务？重启请双击启动题库.cmd。"))return;
  try{
    await api("stop","POST",{});
    $("#state").textContent="服务已停止";
    $("#state").className="bad";
    notify("已请求停止。请双击启动题库.cmd 重新运行。");
  }catch(e){fail(e);}
};
$("#example").onclick=()=>{
  const form=$("#test").elements;
  form.type.value="multiple";
  form.title.value="下列哪些数是质数？";
  form.options.value="A. 2\nB. 4\nC. 5\nD. 9";
  $("#result").hidden=true;
};
$("#test").onreset=()=>$("#result").hidden=true;
$("#test").onsubmit=async e=>{
  e.preventDefault();
  const out=$("#result"),button=$("#ask");
  button.disabled=true;out.hidden=false;out.className="";out.textContent="正在搜题…";
  try{
    const r=await api("test","POST",Object.fromEntries(new FormData(e.target)));
    out.textContent=source[r.source]+" · "+r.answer+(r.tools.length?"\n工具调用　"+toolInfo(r.tools):"");
  }catch(err){out.className="bad";out.textContent=err.message;}
  finally{button.disabled=false;api("config").then(overview).catch(fail);}
};
function edit(row){
  $("#editTitle").textContent=row?"修正答案":"新增题目";
  $("#entry").reset();
  if(row&&!kinds[row.type]&&![...entry.type.options].some(o=>o.value===row.type))entry.type.add(new Option(row.type,row.type));
  for(const k of ["type","title","options"]){
    entry[k].disabled=!!row;
    if(row)entry[k].value=row[k];
  }
  entry.answer.value=row?.answer||"";
  $("#edit").showModal();
}
$("#add").onclick=()=>edit();
all(".close").forEach(b=>b.onclick=()=>b.closest("dialog").close());
$("#entry").onsubmit=async e=>{
  e.preventDefault();
  try{
    const data={};
    for(const k of ["type","title","options","answer"])data[k]=entry[k].value;
    await api("cache","POST",data);
    $("#edit").close();notify("答案已保存");await refresh();
  }catch(err){
    let msg=$("#entry .bad");
    if(!msg){msg=node("output","","bad");$("#entry").append(msg);}
    msg.textContent=err.message;
  }
};
$("#edit").onclose=()=>$("#entry .bad")?.remove();
async function loadBank(){
  const id=++version;
  const r=await api("cache?page="+page+"&q="+encodeURIComponent($("#filter").value));
  if(id!==version)return;
  const last=Math.max(1,Math.ceil(r.total/15));
  if(page>last){page=last;return loadBank();}
  $("#summary").textContent="共 "+r.total+" 题 · 第 "+page+" / "+last+" 页";
  $("#prev").disabled=page<=1;$("#next").disabled=page>=last;
  const list=$("#list");
  list.replaceChildren();
  if(!r.items.length)list.append(node("p","暂无匹配的题目","empty"));
  for(const row of r.items){
    const item=node("div","","record"),footer=node("div","","row"),buttons=node("div");
    item.append(node("b","["+(kinds[row.type]||row.type)+"] "+row.title));
    if(row.options)item.append(node("p",row.options));
    item.append(node("div",row.answer,"answer"));
    const fix=node("button","修正答案","link"),del=node("button","删除","link del");
    fix.onclick=()=>edit(row);
    del.onclick=async()=>{
      if(!confirm("确定删除这条缓存？"))return;
      try{await api("cache/"+row.id,"DELETE");await refresh();}catch(e){fail(e);}
    };
    buttons.append(fix,del);
    footer.append(node("small",row.source+" · 命中 "+row.hits+" 次 · "+row.updated),buttons);
    item.append(footer);list.append(item);
  }
}
let timer;
$("#filter").oninput=()=>{clearTimeout(timer);timer=setTimeout(()=>{page=1;loadBank().catch(fail);},200);};
$("#prev").onclick=()=>{page--;loadBank().catch(fail);};
$("#next").onclick=()=>{page++;loadBank().catch(fail);};
async function refresh(){
  overview(await api("config"));
  if(!$("#bank").hidden)await loadBank();
}
async function navigate(){
  const view=["#settings","#bank"].includes(location.hash)?location.hash:"#home";
  all("main section").forEach(s=>s.hidden="#"+s.id!==view);
  all("nav a").forEach(a=>a.classList.toggle("active",a.hash===view));
  window.scrollTo(0,0);
  try{await refresh();if(view==="#settings")fillSettings();}catch(e){fail(e);}
}
all("[data-refresh]").forEach(b=>b.onclick=()=>refresh().catch(fail));
window.onhashchange=navigate;
navigate();
