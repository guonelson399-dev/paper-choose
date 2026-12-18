"use strict";
const $ = id => document.getElementById(id);
const el = (name, text, cls) => {
  const e = document.createElement(name);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
};
const slots = Array.from(document.querySelectorAll(".slot"));
const labels = ["原稿", "717 改写稿"];
const categories = {
  grammar:"语法", meaning:"原意", number:"数值或单位", logic:"逻辑", omission:"遗漏",
  term:"术语", attribution:"归属", citation:"引用", reference:"指代", strength:"论断强度",
  capitalization:"大小写", name_form:"专名", hyphen:"连字符", citation_form:"引文形式",
  technical:"技术修正", question:"待核"
};
const format = n => n.toLocaleString("zh-CN");
let token = location.hash.slice(1);
try {
  if (token) sessionStorage.setItem("paper.session", token);
  else token = sessionStorage.getItem("paper.session") || "";
} catch {}
if (location.hash) history.replaceState(null, "", "/");
let documents = [null,null], pasteAt = 0, plan = null, current = 0, picked = new Set();
let busy = false, syncTimer = 0, nextPlan = "", resumeAvailable = false;
function notice(s="",bad=false) {
  $("notice").textContent = s;
  $("notice").classList.toggle("error",bad);
}
async function api(path, data={}) {
  let r;
  try {
    r = await fetch("/"+path, {method:"POST",headers:{"Content-Type":"application/json","X-Paper-Session":token},
      cache:"no-store",credentials:"omit",body:JSON.stringify(data)});
  } catch {
    throw Error("本机程序已关闭，请重新打开 Paper Choose。");
  }
  let v;
  try { v=await r.json(); } catch { throw Error("未收到完整结果，请重新打开 Paper Choose。"); }
  if (!r.ok) throw Error(v.error||"操作未完成。");
  return v;
}
function button(title, callback, primary=false) {
  const elBtn=el("button",title,primary?"primary":"");
  elBtn.onclick=callback;
  return elBtn;
}
function dialog(title, contents, actions=[]) {
  $("infoTitle").textContent=title;
  $("infoBody").replaceChildren(...contents);
  $("infoButtons").replaceChildren(...actions);
  if (!$("info").open) $("info").showModal();
}
function closeInfo() { $("info").close(); }
document.querySelectorAll(".dismiss").forEach(btn=>btn.onclick=()=>btn.closest("dialog").close());
$("working").oncancel=e=>e.preventDefault();
async function task(label,action) {
  if (busy) return;
  busy=true;
  notice();
  const progress=setTimeout(()=>{
    $("phase").textContent=label;
    $("working").showModal();
  },260);
  const began=Date.now();
  const clock=setInterval(()=>{
    if($("working").open)$("phase").textContent=label+"  "+Math.floor((Date.now()-began)/1000)+" 秒";
  },1000);
  try {
    await action();
  } catch (e) {
    if ($("info").open) closeInfo();
    if ($("pasteBox").open) $("pasteBox").close();
    notice(e.message,true);
  } finally {
    clearTimeout(progress);
    clearInterval(clock);
    if ($("working").open) $("working").close();
    busy=false;
  }
}
function showHome() {
  $("home").hidden=false;
  $("review").hidden=$("handoffRow").hidden=true;
  $("drawer").hidden=true;
  $("drawerBtn").setAttribute("aria-expanded","false");
  clearInterval(syncTimer);
  $("slots").classList.toggle("populated",documents.some(Boolean));
  document.title="Paper Choose";
  slots.forEach((box,i)=>{
    const d=documents[i];
    box.querySelector(".pick").hidden=!!d;
    box.querySelector(".loaded").hidden=!d;
    box.querySelector(".remove").hidden=!d;
    box.querySelector(".filename").textContent=d?d.info.name:"";
    box.querySelector(".count").textContent=d?format(d.info.count)+" 字符 · "+format(d.info.words)+" 词"+(d.info.word?" · Word 纯文本":""):"";
    box.querySelector(".excerpt").textContent=d?d.info.sample:"";
  });
  const full=documents.every(Boolean);
  const same=full && documents[0].info.hash===documents[1].info.hash;
  $("start").disabled=!full||same;
  $("swapBtn").disabled=!documents.some(Boolean);
  $("types").textContent=documents.some(f=>f?.info.word)?"Word 仅复核正文纯文本，导出为 MD 或 TXT":"MD、TXT 或 DOCX";
  if (same) notice("两份文件相同，请检查 717 返回稿。",true);
  else if(full) checkPair();
  updateHomeActions();
}
function checkPair(){
  const [a,b]=documents.map(d=>d.info);
  const id=name=>name.match(/(?:paper|case)[\s_\-.]*([a-z]|\d{1,3})(?![a-z0-9])/i)?.[1]?.toLowerCase();
  const version=name=>name.match(/(?:^|[^a-z0-9])v(\d{1,3}(?:[._-]\d{1,2}){1,2})(?!\d)/i)?.[1].replace(/[-_]/g,".");
  const differs=f=>f(a.name)&&f(b.name)&&f(a.name)!==f(b.name);
  if(differs(id)||differs(version))return notice("两份文件的稿号或版本不同，请核对后再复核。",true);
  if(Math.max(a.count,b.count)>2*Math.min(a.count,b.count))return notice("两稿篇幅相差较大，请核对是否包含相同的章节。",true);
  if(/717|改写|rewrit|paraphras/i.test(a.name)&&!/717|改写|rewrit|paraphras/i.test(b.name))
    notice("左侧文件名像改写稿，请核对顺序。",true);
}
function updateHomeActions() {
  $("resume")?.remove();
  $("start").hidden=!!(plan&&resumeAvailable);
  if (!plan || !resumeAvailable) return;
  const b=button("返回清单",()=>showReview(),true);
  b.id="resume";
  $("types").after(b);
}
function changed() {
  try {sessionStorage.removeItem("pc.selection");} catch {}
  resumeAvailable=false;
  plan=null;
  picked.clear();
  current=0;
  nextPlan="";
  clearInterval(syncTimer);
  notice();
  showHome();
}
function pack(f) {
  return new Promise((resolve,reject)=>{
    if (f.size>12*1024*1024) {reject(Error("每份文件最多 12 MB。"));return;}
    const reader=new FileReader();
    reader.onerror=()=>reject(Error("文件读取失败，请重新选择。"));
    reader.onload=()=>resolve({name:f.name,data:String(reader.result).split(",")[1]||""});
    reader.readAsDataURL(f);
  });
}
async function ingest(files,destination) {
  const list=Array.from(files);
  if (list.length===0) return;
  if (list.length>2) return notice("每次复核一对稿件，请选一份原稿和一份 717 改写稿。",true);
  const entries=[];
  await task("读取稿件…",async()=>{
    for(const f of list){
      const file=await pack(f), info=await api("inspect",{file});
      entries.push({file,info});
    }
    let check=false;
    const next=[...documents];
    if(entries.length===2){
      const score=name=> /717|改写|改後|改后|rewrit|paraphras/i.test(name)? 1 :
        /原稿|原文|original|source/i.test(name)? -1 : 0;
      const [a,b]=entries.map(e=>score(e.info.name));
      if(a>b) entries.reverse();
      check=(a===b);
      next.splice(0,2,...entries);
    } else {
      const index=destination??(documents[0]&&!documents[1]?1:0);
      next[index]=entries[0];
    }
    if (plan) await api("reset");
    documents=next;
    changed();
    if (check&&!$("notice").textContent) notice("请核对两稿顺序，点中间的按钮可以交换。");
  });
}
$("both").onclick=()=>$("files").click();
$("files").onchange=e=>{ingest(e.target.files);e.target.value="";};
slots.forEach((box,i)=>{
  const one=box.querySelector(".single");
  box.querySelector(".pick").onclick=box.querySelector(".loaded").onclick=()=>one.click();
  one.onchange=e=>{ingest(e.target.files,i);e.target.value="";};
  box.querySelector(".remove").onclick=()=>task("移除稿件…",async()=>{
    if(plan) await api("reset");
    documents[i]=null;changed();
  });
  box.querySelector(".paste").onclick=()=>{
    pasteAt=i;
    $("pasteTitle").textContent="粘贴"+labels[i];
    $("text").value="";
    $("confirmPaste").disabled=true;
    $("pasteBox").showModal();$("text").focus();
  };
});
$("text").oninput=()=>$("confirmPaste").disabled=!$("text").value.trim();
$("confirmPaste").onclick=()=>{
  const txt=$("text").value;
  if(!txt.trim()) return;
  $("pasteBox").close();
  ingest([new File([txt],pasteAt?"717.txt":"原稿.txt",{type:"text/plain"})],pasteAt);
};
$("pasteBox").onclose=()=>$("text").value="";
$("swapBtn").onclick=()=>task("交换稿件…",async()=>{
  if(plan) await api("reset");
  documents.reverse();changed();
});
function dragReset() {slots.forEach(el=>el.classList.remove("drag"));}
document.addEventListener("dragover",e=>{
  if(!e.dataTransfer.types.includes("Files"))return;
  e.preventDefault(); dragReset();
  if ($("home").hidden || busy || document.querySelector("dialog[open]")) return;
  const target=e.target.closest(".slot");
  (target&&e.dataTransfer.items.length<=1?[target]:slots).forEach(s=>s.classList.add("drag"));
});
document.addEventListener("dragleave",e=>{if(!e.relatedTarget) dragReset();});
document.addEventListener("drop",e=>{
  if(!e.dataTransfer.types.includes("Files"))return;
  e.preventDefault();dragReset();
  if ($("home").hidden || busy || document.querySelector("dialog[open]")) return;
  const node=e.target.closest(".slot");
  ingest(e.dataTransfer.files,node?Number(node.dataset.which):undefined);
});
$("start").onclick=()=>task("正在核对两稿和英文语法…",async()=>{
  if (!documents.every(Boolean)) return;
  const [a,b]=documents;
  const result=await api("review",{source:a.file,draft:b.file,hashes:[a.info.hash,b.info.hash]});
  install(result);
});
$("back").onclick=()=>{notice();showHome();};
function install(result,restore=false){
  plan=result;resumeAvailable=true;current=0;picked=new Set();nextPlan="";
  if(restore){
    try{
      const last=JSON.parse(sessionStorage.getItem("pc.selection")||"null");
      if(last?.key===plan.key && Array.isArray(last.selected)){
        const valid=new Set(plan.rows.filter(r=>!isQ(r)).map(r=>r.id));
        if(last.selected.every(id=>valid.has(id)))picked=new Set(last.selected);
        if(Number.isInteger(last.at)&&last.at>=0&&last.at<plan.rows.length)current=last.at;
      }
    }catch{}
  }
  $("search").value=""; $("filter").value="any";
  showReview();
}
function showReview(){
  $("home").hidden=true;
  $("review").hidden=false;
  const local=plan.type==="local-screen";
  $("sourceMode").textContent=(local?"本机初核":plan.reviewer+" 复核")+" · "+plan.engine;
  $("handoffRow").hidden=!local;
  $("handoff").textContent=plan.shared?"查看 Codex 复核任务":"交给当前 Codex 复核";
  $("sync").hidden=!plan.shared;
  $("sync").textContent="读取复核清单";
  notice();render();
  if(local&&plan.shared) startWatch();
  document.title="复核 · Paper Choose";
  window.scrollTo(0,0);
}
function isQ(r){return r.kind==="Q";}
function filtered() {
  const q=$("search").value.toLocaleLowerCase().trim(), mode=$("filter").value;
  return plan.rows.map((r,i)=>[r,i]).filter(([r])=>
    (mode==="any"||mode===r.kind||mode===r.category||mode==="chosen"&&picked.has(r.id)||
      mode==="open"&&!picked.has(r.id)&&!isQ(r))&&(!q||[r.id,r.reason,r.evidence.text,categories[r.category],
      ...r.edits.flatMap(p=>[p.old,p.new])].join(" ").toLocaleLowerCase().includes(q)));
}
function showRows(){
  const list=filtered();
  $("found").textContent="共 "+list.length+" 项";
  const frag=document.createDocumentFragment();
  for(const [r,i] of list){
    const row=button("",()=>{current=i;drawer(false);render();$("drawerBtn").focus();});
    row.className="entry"+(i===current?" current":"");
    const chosen=picked.has(r.id);
    row.append(el("span",r.id+" · "+categories[r.category]+(chosen?"  ✓":""),"muted"+(chosen?" on":"")),
      el("span",r.edits[0].old||r.edits[0].new||r.reason));
    frag.append(row);
  }
  $("rows").replaceChildren(frag);
}
function drawer(open) {
  $("drawer").hidden=!open;
  $("drawerBtn").setAttribute("aria-expanded",String(open));
  if(open){showRows();$("search").focus();$("rows").querySelector(".current")?.scrollIntoView({block:"nearest"});}
}
function related(block,content,start,row){
  if(isQ(row)||!picked.size){block.append(content);return;}
  // Python offsets count Unicode code points. Array.from preserves supplementary letters.
  const chars=Array.from(content),end=start+chars.length;
  const other=plan.rows.filter(r=>r.id!==row.id&&picked.has(r.id)).flatMap(r=>r.edits)
    .filter(p=>p.start>=start&&p.end<=end&&p.start<end).sort((a,b)=>a.start-b.start);
  let cursor=0;
  for(const p of other){
    const a=p.start-start,b=p.end-start;
    if(a<cursor||chars.slice(a,b).join("")!==p.old)continue;
    block.append(chars.slice(cursor,a).join(""),el("span",p.new,"applied"));
    cursor=b;
  }
  block.append(chars.slice(cursor).join(""));
}
$("drawerBtn").onclick=()=>drawer($("drawer").hidden);
$("search").oninput=$("filter").onchange=showRows;
document.addEventListener("click",e=>{
  if(!$("drawer").hidden&&!e.target.closest("#drawer,#drawerBtn")) drawer(false);
});
function render(){
  const rs=plan.rows,row=rs[current], counts=k=>rs.filter(r=>r.kind===k).length;
  try {sessionStorage.setItem("pc.selection",JSON.stringify({key:plan.key,selected:[...picked],at:current}));}catch{}
  $("numbers").textContent="P1 "+counts("P1")+"   P2 "+counts("P2")+"   "+
    (plan.type==="plan"?"Q ":"待核 ")+counts("Q")+
    (plan.unpaired.length?"   未配对 "+plan.unpaired.length:"");
  for(const [id,kinds] of [["all1",["P1"]],["all2",["P2"]],["all",["P1","P2"]]]){
    const included=rs.filter(r=>kinds.includes(r.kind));
    const disabled=kinds.some(k=>!counts(k));
    $(id).disabled=disabled;
    $(id).setAttribute("aria-pressed",String(!disabled&&included.length===picked.size&&included.every(r=>picked.has(r.id))));
  }
  $("clear").disabled=$("save").disabled=picked.size===0;
  $("save").textContent=picked.size?"导出所选 ("+picked.size+")":"导出所选";
  $("drawerBtn").disabled=!rs.length;
  $("comparison").hidden=$("controls").hidden=$("reason").hidden=!row;
  $("empty").hidden=!!row;
  if (!row) {
    $("empty").textContent=plan.unpaired.length||plan.contrast.length?
       "暂无可直接采用的修改。点上方检查范围，查看全文差异。":
       "本轮没有列出修改建议。";
    return;
  }
  $("itemId").textContent=row.id;
  $("category").textContent=categories[row.category];
  $("position").textContent=(current+1)+" / "+rs.length;
  $("prev").disabled=!current;
  $("next").disabled=current>=rs.length-1;
  $("evidence").textContent=row.evidence.text;
  $("rightTitle").textContent=isQ(row)?"717 改写稿":"717 改写稿与建议";
  $("proposed").replaceChildren();
  const contexts=new Map();
  for(const p of row.edits){
    const start=p.start-Array.from(p.left).length, end=p.end+Array.from(p.right).length;
    const key=start+"-"+end;
    if(!contexts.has(key))contexts.set(key,{start,end,chars:Array.from(p.left+p.old+p.right),edits:[]});
    contexts.get(key).edits.push(p);
  }
  for(const {start,chars,edits} of contexts.values()){
    const block=el("p");block.dir="auto";
    let cursor=start;
    if(edits[0].cut_left)block.append("…");
    for(const p of edits.sort((a,b)=>a.start-b.start)){
      related(block,chars.slice(cursor-start,p.start-start).join(""),cursor,row);
      if(isQ(row))block.append(el("mark",p.old));
      else {
        if(p.old) block.append(el("del",p.old));
        if(p.new) block.append(el("ins",p.new));
      }
      cursor=p.end;
    }
    related(block,chars.slice(cursor-start).join(""),cursor,row);
    if(edits.at(-1).cut_right)block.append("…");
    $("proposed").append(block);
  }
  $("reason").replaceChildren(el("p",row.reason));
  if(!isQ(row)){
    const replacements=row.edits.map(p=>
      (p.old?JSON.stringify(p.old):"插入")+" → "+(p.new?JSON.stringify(p.new):"删除")).join("   ·   ");
    $("reason").append(el("p",replacements,"detail"));
  }
  $("accept").hidden=isQ(row);
  $("readonly").hidden=!isQ(row);
  $("accept").setAttribute("aria-checked",String(picked.has(row.id)));
  if(!$("drawer").hidden)showRows();
}
$("prev").onclick=()=>{if(current>0){current--;render();}};
$("next").onclick=()=>{if(current<plan.rows.length-1){current++;render();}};
$("accept").onclick=()=>{
  const r=plan.rows[current];
  if(!r||isQ(r))return;
  if(picked.has(r.id)) picked.delete(r.id);else picked.add(r.id);
  render();
};
for(const [id,kinds] of [["all1",["P1"]],["all2",["P2"]],["all",["P1","P2"]],["clear",[]]]) {
  $(id).onclick=()=>{picked=new Set(plan.rows.filter(r=>kinds.includes(r.kind)).map(r=>r.id));render();};
}
document.addEventListener("keydown",e=>{
  if(busy||$("review").hidden||e.ctrlKey||e.metaKey||e.altKey||document.querySelector("dialog[open]"))return;
  if(e.key==="Escape"&&!$("drawer").hidden){drawer(false);$("drawerBtn").focus();return;}
  if(!$("drawer").hidden||e.target.matches("input,textarea,select"))return;
  if(e.key==="ArrowLeft")$("prev").click();
  if(e.key==="ArrowRight")$("next").click();
});

