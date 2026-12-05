/* Cosmic Galaxy — server templates with explicit preview, backup and rollback. */
let templateCatalog = {};
let templateBackups = [];
let selectedTemplateId = "gaming";
let selectedTemplateSections = ["welcome", "roles", "levels", "moderation"];
let activeTemplatePreview = null;
let lastTemplateBackupId = null;
const templateLabels = {welcome:"رسالة الترحيب",roles:"الرتب التلقائية",levels:"إعدادات المستويات",moderation:"الإشراف الأساسي"};
const templateIcons = {gaming:"🎮",community:"🌌",educational:"📚"};

async function loadServerTemplates() {
  const host = $("serverTemplatesRoot");
  if (!host || !state.guild) return;
  host.innerHTML = '<div class="setting-card">جارٍ تحميل القوالب والنسخ الاحتياطية...</div>';
  try {
    const data = await api("/guilds/" + encodeURIComponent(state.guild.id) + "/templates");
    templateCatalog = data.templates || {};
    templateBackups = data.backups || [];
    renderServerTemplatesPage();
  } catch (error) {
    host.innerHTML = '<div class="setting-card template-error"><h3>تعذر تحميل قوالب السيرفر</h3><p>' + esc(error.message) + '</p><button id="retryServerTemplates" class="primary-action">إعادة المحاولة</button></div>';
    const retry = $("retryServerTemplates");
    if (retry) retry.onclick = loadServerTemplates;
  }
}

function templateChannelOptions(selected) {
  const rows = (state.resources.channels || []).filter(c => c.type === 0 || c.type === 5);
  return '<option value="">الاحتفاظ بالقناة الحالية</option>' + rows.map(c =>
    '<option value="' + esc(c.id) + '"' + (String(selected || "") === String(c.id) ? " selected" : "") + '> #' + esc(c.name) + '</option>'
  ).join("");
}

function templateRoleOptions() {
  const rows = state.resources.roles || [];
  return '<option value="keep">الاحتفاظ بالرتبة الحالية</option><option value="none">تعطيل الرتبة التلقائية</option>' + rows.map(r =>
    '<option value="' + esc(r.id) + '">' + esc(r.name) + '</option>'
  ).join("");
}

