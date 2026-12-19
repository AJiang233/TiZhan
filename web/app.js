"use strict";
const $ = s => document.querySelector(s);
const all = s => [...document.querySelectorAll(s)];
const icons = {
  costs:"M3 5a2 2 0 0 1 2-2h13v4M3 5v14a2 2 0 0 0 2 2h16V7H5a2 2 0 0 1-2-2M21 11h-5a3 3 0 0 0 0 6h5M16 14h.2",
  pulse:"M2 12h5l3-8 4 16 3-8h5",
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
  "Anthropic":"https://api.anthropic.com",
  "Ollama · 本机":"http://127.0.0.1:11434/v1", "LM Studio · 本机":"http://127.0.0.1:1234/v1",
  "自定义兼容接口":""
};
const modes = {cache:"缓存优先",model:"每次调用模型",offline:"仅查缓存"};
const source = {model:"模型",cache:"缓存",error:"失败"};
function resultLabel(item){
  if(item.match==="shuffle")return "乱序缓存";
  if(item.review==="confirmed")return "复核一致";
  if(item.review==="corrected")return "复核修正";
  return source[item.source];
}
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
  if(!settings.dashboard)$("#traces").replaceChildren();
  $("#count").textContent=data.total;
  $("#addr").textContent=location.host;
  $("#state").textContent=data.paused?"答题已暂停":"服务运行中";
  $("#state").className=data.paused?"bad":"";
  $("#pause").textContent=data.paused?"恢复服务":"暂停服务";
  $("#pause").dataset.action=data.paused?"resume":"pause";
  $("#upload").hidden=!settings.vision;
  if(!settings.vision)$("#photos").value="";
  $("#strategy").textContent=modes[settings.mode];
  $("#shuffleStatus").textContent=settings.mode==="model"?"不查缓存":settings.shuffle?"已启用":"关闭";
  $("#reviewStatus").textContent=settings.mode==="offline"?"仅查缓存":settings.review?(settings.review_model||"沿用初答模型"):"关闭";
  $("#model").textContent=settings.model||"尚未设置";
  $("#search").textContent={off:"关闭",deepseek:"DeepSeek",searxng:"SearXNG",brave:"Brave",tavily:"Tavily"}[settings.search];
  $("#python").textContent=settings.python?"已启用":"关闭";
  const history=$("#recent");
  history.replaceChildren();
  if(!data.recent.length) history.append(node("p","暂无请求，试答或接入 OCS 后将在这里显示。","empty"));
  for(const item of data.recent){
    const row=node("div","","request"), title=node("span",item.title);
    title.title=item.title;
    row.append(node("time",item.time),title);
    if(item.cost)row.append(node("small",costLabel(item.cost)));
    row.append(node("small",item.ms+" ms"),node("b",resultLabel(item)));
    if(item.msg||item.tools?.length) row.append(node("p",item.msg||toolInfo(item.tools)));
    history.append(row);
  }
}
function showOptions(){
  const s=conf.search.value;
  const official=/^https:\/\/api\.deepseek\.com(\/|$)/.test(conf.base.value);
  const deep=official||/deepseek/i.test(conf.model.value);
  const protocol=conf.protocol.value, claude=protocol==="anthropic";
  $("#reuseField").hidden=!(s==="deepseek"&&official);
  if($("#reuseField").hidden)conf.reuse_key.checked=false;
  $("#searchKey").hidden=!["brave","tavily","deepseek"].includes(s)||conf.reuse_key.checked;
  $("#countField").hidden=s==="off";
  $("#pythonSettings").hidden=!conf.python.checked;
  $("#visionSettings").hidden=!conf.vision.checked;
  $("#reviewSettings").hidden=!conf.review.checked;
  $("#budgetField").hidden=!claude||deep||conf.thinking.value!=="enabled";
  $("#summaryField").hidden=deep||protocol==="chat";
  $("#verbosityField").hidden=deep||claude;
  for(const k of ["presence_penalty","frequency_penalty"])conf[k].parentElement.hidden=protocol!=="chat";
  const old=conf.effort.value||"auto";
  const efforts=deep?["low","high","max"]:claude?["low","medium","high","xhigh","max"]:["minimal","low","medium","high","xhigh","max"];
  const labels={minimal:"极低",low:"低",medium:"中",high:"高",xhigh:"超高",max:"最大"};
  conf.effort.replaceChildren(new Option("默认强度","auto"),...efforts.map(v=>new Option(labels[v]+" · "+v,v)));
  conf.effort.value=efforts.includes(old)?old:"auto";
  conf.effort.disabled=conf.thinking.value!=="enabled"||(!$("#budgetField").hidden&&!!conf.budget.value);
  $("#endpointHelp").textContent="请求路径 "+({chat:"/chat/completions",responses:"/responses",anthropic:official?"/anthropic/v1/messages":"/v1/messages"}[protocol])+"，切换地址需重新输入密钥。";
  $("#thinkingHelp").textContent=deep?"DeepSeek 默认开启思考。开启时省略温度和惩罚，Flash 的 Top P 最低为 0.95。":claude?"Claude 默认使用自适应思考。旧模型可填写手动预算代替强度，部分新模型不允许关闭思考。":"GPT 使用 reasoning_effort 或 reasoning.effort。部分模型不支持关闭思考或某些强度，遇到 400 请选模型默认。推理模式下省略不兼容的采样参数。";
  const models=deep?["deepseek-flash","deepseek-v4-pro"]:claude?["claude-sonnet-4-6","claude-opus-4-6"]:["gpt-5.4","gpt-5-mini","gpt-4.1"];
  $("#modelList").replaceChildren(...models.map(n=>new Option(n,n)));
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
    if(conf[k].type==="checkbox")conf[k].checked=v;
    else conf[k].value=k==="extra"?JSON.stringify(v,null,2):v??"";
  }
  conf.key.value=conf.search_key.value="";
  $("#clearKey").checked=false;
  $("#provider").value=Object.values(providers).includes(settings.base)?settings.base:"";
  showOptions();
  if([...conf.effort.options].some(o=>o.value===settings.effort))conf.effort.value=settings.effort;
}
$("#provider").onchange=e=>{
  conf.base.value=e.target.value;
  conf.key.value="";
  conf.protocol.value=e.target.value.includes("anthropic.com")?"anthropic":"chat";
  conf.model.value=e.target.value.includes("deepseek.com")?"deepseek-flash":"";
  conf.vision_model.value="";
  conf.review_model.value="";
  conf.thinking.value=conf.verbosity.value=conf.effort.value="auto";
  conf.summary.checked=false;
  conf.budget.value="";
  showOptions();
  if(!conf.base.value)conf.base.focus();
};
conf.base.oninput=()=>{
  $("#provider").value=Object.values(providers).includes(conf.base.value)?conf.base.value:"";
  showOptions();
};
conf.search.onchange=()=>{conf.search_key.value="";showOptions();};
conf.mode.onchange=conf.port.oninput=showOptions;
for(const k of ["python","vision","review","protocol","thinking","reuse_key","model","budget"])conf[k].oninput=showOptions;
$("#basicLibs").onclick=()=>conf.libraries.value="math, cmath, statistics, decimal, fractions, itertools";
$("#scienceLibs").onclick=()=>conf.libraries.value="math, statistics, numpy, scipy";
$("#exports").parentElement.ontoggle=async e=>{
  if(!e.target.open||$("#exports").children.length)return;
  try{
    for(const [name,list] of Object.entries(await api("libraries"))){
      $("#exports").append(node("b",name),node("p",list));
    }
  }catch(err){fail(err);}
};
$("#settingsForm").onsubmit=async e=>{
  e.preventDefault();
  try{
    const data=Object.fromEntries(new FormData(e.target));
    for(const k of ["port","timeout","max_tokens","temperature","top_p","frequency_penalty","presence_penalty","budget","search_count"])data[k]=data[k]===""?null:Number(data[k]);
    for(const k of ["python","vision","review","shuffle","dashboard","summary","reuse_key"])data[k]=conf[k].checked;
    if(conf.effort.disabled)data.effort="auto";
    if($("#budgetField").hidden)data.budget=null;
    if($("#summaryField").hidden)data.summary=false;
    if($("#verbosityField").hidden)data.verbosity="auto";
    if($("#clearKey").checked)data.key="";
    else if(!data.key)delete data.key;
    if(!data.search_key||$("#searchKey").hidden)delete data.search_key;
    try{ data.extra=JSON.parse(data.extra.trim()||"{}"); } catch { throw Error("额外请求参数必须是有效 JSON"); }
    const changeImages=data.vision!==settings.vision;
    overview(await api("config","PUT",data));
    fillSettings();
    notify("设置已保存"+($("#portHelp").textContent?"，新端口重启后生效":"")+(changeImages?"，请重新复制 OCS 配置":""));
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
    const data=Object.fromEntries(new FormData(e.target));
    const files=[...$("#photos").files];
    if(files.length>8||files.some(f=>f.size>4*1024*1024)||files.reduce((n,f)=>n+f.size,0)>8.9*1024*1024)throw Error("图片数量或体积超限");
    data.images=await Promise.all(files.map(f=>new Promise((resolve,reject)=>{
      const reader=new FileReader();
      reader.onload=()=>resolve(reader.result);
      reader.onerror=()=>reject(Error("图片读取失败"));
      reader.readAsDataURL(f);
    })));
    const r=await api("test","POST",data);
    out.textContent=resultLabel(r)+" · "+r.answer+(r.tools.length?"\n工具调用　"+toolInfo(r.tools):"");
  }catch(err){out.className="bad";out.textContent=err.message;}
  finally{button.disabled=false;api("config").then(overview).catch(fail);}
};
function edit(row){
  $("#entry").dataset.id=row?.id||"";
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
    const id=e.target.dataset.id;
    await api(id?"cache/"+id:"cache",id?"PATCH":"POST",data);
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
    item.append(node("b","["+(kinds[row.type]||row.type)+"] "+row.title+(row.image_id?" · 图片 "+row.image_id:"")));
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
  if(!$("#dashboard").hidden)await loadDashboard();
  if(!$("#costs").hidden)await loadCosts();
}
async function navigate(){
  const view=["#settings","#bank","#dashboard","#costs"].includes(location.hash)?location.hash:"#home";
  all("main section").forEach(s=>s.hidden="#"+s.id!==view);
  all("nav a").forEach(a=>a.classList.toggle("active",a.hash===view));
  window.scrollTo(0,0);
  try{await refresh();if(view==="#settings")fillSettings();}catch(e){fail(e);}
}
all("[data-refresh]").forEach(b=>b.onclick=()=>refresh().catch(fail));
$("#pause").onclick=async()=>{
  try{await api($("#pause").dataset.action,"POST",{});await refresh();}catch(e){fail(e);}
};
$("#restart").onclick=async()=>{
  if(!confirm("按已保存设置重启服务？未保存的修改将丢失。"))return;
  try{
    const res=await api("restart","POST",{});
    notify("正在重启…");
    setTimeout(()=>location.assign("http://127.0.0.1:"+res.port+"/?restart="+Date.now()+"#settings"),1600);
  }catch(e){fail(e);}
};
let logVersion=0;
function block(title,content,open=false){
  const details=node("details");
  details.open=open;
  details.append(node("summary",title),node("pre",content));
  return details;
}
function traceCard(item){
  const card=node("article","","card trace"), head=node("div","","row");
  card.id="trace-"+item.id;
  card.dataset.stage=stage(item);
  const status=item.source==="pending"?"处理中":resultLabel(item)+" · "+item.ms+" ms";
  head.append(node("small",item.time+"  ·  "+item.protocol+"  ·  "+(item.model||"无模型")),node("b",status));
  card.append(head,node("h2",item.title));
  if(item.cost)card.append(node("p","预估费用 "+costLabel(item.cost)));
  if(item.images)card.append(node("small","附图 "+item.images+" 张"));
  if(item.options.length)card.append(block("题目选项",item.options.join("\n")));
  for(const e of item.events){
    const line=node("div","","event");
    if(e.kind==="model"||e.kind==="review"){
      const phase=e.kind==="review"?"二次复核":"初答 · 第 "+e.turn+" 轮";
      line.append(node("b",phase+" · "+e.model+" · "+e.ms+" ms"));
      if(e.reasoning)line.append(block("提供商返回的思考内容或摘要",e.reasoning));
      else line.append(node("p","本轮没有单独返回推理内容。"));
      if(e.output)line.append(block("模型原始输出",e.output,true));
      if(e.usage!=="{}")line.append(block("用量与结束状态",e.usage+"\n"+e.finish));
    }else{
      const duration=e.kind==="calling"?(item.error?"未完成":"调用中"):e.ms+" ms";
      line.append(node("b",e.name+" · "+e.provider+" · "+duration),block("调用参数",e.arguments));
      if(e.kind==="tool")line.append(block("工具返回",e.result));
    }
    card.append(line);
  }
  if(item.error||item.answer)card.append(node("output",item.error||"返回答案　"+item.answer,item.error?"bad":""));
  return card;
}
function stage(item){return [item.source,item.events.length,item.events.at(-1)?.kind].join("-");}
async function loadDashboard(){
  const v=++logVersion;
  const {enabled,items}=await api("dashboard");
  if(v!==logVersion||$("#dashboard").hidden)return;
  $("#captureState").textContent=enabled?"正在记录":"记录已关闭";
  $("#capture").textContent=enabled?"关闭并清空":"开启记录";
  $("#capture").dataset.active=String(enabled);
  $("#clearLogs").disabled=!items.length;
  const container=$("#traces");
  const cards=items.map(item=>{
    const prev=$("#trace-"+item.id);
    return prev?.dataset.stage===stage(item)?prev:traceCard(item);
  });
  if(!cards.length)cards.push(node("p",enabled?"等待下一道题…":"开启后可查看新的请求。","empty"));
  if(cards.length!==container.children.length||cards.some((c,i)=>c!==container.children[i]))container.replaceChildren(...cards);
}
$("#capture").onclick=async()=>{
  const active=$("#capture").dataset.active==="true";
  if(active&&!confirm("关闭记录并清空详细看板？"))return;
  try{overview(await api("config","PUT",{dashboard:!active}));await loadDashboard();}catch(e){fail(e);}
};
$("#clearLogs").onclick=async()=>{
  if(!confirm("清空详细记录？题库缓存不受影响。"))return;
  try{await api("dashboard","DELETE");await loadDashboard();}catch(e){fail(e);}
};
function money(units, digits=6){
  const yuan=units/1e8;
  return "¥"+(yuan && yuan<10**-digits ? yuan.toFixed(8) : yuan.toFixed(digits));
}
function costLabel(item){
  if(!item.partial)return money(item.fee);
  return item.fee?"已知 "+money(item.fee):"费用未知";
}
function costLine(p){
  const line=node("div","","costLine");
  const desc=node("div");
  if(p.kind==="search"){
    desc.append(node("b","联网搜索 · "+p.provider),node("p",p.success?"已返回结果":"无结果或调用失败"));
  }else{
    const label=(p.kind==="review"?"复核":"初答")+" · "+p.model;
    desc.append(node("b",label+(p.fee===null?"":p.peak?" · 高峰":" · 闲时")));
    if(p.out!==undefined){
      desc.append(node("p","输入 "+(p.hit+p.miss)+(p.assumed?"（按未命中估算）":"（命中 "+p.hit+"）")+
        " · 输出 "+p.out+(p.thinking==null?"（思考未单列）":"（含思考 "+p.thinking+"）")+" Token"));
      if(p.fee!==null)desc.append(node("p","输入 "+money(p.input_fee)+
        (p.thinking==null?"":" · 思考 "+money(p.thinking_fee))+" · "+
        (p.thinking==null?"输出 ":"其他输出 ")+money(p.fee-p.input_fee-p.thinking_fee)));
    }else desc.append(node("p","未取得有效用量"));
  }
  line.append(desc,node("b",p.fee===null?"未计价":money(p.fee)));
  return line;
}
function billRow(item){
  const row=node("details","","bill"),head=node("summary");
  row.id="bill-"+item.id;
  const title=node("span",item.title||(item.source==="error"?"未入库的请求":"题目已删除"));
  title.title=title.textContent;
  const tags=node("span","","tags");
  tags.append(node("small",source[item.source]));
  if(item.parts.some(p=>p.kind==="search"))tags.append(node("small","联网","webTag"));
  if(item.parts.some(p=>p.kind==="review"))tags.append(node("small","复核"));
  head.append(node("time",item.stamp.slice(5)),title,tags,node("b",costLabel(item)));
  row.append(head);
  const info=node("div","","costInfo");
  if(item.title)info.append(node("b",item.title));
  if(item.source==="cache")info.append(node("p","本地命中，未调用模型。"+
    (item.saved===null?"缺少同题参考价。":"按最近一次模型费用估算节省 "+money(item.saved,8))));
  for(const part of item.parts)info.append(costLine(part));
  if(item.partial)info.append(node("p","请求失败或存在未计价项目，仅合计已知费用。"));
  info.append(node("p","本题合计　"+(item.partial&&!item.fee?"未知":money(item.fee,8))));
  row.append(info);
  return row;
}
function costCharts(t,week){
  const bar=$("#costBar"),mix=$("#mix");
  bar.replaceChildren();mix.replaceChildren();
  const values=[t.input_fee,t.thinking_fee,t.fee-t.input_fee-t.thinking_fee-t.search_fee,t.search_fee];
  ["模型输入","思考","其他输出","联网搜索"].forEach((name,i)=>{
    const pct=t.fee?values[i]/t.fee*100:0;
    const part=node("span","","tone"+i),line=node("div");
    part.style.width=pct+"%";bar.append(part);
    line.append(node("i","","tone"+i),node("span",name),node("b",money(values[i])),node("small",pct.toFixed(1)+"%"));
    mix.append(line);
  });
  const max=Math.max(1,...week.map(d=>d.fee));
  $("#week").replaceChildren(...week.map(d=>{
    const col=node("div"),track=node("div"),fill=node("span");
    const value=d.fee?money(d.fee,4).slice(1):"0";
    fill.style.height=d.fee?Math.max(3,d.fee/max*100)+"%":"0";
    track.append(fill);col.title=d.date+"  "+money(d.fee,8);
    col.append(node("small",value),track,node("small",d.date.slice(5).replace("-","/")));
    return col;
  }));
}
let costPage=1,costVersion=0,previousCosts="";
async function loadCosts(){
  const id=++costVersion,period=$("#period");
  const data=await api("costs?days="+period.value+"&page="+costPage);
  if(id!==costVersion||$("#costs").hidden)return;
  const key=period.value+"/"+costPage+JSON.stringify(data);
  if(previousCosts===key)return;
  const {totals:t,items,week,write_errors}=data;
  const pages=Math.max(1,Math.ceil(t.requests/15));
  if(costPage>pages){costPage=pages;return loadCosts();}
  const n=t.requests-t.errors,avg=n?t.fee/n:0;
  const range=period.selectedOptions[0].text;
  $("#periodLabel").textContent=period.value==="1"?"本期费用":range+"费用";
  $("#periodFee").textContent=money(t.fee);
  $("#requests").textContent=n+" 题 · 本地命中 "+t.hits+" 次"+(t.errors?" · 失败 "+t.errors+" 次":"");
  $("#todayFee").textContent=money(t.today);
  $("#tariff").textContent=data.today+(data.peak?" · 高峰时段":" · 空闲时段");
  $("#averageFee").textContent=n&&!t.partial?money(avg):"—";
  $("#perK").textContent=n&&!t.partial?"每千题约 "+money(avg*1000,2):t.partial?"费用不完整":"暂无成功请求";
  $("#savedFee").textContent=t.hits&&!t.matched?"—":money(t.saved);
  $("#savedCount").textContent=t.hits?t.matched+" / "+t.hits+" 次命中有参考价":"暂无本地缓存命中";
  $("#mixRange").textContent=range;
  const warn=$("#costWarning");
  warn.hidden=!t.partial&&!write_errors;
  warn.textContent=(t.partial?t.partial+" 条请求失败或未完整计价，汇总仅含已知费用。":"")+
    (write_errors?"本次运行有 "+write_errors+" 条费用未能写入，请检查本地存储。":"");
  costCharts(t,week);
  $("#billCount").textContent="共 "+t.requests+" 条 · 点击展开";
  $("#billPage").textContent="第 "+costPage+" / "+pages+" 页";
  $("#olderPrev").disabled=costPage<=1;$("#olderNext").disabled=costPage>=pages;
  const list=$("#bills");
  const cards=items.map(item=>{
    const row=billRow(item);
    row.open=!!$("#bill-"+item.id)?.open;
    return row;
  });
  if(!cards.length)cards.push(node("p","这个时段还没有请求。搜题后会自动更新。","empty"));
  list.replaceChildren(...cards);
  previousCosts=key;
}
$("#period").onchange=()=>{costPage=1;loadCosts().catch(fail);};
$("#olderPrev").onclick=()=>{costPage--;loadCosts().catch(fail);};
$("#olderNext").onclick=()=>{costPage++;loadCosts().catch(fail);};
setInterval(()=>{
  if(!document.hidden&&!$("#costs").hidden)loadCosts().catch(fail);
  if(!document.hidden&&!$("#dashboard").hidden&&$("#capture").dataset.active==="true")loadDashboard().catch(fail);
},3500);
window.onhashchange=navigate;
navigate();