function details(title,nodes) {
  const node=el("details");node.append(el("summary",title),...nodes);return node;
}
function finding(label, ...lines) {
  const node=el("div",undefined,"finding");
  node.append(el("b",label),...lines.map(line=>el("p",line)));return node;
}
$("scope").onclick=()=>{
  const c=plan.contrast,u=plan.unpaired;
  const list=[el("p",plan.labels.source.name+"   →   "+plan.labels.draft.name),
    el("p",plan.type==="local-screen"?"本机检查英文语法、句子对应及关键差异。待核项可能只是说法不同，完整语义仍需逐句复核。":
      "已核对复核清单与两份输入。选定后的稿件需另做全文复读。","muted")];
  if(plan.labels.source.word||plan.labels.draft.word) list.push(el("p","Word 按正文纯文本核对，不含页面排版、页眉和页脚。","muted"));
  if(c.length) list.push(details("全文差异 · "+c.length,c.map(d=>finding(d.label,"原稿　"+d.before,"717　"+d.after))));
  if(u.length) list.push(details("尚未配对的提示 · "+u.length,u.map(x=>finding("717 第 "+x.where+" 行",x.text,x.detail))));
  const keys={grammar:"语法",meaning:"原意",cross_section:"跨节",minimality:"改动范围"};
  for(const [k,v] of Object.entries(plan.checks))list.push(finding(keys[k]||k,v));
  dialog("检查范围",list);
};
function download(b64,name,type){
  const bytes=Uint8Array.from(atob(b64),c=>c.charCodeAt(0));
  const url=URL.createObjectURL(new Blob([bytes],{type}));
  const a=el("a");a.href=url;a.download=name;
  document.body.append(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(url),45000);
}
$("save").onclick=()=>task("复查选择稿，核对未改文字…",async()=>{
  const selected=plan.rows.filter(r=>picked.has(r.id)).map(r=>r.id);
  const out=await api("export",{plan:plan.key,selected});
  if(out.key!==plan.key) throw Error("清单已更换，请重新确认选择。");
  const getFile=()=>download(out.body,out.name,"application/octet-stream");
  getFile();
  const title=plan.type==="local-screen"?"已生成本机初核选择稿":"已生成精确选择稿";
  const stats=[el("p","已匹配 "+out.matched+" 处替换，清单外改动 "+out.outside+" 处。"),
    el("p",format(out.unchanged)+" 个字符保持原样，已反向核对 717 稿。原始文件保留。","muted")];
  if(out.remaining.length){
    stats.push(details("选择稿复查提示 · "+out.remaining.length,
      out.remaining.map(r=>finding("第 "+r.line+" 行",r.text,r.detail))));
  }
  dialog(title,stats,
    [button("保存核对记录",()=>download(out.receipt,"核对记录-"+out.key.slice(0,10)+".json","application/json")),
     button("再次下载",getFile),button("完成",closeInfo,true)]);
});
async function copyMessage(text) {
  try {await navigator.clipboard.writeText(text);return true;}
  catch {
    const r=document.createRange();
    r.selectNodeContents($("requestText"));window.getSelection().removeAllRanges();window.getSelection().addRange(r);
    return false;
  }
}
function instructions(v) {
  const txt=el("p",v.message,"mono");txt.id="requestText";
  const copy=button("复制复核请求",async()=>{
    copy.textContent=(await copyMessage(v.message))?"已复制":"已选中，请复制";
  },true);
  dialog("交给当前 Codex 复核",[
    el("p","复制下方请求，粘贴到这台电脑的 Codex 对话。完成后此页会提示你读取清单。"),
    txt,el("p","本机保留两稿正文副本。页面没有将文件上传到外部网站。","muted")
  ],[button("关闭",closeInfo),copy]);
}
function startWatch(){
  clearInterval(syncTimer);
  const key=plan.key;
  syncTimer=setInterval(async()=>{
    if(busy||plan?.key!==key||$("review").hidden||document.hidden) return;
    try{
      const v=await api("sync",{plan:key});
      if(key!==plan?.key)return;
      if(v.ready) {
        clearInterval(syncTimer);nextPlan=v.next;
        $("sync").textContent="读取新清单 ("+v.items+")";
        notice("Codex 复核清单已就绪。");
      }
    }catch(e){clearInterval(syncTimer);notice(e.message,true);}
  },7000);
}
function makeHandoff(){
  closeInfo();
  task("建立本机复核任务…",async()=>{
    const v=await api("handoff",{plan:plan.key});
    plan.shared=true;
    $("handoff").textContent="查看 Codex 复核任务";
    $("sync").hidden=false;
    instructions(v);startWatch();
  });
}
$("handoff").onclick=()=>{
  if(plan.shared) return makeHandoff();
  dialog("交给当前 Codex 复核",[
    el("p","将两份正文和检查记录存到本机的 Codex 文件夹，生成可复制的复核请求。"),
    el("p","在当前对话中发送请求后，Codex 才会读取两稿。","muted")
  ],[button("取消",closeInfo),button("生成复核请求",makeHandoff,true)]);
};
$("sync").onclick=()=>task("核对复核清单…",async()=>{
  const status=await api("sync",{plan:plan.key});
  if(!status.ready){notice("复核清单尚未生成。");return;}
  nextPlan=status.next;
  const load=()=>{
    closeInfo();
    task("读取清单…",async()=>install(await api("adopt",{plan:plan.key,next:nextPlan})));
  };
  dialog("读取 Codex 复核清单",[el("p","新清单共 "+status.items+" 项。为避免跨版本误改，本机初核的选择不会沿用。")],
    [button("取消",closeInfo),button("读取新清单",load,true)]);
});
setInterval(async()=>{
  try {await api("ping");}catch(e){notice(e.message,true);}
},90000);
showHome();
task("读取稿件…",async()=>{
  const old=await api("resume");
  if(old.key){
    if(old.imports?.length===2) documents=old.imports;
    delete old.imports;
    install(old,true);
  }
});
