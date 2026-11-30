const $=id=>document.getElementById(id);
const ACTIONS=[
 {value:"ban_user",label:"حظر مستخدم من البوت",kind:"user"},
 {value:"unban_user",label:"رفع الحظر عن مستخدم",kind:"user"},
 {value:"grant_user_premium",label:"منح بريميوم لمستخدم",kind:"user"},
 {value:"revoke_user_premium",label:"إلغاء بريميوم مستخدم",kind:"user"},
 {value:"grant_server_premium",label:"منح بريميوم لسيرفر",kind:"server"},
 {value:"revoke_server_premium",label:"إلغاء بريميوم سيرفر",kind:"server"},
 {value:"leave_server",label:"إخراج البوت من سيرفر",kind:"server"}
];
let adminData={users:[],servers:[]},selectedAction=ACTIONS[0],selectedTarget=null;
function esc(v){return String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}
function dateText(t){return t?new Date(t*1000).toLocaleString("ar-EG"):"—";}
function closeMenus(except){["action","target"].forEach(k=>{if(k===except)return;const menu=$(k+"Menu"),button=$(k+"Choice");if(menu){menu.hidden=true;button?.setAttribute("aria-expanded","false");}});}
function toggleMenu(key){const menu=$(key+"Menu"),button=$(key+"Choice"),opening=menu.hidden;closeMenus(key);menu.hidden=!opening;button.setAttribute("aria-expanded",String(opening));if(opening&&key==="target"){$("targetSearch").focus();renderTargets();}}
function targetPool(){return selectedAction.kind==="user"?adminData.users:adminData.servers;}
function targetLabel(item){return selectedAction.kind==="user"?(item.name||"مستخدم بدون اسم"):(item.name||"سيرفر بدون اسم");}
function chooseTarget(item){selectedTarget=item;$("adminTarget").value=item.id;$("targetChoice").innerHTML='<span>'+esc(targetLabel(item))+'<small class="admin-server-meta">'+esc(item.id)+'</small></span><span aria-hidden="true">✓</span>';$("targetMenu").hidden=true;$("targetChoice").setAttribute("aria-expanded","false");}
function renderTargets(){
 const q=$("targetSearch").value.trim().toLowerCase(),pool=targetPool();
 const filtered=pool.filter(item=>(String(item.name||"").toLowerCase().includes(q)||String(item.id).includes(q))).slice(0,80);
 const rows=filtered.map(item=>'<button type="button" class="admin-option" data-target-id="'+esc(item.id)+'" aria-selected="'+(selectedTarget?.id===item.id)+'"><span>'+esc(targetLabel(item))+'</span><small>'+esc(item.id)+'</small></button>').join("");
 const numeric=/^\d{17,20}$/.test(q)&&!pool.some(x=>x.id===q);
 const manual=numeric?'<button type="button" class="admin-option" data-target-id="'+esc(q)+'"><span>استخدام ID يدويًا</span><small>'+esc(q)+'</small></button>':"";
 $("targetOptions").innerHTML=rows+manual||'<div class="admin-option">لا توجد نتائج مطابقة.</div>';
 $("targetOptions").querySelectorAll("[data-target-id]").forEach(btn=>btn.addEventListener("click",()=>{const id=btn.dataset.targetId,item=pool.find(x=>x.id===id)||{id,name:"ID يدوي"};chooseTarget(item);}));
}
function setAction(action){selectedAction=action;selectedTarget=null;$("adminTarget").value="";$("actionChoice").innerHTML='<span>'+esc(action.label)+'</span><span aria-hidden="true">⌄</span>';$("targetChoice").innerHTML='<span>اختر '+(action.kind==="user"?"مستخدمًا":"سيرفرًا")+' بالاسم</span><span aria-hidden="true">⌄</span>';renderTargets();$("actionMenu").hidden=true;$("actionChoice").setAttribute("aria-expanded","false");$("adminDays").parentElement.hidden=!action.value.includes("grant_");$("adminReason").parentElement.hidden=!action.value==="ban_user";}
function renderActionMenu(){$("actionMenu").innerHTML=ACTIONS.map(a=>'<button type="button" class="admin-option" data-action="'+a.value+'" aria-selected="'+(selectedAction.value===a.value)+'">'+esc(a.label)+'</button>').join("");$("actionMenu").querySelectorAll("[data-action]").forEach(btn=>btn.addEventListener("click",()=>setAction(ACTIONS.find(a=>a.value===btn.dataset.action))));}
async function loadAdmin(){
 const notice=$("adminNotice");notice.className="notice";notice.textContent="جارٍ تحميل بيانات الإدارة...";
 try{
  const r=await fetch("/api/admin/overview",{credentials:"same-origin"}),data=await r.json().catch(()=>({}));
  if(r.status===401){$("adminLogin").hidden=false;notice.textContent="سجّل الدخول أولًا.";return;}
  if(r.status===403){$("adminApp").hidden=true;$("adminLogin").hidden=true;notice.className="notice error";notice.textContent="الحساب الحالي غير مصرح له بدخول لوحة الإدارة.";return;}
  if(r.status===503){$("adminLogin").hidden=true;notice.className="notice error";notice.textContent="لوحة الإدارة لم تُفعّل بعد. راجع ADMIN_DISCORD_IDS في إعدادات Production.";return;}
  if(!r.ok){$("adminLogin").hidden=false;notice.className="notice error";notice.textContent=data.detail||"تعذر تحميل لوحة الإدارة.";return;}
  adminData={users:data.users||[],servers:data.servers||[]};$("adminLogin").hidden=true;$("adminApp").hidden=false;
  const labels={known_users:"المستخدمون",banned_users:"المحظورون",premium_users:"بريميوم المستخدمين",premium_servers:"بريميوم السيرفرات",linked_servers:"السيرفرات المرتبطة",configured_servers:"السيرفرات المضبوطة",moderation_cases:"سجلات المخالفات"};
  $("adminStats").innerHTML=Object.entries(data.stats||{}).map(([key,value])=>'<article class="admin-stat"><small>'+esc(labels[key]||key)+'</small><strong>'+Number(value||0).toLocaleString("ar-EG")+'</strong></article>').join("");
  $("adminUsers").innerHTML=adminData.users.map(u=>'<tr><td>'+esc(u.name)+'</td><td><code>'+esc(u.id)+'</code></td><td>'+dateText(u.last_seen)+'</td><td>'+(u.banned?'<span class="admin-tag">محظور</span>':'<span class="admin-tag">نشط</span>')+'</td></tr>').join("")||'<tr><td colspan="4">لا توجد بيانات مستخدمين.</td></tr>';
  $("adminServers").innerHTML=adminData.servers.map(s=>'<tr><td><span class="admin-server-name">'+esc(s.name||"سيرفر")+'</span><span class="admin-server-meta">'+esc(s.id)+'</span></td><td>'+(s.premium_expires>Date.now()/1000?'<span class="admin-tag">بريميوم حتى '+dateText(s.premium_expires)+'</span>':'<span class="admin-tag">مرتبط</span>')+'</td><td><button type="button" class="save-btn admin-select-server" data-server="'+esc(s.id)+'">اختيار</button></td></tr>').join("")||'<tr><td colspan="3">لا توجد سيرفرات مرتبطة.</td></tr>';
  $("adminServers").querySelectorAll("[data-server]").forEach(b=>b.addEventListener("click",()=>{setAction(ACTIONS.find(a=>a.kind==="server"));chooseTarget(adminData.servers.find(s=>s.id===b.dataset.server));$("targetPicker").scrollIntoView({behavior:"smooth",block:"center"});}));
  renderTargets();notice.className="notice ok";notice.textContent="تم تحميل لوحة الإدارة وأسماء السيرفرات.";
 }catch(e){notice.className="notice error";notice.textContent="تعذر الاتصال بالخادم: "+e.message;}
}
$("actionChoice").addEventListener("click",()=>toggleMenu("action"));
$("targetChoice").addEventListener("click",()=>toggleMenu("target"));
$("targetSearch").addEventListener("input",renderTargets);
document.addEventListener("click",e=>{if(!$("actionPicker").contains(e.target)&&!$("targetPicker").contains(e.target))closeMenus();});
$("runAdminAction").onclick=async()=>{
 const button=$("runAdminAction"),result=$("adminActionResult"),payload={action:selectedAction.value,id:$("adminTarget").value.trim(),days:$("adminDays").value,reason:$("adminReason").value.trim()};
 if(!/^\d{17,20}$/.test(payload.id)){result.className="admin-error";result.textContent="اختار مستخدمًا أو سيرفرًا من القائمة، أو أدخل ID صحيحًا في البحث.";return;}
 if(payload.action==="leave_server"&&!confirm("تأكيد إخراج Cosmic Galaxy من السيرفر؟ سيتم فك الربط أيضًا."))return;
 button.disabled=true;result.textContent="جارٍ تنفيذ الإجراء...";
 try{const r=await fetch("/api/admin/action",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)}),data=await r.json().catch(()=>({}));if(!r.ok)throw new Error(data.detail||"فشل تنفيذ الإجراء");result.className="";result.textContent="تم تنفيذ الإجراء وحفظه. سيحدّث البوت حالته خلال نحو 30 ثانية بعد نشر تحديث المزامنة.";await loadAdmin();}
 catch(e){result.className="admin-error";result.textContent=e.message;}finally{button.disabled=false;}
};
$("refreshAdmin").onclick=loadAdmin;renderActionMenu();setAction(ACTIONS[0]);loadAdmin();
