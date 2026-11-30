const $=id=>document.getElementById(id);
async function loadAdmin(){
 const notice=$("adminNotice");notice.className="notice";notice.textContent="جارٍ تحميل بيانات الإدارة...";
 try{
  const r=await fetch("/api/admin/overview",{credentials:"same-origin"});
  const data=await r.json().catch(()=>({}));
  if(r.status===401){$("adminLogin").hidden=false;notice.textContent="سجّل الدخول أولًا.";return;}
  if(r.status===403){$("adminApp").hidden=true;$("adminLogin").hidden=true;notice.className="notice error";notice.textContent="الحساب الحالي غير مصرح له بدخول لوحة الإدارة.";return;}
  if(!r.ok){$("adminLogin").hidden=false;notice.className="notice error";notice.textContent=data.detail||"تعذر تحميل لوحة الإدارة.";return;}
  $("adminLogin").hidden=true;$("adminApp").hidden=false;
  const labels={known_users:"المستخدمون",banned_users:"المحظورون",premium_users:"بريميوم المستخدمين",premium_servers:"بريميوم السيرفرات",linked_servers:"السيرفرات المرتبطة",configured_servers:"السيرفرات المضبوطة",moderation_cases:"سجلات المخالفات"};
  $("adminStats").innerHTML=Object.entries(data.stats||{}).map(([key,value])=>'<article class="admin-stat"><small>'+labels[key]+'</small><strong>'+Number(value||0).toLocaleString("ar-EG")+'</strong></article>').join("");
  $("adminUsers").innerHTML=(data.users||[]).map(u=>'<tr><td>'+esc(u.name)+'</td><td><code>'+esc(u.id)+'</code></td><td>'+dateText(u.last_seen)+'</td><td>'+(u.banned?'<span class="admin-tag">محظور</span>':'<span class="admin-tag">نشط</span>')+'</td></tr>').join("")||'<tr><td colspan="4">لا توجد بيانات مستخدمين.</td></tr>';
  $("adminServers").innerHTML=(data.servers||[]).map(s=>'<tr><td><code>'+esc(s.id)+'</code></td><td><span class="admin-tag">مرتبط</span></td></tr>').join("")||'<tr><td colspan="2">لا توجد سيرفرات مرتبطة.</td></tr>';
  notice.className="notice ok";notice.textContent="تم التحقق من صلاحية الإدارة وتحميل البيانات.";
 }catch(e){notice.className="notice error";notice.textContent="تعذر الاتصال بالخادم: "+e.message;}
}
function esc(v){return String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}
function dateText(t){return t?new Date(t*1000).toLocaleString("ar-EG"):"—";}
$("refreshAdmin").onclick=loadAdmin;loadAdmin();