function renderServerTemplatesPage() {
  const host = $("serverTemplatesRoot");
  if (!host) return;
  const currentRole = state.config?.roles?.autorole_id || "";
  const currentWelcomeChannel = state.config?.welcome?.channel_id || "";
  const currentLogChannel = state.config?.moderation?.log_channel_id || "";
  const cards = Object.entries(templateCatalog).map(([id, item]) =>
    '<button type="button" class="template-choice ' + (selectedTemplateId === id ? "is-selected" : "") + '" data-template-choice="' + esc(id) + '">' +
      '<span class="template-choice-icon">' + (templateIcons[id] || "✦") + '</span><span><strong>' + esc(item.name) + '</strong><small>' + esc(item.description) + '</small></span>' +
      '<span class="template-choice-check">' + (selectedTemplateId === id ? "✓" : "○") + '</span></button>'
  ).join("");
  const sectionRows = Object.entries(templateLabels).map(([id, label]) =>
    '<label class="template-section-option"><input type="checkbox" data-template-section="' + id + '"' + (selectedTemplateSections.includes(id) ? " checked" : "") + '><span>' + label + '</span></label>'
  ).join("");
  const backups = templateBackups.length ? templateBackups.map(item =>
    '<div class="template-backup-row"><div><strong>' + esc(templateCatalog[item.template_id]?.name || item.template_id) + '</strong><small>' +
    esc(new Date(item.created_at * 1000).toLocaleString("ar-EG")) + ' · ' + esc((item.sections || []).map(s => templateLabels[s] || s).join("، ")) +
    (item.restored ? ' · تمت الاستعادة' : '') + '</small></div>' +
    (item.restored ? '<span class="template-restored">مستعادة</span>' : '<button type="button" class="template-undo-small" data-template-rollback="' + esc(item.id) + '">تراجع</button>') +
    '</div>'
  ).join("") : '<p class="template-muted">لا توجد نسخ احتياطية حتى الآن.</p>';

  host.innerHTML =
    '<div class="template-intro"><div><span class="eyebrow">COSMIC GALAXY / QUICK SETUP</span><h3>اختار شكل مجرتك</h3><p>القالب يجهّز إعدادات البوت فقط. لن ينشئ أو يحذف قنوات أو رتب Discord.</p></div><span class="template-orbit">✦</span></div>' +
    '<div class="template-layout"><section class="template-main">' +
      '<div class="template-card"><h3>١. اختار القالب</h3><div class="template-choices">' + cards + '</div></div>' +
      '<div class="template-card"><h3>٢. اختار الأجزاء التي تريد تطبيقها</h3><div class="template-sections">' + sectionRows + '</div></div>' +
      '<div class="template-card"><h3>٣. اربط إعدادات السيرفر الحالية</h3><p class="template-muted">اختار القنوات والرتب الموجودة بالفعل. ترك الاختيار كما هو يحافظ على القيمة الحالية.</p>' +
        '<div class="template-mappings">' +
          '<div class="field"><label>قناة الترحيب</label><select id="templateWelcomeChannel">' + templateChannelOptions(currentWelcomeChannel) + '</select></div>' +
          '<div class="field"><label>رتبة Autorole</label><select id="templateAutorole">' + templateRoleOptions() + '</select></div>' +
          '<div class="field"><label>قناة سجلات الإشراف</label><select id="templateLogChannel">' + templateChannelOptions(currentLogChannel) + '</select></div>' +
        '</div></div>' +
      '<div class="template-actions"><button id="previewServerTemplate" class="primary-action" type="button">معاينة قبل التطبيق</button><small>لن يتم تغيير أي إعداد قبل تأكيدك.</small></div>' +
      '<div id="templatePreviewPanel"></div>' +
    '</section><aside class="template-side"><div class="template-card template-safety"><span class="template-safety-icon">🛡️</span><h3>حماية إعداداتك</h3><p>قبل التطبيق، نحفظ نسخة من كل جزء اخترته. تقدر ترجع لها بزر «تراجع» حتى بعد مغادرة الصفحة.</p><ul><li>المعاينة لا تغيّر شيئًا</li><li>النسخة الاحتياطية تُحفظ أولًا</li><li>التراجع يعيد القيم السابقة فقط</li></ul></div>' +
      '<div class="template-card"><div class="template-backups-head"><h3>النسخ الاحتياطية</h3><button id="refreshTemplateBackups" type="button">تحديث</button></div><div class="template-backup-list">' + backups + '</div></div></aside></div>';

  host.querySelectorAll("[data-template-choice]").forEach(button => button.onclick = () => {
    selectedTemplateId = button.dataset.templateChoice;
    activeTemplatePreview = null;
    renderServerTemplatesPage();
  });
  host.querySelectorAll("[data-template-section]").forEach(input => input.onchange = () => {
    selectedTemplateSections = Array.from(host.querySelectorAll("[data-template-section]:checked")).map(x => x.dataset.templateSection);
    activeTemplatePreview = null;
    const panel = $("templatePreviewPanel");
    if (panel) panel.innerHTML = "";
  });
  $("previewServerTemplate").onclick = previewSelectedServerTemplate;
  ["templateWelcomeChannel", "templateAutorole", "templateLogChannel"].forEach(id => {
    const control = $(id);
    if (control) control.onchange = () => { activeTemplatePreview = null; const panel = $("templatePreviewPanel"); if (panel) panel.innerHTML = ""; };
  });
  $("refreshTemplateBackups").onclick = loadServerTemplates;
  host.querySelectorAll("[data-template-rollback]").forEach(button => button.onclick = () => rollbackServerTemplate(button.dataset.templateRollback));
  if (lastTemplateBackupId) showTemplateUndo(lastTemplateBackupId);
}

