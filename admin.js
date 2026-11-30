const $=id=>document.getElementById(id);
async function loadAdmin(){
 const notice=$("adminNotice");notice.className="notice";notice.textContent="جارٍ تحميل بيانات الإدارة...";
 try{
  const r=await fetch("/api/admin/overview",{credentials:"same-origin"});
  const data=await r.json().catch(()=>({}));
  if(r.status===401){$("adminLogin").hidden=false;notice.textContent="سجّل الدخول أولًا.";return;}
  if(r.status===403){$("adminApp").hidden=true;$("adminLogin").hidden=true;notice.className="notice error";notice.textContent="الحساب الحالي غير مصرح له بدخول لوحة الإدارة.";return;}
  if(r.status===503){$("adminLogin").hidden=true;notice.className="notice error";notice.textContent="لوحة الإدارة لم تُفعّل بعد. أضف متغير ADMIN_DISCORD_IDS في إعدادات استضافة الموقع، ثم أعد النشر.";return;}if(!r.ok){$("adminLogin").hidden=false;notice.className="notice error";notice.textContent=data.detail||"تعذر تحميل لوحة الإدارة.";return;}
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
$("runAdminAction").onclick=async()=>{
 const button=$("runAdminAction"),result=$("adminActionResult");
 const payload={action:$("adminAction").value,id:$("adminTarget").value.trim(),days:$("adminDays").value,reason:$("adminReason").value.trim()};
 if(!/^\d{17,20}$/.test(payload.id)){result.className="admin-error";result.textContent="اكتب Discord ID صحيح من 17 إلى 20 رقمًا.";return;}
 if(payload.action==="leave_server"&&!confirm("تأكيد إخراج Cosmic Galaxy من السيرفر؟ سيتم فك الربط أيضًا.")){return;}
 button.disabled=true;result.textContent="جارٍ تنفيذ الإجراء...";
 try{const r=await fetch("/api/admin/action",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});const data=await r.json().catch(()=>({}));if(!r.ok)throw new Error(data.detail||"فشل تنفيذ الإجراء");result.className="";result.textContent="تم تنفيذ الإجراء وحفظه. سيحدّث البوت حالته خلال نحو 30 ثانية بعد نشر تحديث المزامنة.";await loadAdmin();}
 catch(e){result.className="admin-error";result.textContent=e.message;}
 finally{button.disabled=false;}
};
$("refreshAdmin").onclick=loadAdmin;loadAdmin();