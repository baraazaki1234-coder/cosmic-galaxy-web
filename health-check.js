/* Cosmic Galaxy — read-only server health page. */
function healthSeverityLabel(severity) {
  return severity === "red" ? "🔴 مشكلة خطيرة" : severity === "yellow" ? "🟡 يحتاج مراجعة" : "🟢 سليم";
}
function openHealthFix(page) {
  if (!page) return;
  const target = document.querySelector('.nav-item[data-page="' + page + '"]');
  if (!target) return;
  state.page = page;
  document.querySelectorAll(".nav-item").forEach(item => item.classList.toggle("active", item === target));
  render();
  $("pageContent").scrollIntoView({ behavior: "smooth", block: "start" });
}
async function loadServerHealth() {
  const host = $("serverHealthPanel");
  if (!host || !state.guild) return;
  host.innerHTML = '<div class="setting-card health-loading">جارٍ فحص إعدادات ورتب وقنوات السيرفر...</div>';
  try {
    const data = await api("/guilds/" + encodeURIComponent(state.guild.id) + "/health");
    const summary = data.summary || { red: 0, yellow: 0, green: 0, total: 0 };
    const cards = (data.checks || []).map(check => {
      const fix = check.fix_page
        ? '<button type="button" class="health-fix" data-health-fix="' + esc(check.fix_page) + '">' + esc(check.fix_label || "فتح الإعدادات") + ' ←</button>'
        : "";
      return '<article class="health-check health-' + esc(check.severity) + '">' +
        '<div class="health-check-head"><h3>' + esc(check.title) + '</h3><span class="health-severity">' + healthSeverityLabel(check.severity) + '</span></div>' +
        '<p>' + esc(check.message) + '</p>' + fix + '</article>';
    }).join("");
    const synced = data.updated_at ? new Date(data.updated_at * 1000).toLocaleString("ar-EG") : "غير معروف";
    host.innerHTML =
      '<div class="health-toolbar"><div><span class="eyebrow">SERVER DIAGNOSTICS</span><p>الفحص للقراءة فقط ولا يغيّر أي إعدادات في السيرفر.</p><small>آخر مزامنة من البوت: ' + esc(synced) + ' · عمر البيانات: ' + esc(data.age_seconds) + ' ثانية</small></div><button id="refreshServerHealth" class="primary-action" type="button">↻ أعد الفحص</button></div>' +
      '<div class="health-summary">' +
        '<div class="health-stat health-stat-red"><strong>' + Number(summary.red || 0) + '</strong><span>مشاكل خطيرة</span></div>' +
        '<div class="health-stat health-stat-yellow"><strong>' + Number(summary.yellow || 0) + '</strong><span>تحذيرات</span></div>' +
        '<div class="health-stat health-stat-green"><strong>' + Number(summary.green || 0) + '</strong><span>فحوصات سليمة</span></div>' +
      '</div><div class="health-check-list">' + (cards || '<div class="setting-card">لا توجد فحوصات متاحة.</div>') + '</div>';
    $("refreshServerHealth").onclick = loadServerHealth;
    host.querySelectorAll("[data-health-fix]").forEach(button => button.addEventListener("click", () => openHealthFix(button.dataset.healthFix)));
  } catch (error) {
    host.innerHTML = '<div class="setting-card health-error"><h3>تعذر إكمال الفحص</h3><p>' + esc(error.message) + '</p><p>تأكد أن البوت يعمل وأن مزامنة MongoDB حديثة، ثم حاول مرة أخرى.</p><button id="retryServerHealth" class="primary-action" type="button">إعادة المحاولة</button></div>';
    const retry = $("retryServerHealth");
    if (retry) retry.onclick = loadServerHealth;
  }
}