async function previewSelectedServerTemplate() {
  const button = $("previewServerTemplate");
  const panel = $("templatePreviewPanel");
  if (!selectedTemplateSections.length) {
    notice("اختار جزءًا واحدًا على الأقل لتطبيقه.", "error");
    return;
  }
  button.disabled = true;
  button.textContent = "جارٍ تجهيز المعاينة...";
  panel.innerHTML = '<div class="template-card">جارٍ مقارنة الإعدادات الحالية بالقالب...</div>';
  try {
    const data = await api("/guilds/" + encodeURIComponent(state.guild.id) + "/templates/preview", {
      method: "POST",
      body: JSON.stringify({
        template_id: selectedTemplateId,
        sections: selectedTemplateSections,
        mappings: {
          welcome_channel_id: $("templateWelcomeChannel").value,
          autorole_id: $("templateAutorole").value,
          log_channel_id: $("templateLogChannel").value
        }
      })
    });
    activeTemplatePreview = data;
    renderTemplatePreview(data);
  } catch (error) {
    activeTemplatePreview = null;
    panel.innerHTML = '<div class="template-card template-error"><strong>تعذر إنشاء المعاينة</strong><p>' + esc(error.message) + '</p></div>';
  } finally {
    button.disabled = false;
    button.textContent = "معاينة قبل التطبيق";
  }
}

function templateChannelName(id) {
  if (!id) return "غير محددة";
  const channel = (state.resources.channels || []).find(x => String(x.id) === String(id));
  return channel ? "#" + channel.name : "قناة غير موجودة (" + id + ")";
}
function templateRoleName(id) {
  if (!id) return "لا توجد رتبة تلقائية";
  const role = (state.resources.roles || []).find(x => String(x.id) === String(id));
  return role ? role.name : "رتبة غير معروفة (" + id + ")";
}
function templateBool(value) { return value ? "مفعّل" : "متوقف"; }
function templateSectionLines(section, value, before) {
  if (!value) return '<p class="template-muted">لا توجد إعدادات محفوظة؛ سيستخدم البوت القيم الافتراضية.</p>';
  if (section === "welcome") return '<p><b>الحالة:</b> ' + templateBool(value.enabled) + '</p><p><b>القناة:</b> ' + esc(templateChannelName(value.channel_id)) + '</p><p><b>الرسالة:</b> ' + esc(value.message || "—") + '</p>';
  if (section === "roles") return '<p><b>Autorole:</b> ' + esc(templateRoleName(value.autorole_id)) + '</p>';
  if (section === "levels") return '<p><b>النظام:</b> ' + templateBool(value.enabled) + '</p><p><b>XP لكل رسالة:</b> ' + esc(value.xp_min) + '–' + esc(value.xp_max) + '</p><p><b>فترة الانتظار:</b> ' + esc(value.cooldown_seconds) + ' ثانية</p><p><b>إعلان المستوى:</b> ' + templateBool(value.announce_level_up) + '</p>';
  if (section === "moderation") { const logId = value.log_channel_id || before?.community_modlog?.value?.channel_id || ""; return '<p><b>قناة السجلات:</b> ' + esc(templateChannelName(logId)) + '</p><p><b>مكافحة السبام:</b> ' + templateBool(value.anti_spam) + '</p><p><b>مكافحة الروابط:</b> ' + templateBool(value.anti_link) + '</p><p><b>مكافحة منشن السبام:</b> ' + templateBool(value.anti_mention_spam) + '</p>'; }
  return "";
}
function templateBeforeValue(section, before) {
  if (section === "levels") return before.levels?.exists ? before.levels.value : null;
  if (section === "moderation") {
    const saved = before.config_sections?.moderation?.exists ? before.config_sections.moderation.value : {};
    return { ...(saved || {}), log_channel_id: saved?.log_channel_id || before.community_modlog?.value?.channel_id || "" };
  }
  return before.config_sections?.[section]?.exists ? before.config_sections[section].value : null;
}
function renderTemplatePreview(data) {
  const panel = $("templatePreviewPanel");
  if (!panel) return;
  const rows = data.sections.map(section => {
    const oldValue = templateBeforeValue(section, data.before);
    const newValue = data.after[section];
    return '<div class="template-diff-row"><h4>' + esc(templateLabels[section]) + '</h4><div class="template-before-after">' +
      '<div class="template-before"><span>قبل</span>' + templateSectionLines(section, oldValue, true) + '</div>' +
      '<div class="template-after"><span>بعد</span>' + templateSectionLines(section, newValue, false) + '</div></div></div>';
  }).join("");
  panel.innerHTML = '<div class="template-preview"><div class="template-preview-head"><div><span class="eyebrow">PREVIEW / BEFORE & AFTER</span><h3>راجع التغييرات قبل التطبيق</h3><p>سيتم حفظ نسخة احتياطية تلقائيًا قبل تنفيذ هذه الأجزاء فقط.</p></div><span class="template-preview-count">' + data.sections.length + ' أجزاء</span></div>' +
    rows + '<div class="template-apply-row"><button id="applyServerTemplate" class="primary-action" type="button">تأكيد وتطبيق القالب</button><button id="cancelServerTemplatePreview" class="secondary-action" type="button">إلغاء المعاينة</button></div></div>';
  $("applyServerTemplate").onclick = applyPreviewedServerTemplate;
  $("cancelServerTemplatePreview").onclick = () => { activeTemplatePreview = null; panel.innerHTML = ""; };
}

