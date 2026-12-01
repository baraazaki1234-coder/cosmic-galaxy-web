const $=id=>document.getElementById(id);
const ACTIONS=[
 {value:"ban_user",label:"حظر مستخدم من البوت",kind:"user"},
 {value:"unban_user",label:"رفع الحظر عن مستخدم",kind:"user"},
 {value:"grant_user_premium",label:"منح بريميوم لمستخدم",kind:"user"},
 {value:"grant_galaxies",label:"إعطاء مجرات (المالك فقط)",kind:"user"},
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
function setAction(action){selectedAction=action;selectedTarget=null;$("adminTarget").value="";$("actionChoice").innerHTML='<span>'+esc(action.label)+'</span><span aria-hidden="true">⌄</span>';$("targetChoice").innerHTML='<span>اختر '+(action.kind==="user"?"مستخدمًا":"سيرفرًا")+' بالاسم</span><span aria-hidden="true">⌄</span>';renderTargets();$("actionMenu").hidden=true;$("actionChoice").setAttribute("aria-expanded","false");$("adminDays").parentElement.hidden=!action.value.includes("grant_");$("adminReason").parentElement.hidden=action.value!=="ban_user";
 const amountMode=action.value==="grant_galaxies";$("adminDays").parentElement.querySelector("label").textContent=amountMode?"عدد المجرات":"مدة البريميوم بالأيام";$("adminDays").min="1";$("adminDays").max=amountMode?"1000000000":"3650";$("adminDays").value=amountMode?"1000":"30";}
function renderActionMenu(){$("actionMenu").innerHTML=ACTIONS.map(a=>'<button type="button" class="admin-option" data-action="'+a.value+'" aria-selected="'+(selectedAction.value===a.value)+'">'+esc(a.label)+'</button>').join("");$("actionMenu").querySelectorAll("[data-action]").forEach(btn=>btn.addEventListener("click",()=>setAction(ACTIONS.find(a=>a.value===btn.dataset.action))));}
async function showUserDetail(id){
 const panel=$("userDetail");panel.hidden=false;panel.innerHTML='<p class="admin-muted">جارٍ تحميل تفاصيل العضو...</p>';panel.scrollIntoView({behavior:"smooth",block:"start"});
 try{
  const r=await fetch("/api/admin/user/"+encodeURIComponent(id),{credentials:"same-origin"}),d=await r.json().catch(()=>({}));
  if(!r.ok)throw new Error(d.detail||"تعذر تحميل التفاصيل");
  const p=d.premium||{},bank=d.bank||{},guilds=d.bot_guilds||[],dust=d.stardust||[],dustByGuild=Object.fromEntries(dust.map(x=>[x.guild_id,x.amount]));
  const guildRows=guilds.map(g=>'<div class="admin-detail-server">'+(g.icon?'<img src="'+esc(g.icon)+'" alt="">':'<img src="bot-avatar.png" alt="">')+'<div><strong>'+esc(g.name)+'</strong><small>ID: '+esc(g.id)+' · '+Number(g.member_count||0).toLocaleString("ar-EG")+' عضو · '+(g.approximate_presence_count==null?'الأونلاين غير متاح':Number(g.approximate_presence_count).toLocaleString("ar-EG")+' متصل تقريبيًا')+'</small><small>شظايا العضو في هذا السيرفر: '+Number(dustByGuild[g.id]||0).toLocaleString("ar-EG")+'</small></div></div>').join("");
  panel.innerHTML='<div class="admin-detail-head"><h2>تفاصيل العضو</h2><button type="button" class="admin-user-detail-btn" id="closeUserDetail">إغلاق ✕</button></div><div class="admin-detail-grid"><div class="admin-detail-cell"><small>اسم المستخدم</small><strong>'+esc(d.name)+'</strong></div><div class="admin-detail-cell"><small>Discord ID</small><strong>'+esc(d.id)+'</strong></div><div class="admin-detail-cell"><small>الرصيد العالمي</small><strong>'+Number(d.galaxies||0).toLocaleString("ar-EG")+' مجرة</strong></div><div class="admin-detail-cell"><small>حالة البريميوم</small><strong>'+(p.active?'مشترك 💎':'غير مشترك')+'</strong></div><div class="admin-detail-cell"><small>اشترك من</small><strong>'+dateText(p.first_subscribed)+'</strong></div><div class="admin-detail-cell"><small>ينتهي في</small><strong>'+dateText(p.expires)+'</strong></div><div class="admin-detail-cell"><small>المتبقي</small><strong>'+(p.active?Number(p.days_remaining||0).toLocaleString("ar-EG")+' يوم':'—')+'</strong></div><div class="admin-detail-cell"><small>آخر نشاط</small><strong>'+dateText(d.last_seen)+'</strong></div><div class="admin-detail-cell"><small>حالة الحظر</small><strong>'+(d.banned?'محظور: '+esc(d.ban_reason):'غير محظور')+'</strong></div></div><div class="admin-detail-cell" style="grid-column:1/-1"><small>البنك الافتراضي</small><strong>"+(bank.opened?esc(bank.bank_id||"حساب مفتوح")+" · رصيد البنك: "+Number(bank.balance||0).toLocaleString("ar-EG")+" مجرة · استثمارات نشطة: "+Number(bank.investment_count||0)+" · قيمة الاستثمار: "+Number(bank.invested_amount||0).toLocaleString("ar-EG")+" مجرة · "+(bank.card_frozen?"البطاقة مجمدة":"البطاقة فعالة"):"لا يوجد حساب بنكي")+"</strong></div><div class="admin-detail-actions"><button type="button" class="save-btn" id="detailGrant">إعطاء مجرات لهذا العضو</button><button type="button" class="admin-user-detail-btn" id="detailRefresh">تحديث التفاصيل</button></div><h3>السيرفرات التي يوجد بها البوت ('+guilds.length+')</h3><p class="admin-detail-note">'+esc(d.membership_note||"")+'</p><div>'+ (guildRows||'<p class="admin-muted">لم تصل بيانات السيرفرات بعد؛ تأكد من تشغيل أحدث نسخة من البوت.</p>')+'</div>';
  $("closeUserDetail").onclick=()=>{panel.hidden=true};$("detailRefresh").onclick=()=>showUserDetail(id);$("detailGrant").onclick=()=>{setAction(ACTIONS.find(a=>a.value==="grant_galaxies"));chooseTarget({id,name:d.name});$("adminDays").parentElement.hidden=false;$("adminDays").parentElement.querySelector("label").textContent="عدد المجرات";$("adminDays").value="1000";$("targetPicker").scrollIntoView({behavior:"smooth",block:"center"});};
 }catch(e){panel.innerHTML='<div class="admin-detail-head"><h2>تعذر تحميل التفاصيل</h2><button type="button" class="admin-user-detail-btn" id="closeUserDetail">إغلاق ✕</button></div><p class="admin-error">'+esc(e.message)+'</p>';$("closeUserDetail").onclick=()=>{panel.hidden=true};}
}
async function loadAdmin(){
 const notice=$("adminNotice");notice.className="notice";notice.textContent="جارٍ تحميل بيانات الإدارة...";
 try{
  const r=await fetch("/api/admin/overview",{credentials:"same-origin"}),data=await r.json().catch(()=>({}));
  if(r.status===401){$("adminLogin").hidden=false;notice.textContent="سجّل الدخول أولًا.";return;}
  if(r.status===403){$("adminApp").hidden=true;$("adminLogin").hidden=true;notice.className="notice error";notice.textContent="الحساب الحالي غير مصرح له بدخول لوحة الإدارة.";return;}
  if(r.status===503){$("adminLogin").hidden=true;notice.className="notice error";notice.textContent="لوحة الإدارة لم تُفعّل بعد. راجع ADMIN_DISCORD_IDS في إعدادات Production.";return;}
  if(!r.ok){$("adminLogin").hidden=false;notice.className="notice error";notice.textContent=data.detail||"تعذر تحميل لوحة الإدارة.";return;}
  adminData={users:data.users||[],servers:data.servers||[]};$("adminLogin").hidden=true;$("adminApp").hidden=false;
  const labels={known_users:"المستخدمون",banned_users:"المحظورون",premium_users:"بريميوم المستخدمين",premium_servers:"بريميوم السيرفرات",linked_servers:"السيرفرات المرتبطة",configured_servers:"السيرفرات المضبوطة",moderation_cases:"سجلات المخالفات",total_galaxies:"إجمالي المجرات في الاقتصاد",funded_users:"المستخدمون أصحاب رصيد"};
  $("adminStats").innerHTML=Object.entries(data.stats||{}).map(([key,value])=>'<article class="admin-stat"><small>'+esc(labels[key]||key)+'</small><strong>'+Number(value||0).toLocaleString("ar-EG")+'</strong></article>').join("");
  $("adminUsers").innerHTML=adminData.users.map(u=>'<tr><td>'+esc(u.name)+'</td><td><code>'+esc(u.id)+'</code></td><td>'+dateText(u.last_seen)+'</td><td>'+(u.banned?'<span class="admin-tag">محظور</span>':'<span class="admin-tag">نشط</span>')+'</td><td><button class="admin-user-detail-btn" type="button" data-user-detail="'+esc(u.id)+'">تفاصيل</button></td></tr>').join("")||'<tr><td colspan="5">لا توجد بيانات مستخدمين.</td></tr>';
  $("adminUsers").querySelectorAll("[data-user-detail]").forEach(b=>b.addEventListener("click",()=>showUserDetail(b.dataset.userDetail)));
  $("adminServers").innerHTML=adminData.servers.map(s=>'<tr><td>'+(s.icon?'<img class="admin-server-icon" src="'+esc(s.icon)+'" alt="">':'')+'<span class="admin-server-name">'+esc(s.name||"سيرفر")+'</span><span class="admin-server-meta">'+esc(s.id)+'</span></td><td><span class="admin-tag">'+Number(s.member_count||0).toLocaleString("ar-EG")+' عضو</span> · '+(s.online_count==null?'الأونلاين غير متاح':Number(s.online_count).toLocaleString("ar-EG")+' متصل')+'<br>'+(s.premium_expires>Date.now()/1000?'<span class="admin-tag">بريميوم حتى '+dateText(s.premium_expires)+'</span>':'<span class="admin-tag">عادي</span>')+'</td><td><button type="button" class="save-btn admin-select-server" data-server="'+esc(s.id)+'">اختيار</button></td></tr>').join("")||'<tr><td colspan="3">لا توجد سيرفرات مرتبطة.</td></tr>';
  $("adminServers").querySelectorAll("[data-server]").forEach(b=>b.addEventListener("click",()=>{setAction(ACTIONS.find(a=>a.kind==="server"));chooseTarget(adminData.servers.find(s=>s.id===b.dataset.server));$("targetPicker").scrollIntoView({behavior:"smooth",block:"center"});}));
  renderTargets();notice.className="notice ok";notice.textContent="تم تحميل لوحة الإدارة وأسماء السيرفرات.";
 }catch(e){notice.className="notice error";notice.textContent="تعذر الاتصال بالخادم: "+e.message;}
}
$("actionChoice").addEventListener("click",()=>toggleMenu("action"));
$("targetChoice").addEventListener("click",()=>toggleMenu("target"));
$("targetSearch").addEventListener("input",renderTargets);
document.addEventListener("click",e=>{if(!$("actionPicker").contains(e.target)&&!$("targetPicker").contains(e.target))closeMenus();});
$("runAdminAction").onclick=async()=>{
 const button=$("runAdminAction"),result=$("adminActionResult"),payload={action:selectedAction.value,id:$("adminTarget").value.trim(),days:$("adminDays").value,amount:$("adminDays").value,reason:$("adminReason").value.trim()};
 if(!/^\d{17,20}$/.test(payload.id)){result.className="admin-error";result.textContent="اختار مستخدمًا أو سيرفرًا من القائمة، أو أدخل ID صحيحًا في البحث.";return;}
 if(payload.action==="leave_server"&&!confirm("تأكيد إخراج Cosmic Galaxy من السيرفر؟ سيتم فك الربط أيضًا."))return;
 button.disabled=true;result.textContent="جارٍ تنفيذ الإجراء...";
 try{const r=await fetch("/api/admin/action",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)}),data=await r.json().catch(()=>({}));if(!r.ok)throw new Error(data.detail||"فشل تنفيذ الإجراء");result.className="";result.textContent="تم تنفيذ الإجراء وحفظه. سيحدّث البوت حالته خلال نحو 30 ثانية بعد نشر تحديث المزامنة.";await loadAdmin();}
 catch(e){result.className="admin-error";result.textContent=e.message;}finally{button.disabled=false;}
};
$("refreshAdmin").onclick=loadAdmin;renderActionMenu();setAction(ACTIONS[0]);loadAdmin();