async function applyPreviewedServerTemplate() {
  if (!activeTemplatePreview?.preview_id) return;
  const button = $("applyServerTemplate");
  button.disabled = true;
  button.textContent = "جارٍ حفظ النسخة الاحتياطية والتطبيق...";
  try {
    const result = await api("/guilds/" + encodeURIComponent(state.guild.id) + "/templates/apply", {
      method: "POST", body: JSON.stringify({ preview_id: activeTemplatePreview.preview_id })
    });
    lastTemplateBackupId = result.backup_id;
    activeTemplatePreview = null;
    notice(result.message || "تم تطبيق القالب.", "ok");
    await loadGuildConfig();
    await loadServerTemplates();
    showTemplateUndo(lastTemplateBackupId);
  } catch (error) {
    notice("لم يتم تطبيق القالب: " + error.message, "error");
    button.disabled = false;
    button.textContent = "تأكيد وتطبيق القالب";
  }
}

function showTemplateUndo(backupId) {
  const host = $("serverTemplatesRoot");
  if (!host || !backupId) return;
  let bar = $("templateUndoBar");
  if (!bar) {
    bar = document.createElement("div");
    bar.id = "templateUndoBar";
    bar.className = "template-undo-bar";
    host.prepend(bar);
  }
  bar.innerHTML = '<span>تم تطبيق القالب. تقدر ترجع إعداداتك السابقة.</span><button type="button" class="secondary-action" id="undoLastTemplate">↶ تراجع</button>';
  $("undoLastTemplate").onclick = () => rollbackServerTemplate(backupId);
}
async function rollbackServerTemplate(backupId) {
  if (!confirm("هل تريد استعادة الإعدادات التي كانت موجودة قبل تطبيق القالب؟")) return;
  try {
    const result = await api("/guilds/" + encodeURIComponent(state.guild.id) + "/templates/rollback", {
      method: "POST", body: JSON.stringify({ backup_id: backupId })
    });
    if (lastTemplateBackupId === backupId) lastTemplateBackupId = null;
    activeTemplatePreview = null;
    notice(result.message || "تم التراجع عن القالب.", "ok");
    await loadGuildConfig();
    await loadServerTemplates();
  } catch (error) {
    notice("تعذر التراجع: " + error.message, "error");
  }
}
