// 学习管理首页逻辑：今日任务、打卡计时、24 周地图、阶段、复盘、资料库、项目、AI 助教、备份
const state = {
  code: "",
  student: null,
  stats: null,
  weeks: [],
  stages: [],
  today: null,
  activeDate: "",
  messages: [],
  sessions: [],
  sessionId: null,
  pendingSuggestion: null,
  timers: {},
};

const $ = (id) => document.getElementById(id);
const PRIORITY_LABEL = { high: "高优先级", mid: "中优先级", low: "低优先级" };
const SLOT_LABEL = { morning: "上午", afternoon: "下午", evening: "晚自习" };
const STAGE_LABEL = { 1: "第一阶段", 2: "第二阶段", 3: "第三阶段" };

function escapeHtml(text) {
  return String(text || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

async function api(path, options = {}) {
  const headers = options.headers || {};
  headers["X-Student-Code"] = state.code;
  if (options.body && typeof options.body === "string") {
    headers["Content-Type"] = "application/json";
  }
  const response = await fetch(path, { ...options, headers });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || data.message || "请求失败");
  }
  return data;
}

/* ---------------- 初始化 ---------------- */
function resolveCode() {
  const params = new URLSearchParams(window.location.search);
  const fromUrl = (params.get("code") || "").trim().toUpperCase();
  const fromStore = (localStorage.getItem("study_code") || "").trim().toUpperCase();
  return fromUrl || fromStore;
}

function askCode() {
  openModal("输入身份码", `
    <p>请输入你的匿名身份码，继续查看学习数据。</p>
    <input type="text" id="ask-code" placeholder="例如 LXAB12CD" style="margin-top:10px" />
    <div class="log-actions"><button class="primary-btn" id="ask-ok">进入</button></div>
    <p class="muted">没有身份码？<a href="/">回首页生成学习计划</a></p>
  `);
  $("ask-ok").addEventListener("click", () => {
    const code = $("ask-code").value.trim().toUpperCase();
    if (!code) return;
    localStorage.setItem("study_code", code);
    window.location.href = `/learn?code=${code}`;
  });
}

async function init() {
  state.code = resolveCode();
  if (!state.code) {
    askCode();
    return;
  }
  try {
    await loadBootstrap();
  } catch (error) {
    askCode();
    console.warn(error.message);
  }
  bindTabs();
  bindTodayEvents();
  bindReviewEvents();
  bindResourceEvents();
  bindProjectEvents();
  bindChatEvents();
  bindPlanSuggestionEvents();
  bindBackupEvents();
}

async function loadBootstrap() {
  const data = await api("/api/bootstrap");
  state.student = data.student;
  state.stats = data.stats;
  state.weeks = data.weeks;
  state.stages = data.stages;
  state.activeDate = data.stats.today;
  state.today = {
    date: data.stats.today,
    tasks: data.today_tasks,
    completion: 0,
    high_completion: 0,
    manual_minutes: data.today_log.manual_minutes,
    note: data.today_log.note,
    review_id: data.today_review_id,
  };
  $("code-chip").textContent = "身份码 " + state.code;
  renderHeader();
  renderToday(state.today);
  renderWeekMap();
  renderStages();
  renderReminderBanner();
  $("btn-reminder-quick").textContent = state.student.reminder_enabled ? "关闭提醒" : "开启提醒";
  $("manual-minutes").value = state.today.manual_minutes || "";
  $("manual-note").value = state.today.note || "";
  $("review-hint").textContent = state.today.review_id ? "今日复盘已生成" : "";
  loadReviews();
  loadResources();
  loadProjects();
  loadAIStatus();
  loadAISessions();
  loadMessages();
  renderIdentity();
  loadSettings();
  loadDayStats(state.activeDate);
}

function renderHeader() {
  const stats = state.stats;
  const ring = $("pct-ring");
  ring.style.setProperty("--val", stats.overall_completion);
  $("pct-text").textContent = stats.overall_completion + "%";
  $("greeting").textContent = `你好，${state.student.name}`;
  $("stage-line").textContent =
    `${STAGE_LABEL[stats.stage_no]} · 第 ${stats.current_week} 周 · 总体完成率 ${stats.overall_completion}% · ` +
    `高优先级完成率 ${stats.high_completion}%`;
  $("stat-stage").textContent = STAGE_LABEL[stats.stage_no];
  $("stat-week").textContent = `第 ${stats.current_week} 周`;
  $("stat-days").textContent = stats.study_days + " 天";
  $("stat-streak").textContent = stats.streak + " 天";
}

function renderReminderBanner() {
  const banner = $("reminder-banner");
  if (!state.student.reminder_enabled) {
    banner.classList.add("hidden");
    return;
  }
  const tasks = state.today.tasks || [];
  const cycle = tasks.length ? tasks[0].cycle_day : 0;
  const undoneHigh = tasks.filter((t) => !t.done && t.priority === "high" && !t.is_optional);
  let text = "";
  if (cycle === 3) {
    text = "今天是弹性自习/休息日，不强制打卡，可选择性复习。";
  } else if (cycle) {
    text = `今天是上课日，按 ${state.student.reminder_time} 开始学习更稳。`;
    if (undoneHigh.length) text += ` 还有 ${undoneHigh.length} 项高优先级任务未完成。`;
  }
  banner.textContent = text;
  banner.classList.toggle("hidden", !text);
}

/* ---------------- 今日任务 ---------------- */
function renderToday(day) {
  const list = $("today-tasks");
  $("today-date").textContent = day.date;
  $("today-completion").textContent = (day.completion || 0) + "%";
  $("today-high").textContent = (day.high_completion || 0) + "%";
  const minutes = (day.tasks || []).reduce((sum, t) => sum + (t.minutes || 0), 0) + (day.manual_minutes || 0);
  $("today-minutes").textContent = minutes;

  if (!day.tasks || !day.tasks.length) {
    list.innerHTML = `<li class="item"><p class="item-sub">这一天不在 24 周计划范围内，或还没有任务。</p></li>`;
    return;
  }

  list.innerHTML = day.tasks
    .map((task) => {
      const tags = [
        task.is_optional ? `<span class="tag optional">可选复习</span>` : "",
        task.cycle_day === 3 ? `<span class="tag optional">自习日</span>` : "",
      ].join("");
      return `
      <li class="task-item ${task.done ? "done" : ""}" data-id="${task.id}">
        <label class="task-check">
          <input type="checkbox" data-action="toggle" ${task.done ? "checked" : ""} />
          <span class="check-mark" aria-hidden="true"></span>
        </label>
        <div class="task-main">
          <div class="task-title-row">
            <span class="prio ${task.priority}" title="${PRIORITY_LABEL[task.priority]}"></span>
            <span class="task-title">${escapeHtml(task.title)}</span>
            ${tags}
          </div>
          <p class="task-desc">${escapeHtml(task.description)}</p>
          <div class="task-meta">
            <span class="chip">${SLOT_LABEL[task.slot] || task.slot}</span>
            <span class="chip">第 ${task.week_no} 周 · 第 ${task.day_no} 天</span>
            <span class="chip">累计 ${task.minutes || 0} 分钟</span>
            ${task.done_date ? `<span class="chip ok">完成于 ${task.done_date}</span>` : ""}
            ${task.note ? `<span class="chip note" title="${escapeHtml(task.note)}">备注</span>` : ""}
          </div>
          <div class="task-actions">
            <button class="mini-action" data-action="timer" data-state="idle">开始计时</button>
            <button class="mini-action" data-action="note">心得笔记</button>
            <button class="mini-action" data-action="tutor">AI 辅导</button>
            ${!task.done && !task.is_optional ? `<button class="mini-action warn" data-action="postpone">调整至明日</button>` : ""}
          </div>
        </div>
      </li>`;
    })
    .join("");
}

function currentTask(taskId) {
  return (state.today.tasks || []).find((t) => t.id === Number(taskId));
}

function bindTodayEvents() {
  $("today-tasks").addEventListener("click", async (event) => {
    const btn = event.target.closest("[data-action]");
    if (!btn) return;
    const item = event.target.closest(".task-item");
    if (!item) return;
    const taskId = Number(item.dataset.id);
    const action = btn.dataset.action;
    const task = currentTask(taskId);

    if (action === "timer") {
      toggleTimer(taskId, btn);
    } else if (action === "note") {
      openNoteModal(task);
    } else if (action === "tutor") {
      await tutorTask(task);
    } else if (action === "postpone") {
      await postponeTask(task);
    }
  });

  $("today-tasks").addEventListener("change", async (event) => {
    if (event.target.dataset.action !== "toggle") return;
    const item = event.target.closest(".task-item");
    const taskId = Number(item.dataset.id);
    try {
      await api(`/api/tasks/${taskId}`, {
        method: "PATCH",
        body: JSON.stringify({ done: event.target.checked }),
      });
      await refreshDay();
      await refreshStats();
    } catch (error) {
      alert(error.message);
    }
  });

  $("btn-prev-day").addEventListener("click", () => shiftDay(-1));
  $("btn-next-day").addEventListener("click", () => shiftDay(1));
  $("btn-today").addEventListener("click", () => {
    loadDayStats(state.stats.today).catch((error) => alert(error.message));
  });
  $("btn-save-log").addEventListener("click", saveLog);
}

function shiftDay(delta) {
  // 不能用 toISOString（UTC 时区会导致日期整体倒退一天）
  const base = parseDate(state.activeDate);
  base.setDate(base.getDate() + delta);
  loadDayStats(formatDate(base)).catch((error) => alert(error.message));
}

function parseDate(value) {
  const [year, month, day] = value.split("-").map(Number);
  return new Date(year, month - 1, day);
}

function formatDate(dateObj) {
  const month = String(dateObj.getMonth() + 1).padStart(2, "0");
  const day = String(dateObj.getDate()).padStart(2, "0");
  return `${dateObj.getFullYear()}-${month}-${day}`;
}

async function loadDayStats(dateStr) {
  const day = await api(`/api/day?date=${dateStr}`);
  state.activeDate = dateStr;
  state.today = {
    ...day,
    manual_minutes: day.manual_minutes || 0,
    note: day.note || "",
  };
  renderToday(day);
  $("manual-minutes").value = day.manual_minutes || "";
  $("manual-note").value = day.note || "";
  $("review-hint").textContent = day.review_id ? "当日复盘已生成" : "";
  renderReviewDashboard(day);
  if (dateStr === state.stats.today) {
    renderReminderBanner();
  }
}

async function refreshDay() {
  await loadDayStats(state.activeDate);
}

async function refreshStats() {
  const data = await api("/api/bootstrap");
  state.stats = data.stats;
  renderHeader();
}

function openNoteModal(task) {
  openModal("学习心得 / 笔记", `
    <p class="muted">${escapeHtml(task.title)}</p>
    <textarea id="note-text" rows="5" placeholder="记录心得、问题或解决方式">${escapeHtml(task.note || "")}</textarea>
    <div class="log-actions"><button class="primary-btn" id="note-save">保存</button></div>
  `);
  $("note-save").addEventListener("click", async () => {
    try {
      await api(`/api/tasks/${task.id}`, {
        method: "PATCH",
        body: JSON.stringify({ note: $("note-text").value }),
      });
      closeModal();
      await refreshDay();
    } catch (error) {
      alert(error.message);
    }
  });
}

async function tutorTask(task) {
  openModal("AI 任务辅导", `<p class="muted">正在生成辅导内容…</p>`);
  try {
    const data = await api(`/api/tasks/${task.id}/tutoring`, { method: "POST" });
    $("modal-body").textContent = data.message.content;
  } catch (error) {
    $("modal-body").textContent = "生成失败：" + error.message;
  }
}

async function postponeTask(task) {
  const ok = window.confirm(
    "调整规则：原计划任务保留不删除，系统会在明天新增一条补充任务，并在原任务上记录调整说明。是否继续？"
  );
  if (!ok) return;
  try {
    await api(`/api/tasks/${task.id}/postpone`, { method: "POST" });
    alert("已调整：原任务保留，明日新增补充任务。");
    await refreshDay();
  } catch (error) {
    alert(error.message);
  }
}

async function saveLog() {
  try {
    const minutes = Number($("manual-minutes").value || 0);
    await api("/api/study-log", {
      method: "POST",
      body: JSON.stringify({
        date: state.activeDate,
        minutes,
        note: $("manual-note").value,
      }),
    });
    await refreshDay();
    await refreshStats();
    $("review-hint").textContent = "学习记录已保存";
  } catch (error) {
    alert(error.message);
  }
}

/* ---------------- 计时器 ---------------- */
function toggleTimer(taskId, button) {
  const timer = state.timers[taskId];
  if (timer && timer.interval) {
    clearInterval(timer.interval);
    const seconds = timer.seconds + Math.floor((Date.now() - timer.startedAt) / 1000);
    delete state.timers[taskId];
    button.textContent = "开始计时";
    if (seconds >= 60) {
      api(`/api/tasks/${taskId}/time`, {
        method: "POST",
        body: JSON.stringify({ seconds }),
      })
        .then(() => {
          refreshDay();
          refreshStats();
        })
        .catch((error) => alert(error.message));
    } else {
      alert("本次计时不足 1 分钟，未记录。");
    }
    return;
  }
  const startedAt = Date.now();
  const interval = setInterval(() => {
    const total = Math.floor((Date.now() - startedAt) / 1000);
    button.textContent = "结束 " + formatDuration(total);
  }, 1000);
  state.timers[taskId] = { startedAt, seconds: 0, interval };
  button.textContent = "结束 00:00";
}

function formatDuration(seconds) {
  const m = String(Math.floor(seconds / 60)).padStart(2, "0");
  const s = String(seconds % 60).padStart(2, "0");
  return `${m}:${s}`;
}

/* ---------------- 24 周地图 ---------------- */
function renderWeekMap() {
  const map = $("week-map");
  map.innerHTML = state.weeks
    .map((week) => {
      const current = week.status === "进行中" ? " current" : "";
      return `
      <div class="week-card${current}" data-week="${week.week_no}">
        <div class="week-no">第 ${week.week_no} 周 · ${STAGE_LABEL[week.stage_no]}</div>
        <div class="week-topic">${escapeHtml(week.topic)}</div>
        <div class="bar"><i style="width:${week.completion}%"></i></div>
        <div class="week-foot"><span>${week.status}</span><span>${week.completion}%</span></div>
      </div>`;
    })
    .join("");
  map.querySelectorAll(".week-card").forEach((card) => {
    card.addEventListener("click", () => openWeek(Number(card.dataset.week)));
  });
}

async function openWeek(weekNo) {
  openModal(`第 ${weekNo} 周详情`, `<p class="muted">加载中…</p>`);
  try {
    const data = await api(`/api/weeks/${weekNo}`);
    const lines = [];
    lines.push(`<p><b>本周主题：</b>${escapeHtml(data.week.topic)}</p>`);
    lines.push(`<p><b>本周目标：</b>${escapeHtml(data.week.goal)}</p>`);
    lines.push(`<p><b>关键知识点：</b>${escapeHtml(data.week.key_points)}</p>`);
    data.days.forEach((day) => {
      lines.push(`<hr /><p><b>第 ${day.day_no} 天</b>（${day.date}）${day.cycle_day === 3 ? " · 自习/休息日" : ""}</p>`);
      day.tasks.forEach((task) => {
        lines.push(
          `<div class="item"><div class="item-head"><span class="item-title">${task.done ? "✅ " : ""}${escapeHtml(
            task.title
          )}</span><span class="tag ${task.priority}">${PRIORITY_LABEL[task.priority]}</span></div>
           <p class="item-sub">${escapeHtml(task.description)}</p></div>`
        );
      });
    });
    $("modal-body").innerHTML = lines.join("");
  } catch (error) {
    $("modal-body").textContent = error.message;
  }
}

/* ---------------- 阶段 ---------------- */
function renderStages() {
  const box = $("stage-timeline");
  box.innerHTML = state.stages
    .map(
      (stage) => `
    <div class="stage-item">
      <h3>${escapeHtml(stage.title)}</h3>
      <p class="stage-meta">第 ${stage.start_week}-${stage.end_week} 周 · 完成度 ${stage.week_progress}%${
        stage.assessment_passed ? " · 阶段考核已通过" : ""
      }</p>
      <div class="bar"><i style="width:${stage.week_progress}%"></i></div>
      <p>${escapeHtml(stage.goal)}</p>
      <ul>${stage.key_points.map((point) => `<li>${escapeHtml(point)}</li>`).join("")}</ul>
      <p class="stage-meta">阶段项目：${escapeHtml(stage.project)}</p>
      <p class="stage-meta">预期成果：${escapeHtml(stage.outcome)}</p>
    </div>`
    )
    .join("");
}

/* ---------------- 复盘 ---------------- */
function renderReviewDashboard(day) {
  const box = $("review-dashboard");
  if (!box) return;
  const minutes = (day.tasks || []).reduce((sum, t) => sum + (t.minutes || 0), 0) + (day.manual_minutes || 0);
  const streak = state.stats ? state.stats.streak : 0;
  const mastery = Math.min(100, Math.round(((day.completion || 0) + (day.high_completion || 0)) / 2));
  box.innerHTML = `
    <div><span>${minutes}</span><label>学习时长（分钟）</label></div>
    <div><span>${day.completion || 0}%</span><label>任务完成率</label></div>
    <div><span>${day.high_completion || 0}%</span><label>高优先级完成率</label></div>
    <div><span>${mastery}%</span><label>知识掌握程度</label></div>
    <div><span>${streak}</span><label>连续学习天数</label></div>`;
}

async function loadReviews() {
  try {
    const data = await api("/api/reviews");
    const box = $("review-list");
    if (!data.reviews.length) {
      box.innerHTML = `<p class="muted">还没有复盘记录，结束今天的学习后点击「生成复盘」。</p>`;
      return;
    }
    box.innerHTML = data.reviews
      .map(
        (review) => `
      <div class="item">
        <div class="item-head">
          <span class="item-title">${review.date} 复盘</span>
          <span class="muted">完成率 ${review.stats.completion || 0}% · ${review.stats.minutes || 0} 分钟</span>
        </div>
        <div class="item-actions">
          <button class="ghost-btn" data-review="${review.id}">查看详情</button>
        </div>
      </div>`
      )
      .join("");
    box.querySelectorAll("[data-review]").forEach((btn) => {
      btn.addEventListener("click", () => openReview(Number(btn.dataset.review)));
    });
  } catch (error) {
    console.warn(error.message);
  }
}

async function openReview(reviewId) {
  openModal("学习复盘", `<p class="muted">加载中…</p>`);
  try {
    const data = await api(`/api/reviews/${reviewId}`);
    const stats = data.review.stats || {};
    $("modal-body").innerHTML = `
      <div class="review-dashboard">
        <div><span>${stats.minutes || 0}</span><label>学习时长（分钟）</label></div>
        <div><span>${stats.completion || 0}%</span><label>任务完成率</label></div>
        <div><span>${stats.high_completion || 0}%</span><label>高优先级完成率</label></div>
        <div><span>${stats.streak || 0}</span><label>连续学习天数</label></div>
      </div>
      <div class="rich-text">${escapeHtml(data.review.content)}</div>`;
  } catch (error) {
    $("modal-body").textContent = error.message;
  }
}

function bindReviewEvents() {
  $("btn-review").addEventListener("click", async () => {
    const ok = window.confirm("将根据今天的数据生成复盘报告，是否继续？");
    if (!ok) return;
    try {
      const data = await api("/api/reviews/generate", {
        method: "POST",
        body: JSON.stringify({ date: state.activeDate }),
      });
      $("review-hint").textContent = "复盘已生成，可在「学习复盘」查看";
      await loadReviews();
      openReview(data.review.id);
    } catch (error) {
      alert(error.message);
    }
  });
}

/* ---------------- 资料库 ---------------- */
async function loadResources(search = "") {
  try {
    const data = await api(`/api/resources${search ? "?search=" + encodeURIComponent(search) : ""}`);
    const box = $("res-list");
    if (!data.resources.length) {
      box.innerHTML = `<p class="muted">资料库为空，先添加一条资料或上传一个文件。</p>`;
      return;
    }
    box.innerHTML = data.resources
      .map(
        (res) => `
      <div class="item">
        <div class="item-head">
          <span class="item-title">${escapeHtml(res.title)}</span>
          <span class="muted">${res.type} · ${res.stage_no ? "阶段 " + res.stage_no : "通用"} · ${escapeHtml(res.domain)}</span>
        </div>
        <p class="item-sub">${escapeHtml(res.note || "")}${res.tags ? "　标签：" + escapeHtml(res.tags) : ""}</p>
        <div class="item-actions">
          ${res.url ? `<a class="ghost-btn link-btn" href="${res.url}" target="_blank">打开</a>` : ""}
          <button class="ghost-btn" data-del-res="${res.id}">删除</button>
        </div>
      </div>`
      )
      .join("");
    box.querySelectorAll("[data-del-res]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!window.confirm("确认删除该资料？")) return;
        await api(`/api/resources/${btn.dataset.delRes}`, { method: "DELETE" });
        loadResources($("res-search").value.trim());
      });
    });
  } catch (error) {
    console.warn(error.message);
  }
}

function bindResourceEvents() {
  $("btn-add-resource").addEventListener("click", async () => {
    const title = $("res-title").value.trim();
    if (!title) return alert("请填写资料标题");
    try {
      await api("/api/resources", {
        method: "POST",
        body: JSON.stringify({
          title,
          type: $("res-type").value,
          stage_no: Number($("res-stage").value),
          domain: $("res-domain").value.trim() || "通用",
          url: $("res-url").value.trim(),
          tags: $("res-tags").value.trim(),
          note: $("res-note").value.trim(),
        }),
      });
      ["res-title", "res-domain", "res-url", "res-tags", "res-note"].forEach((id) => ($(id).value = ""));
      loadResources();
    } catch (error) {
      alert(error.message);
    }
  });

  $("btn-upload").addEventListener("click", async () => {
    const file = $("res-file").files[0];
    if (!file) return alert("请选择要上传的文件");
    const form = new FormData();
    form.append("file", file);
    form.append("stage_no", $("res-stage").value);
    form.append("domain", $("res-domain").value.trim() || "通用");
    try {
      await api("/api/upload", { method: "POST", body: form });
      $("res-file").value = "";
      loadResources();
    } catch (error) {
      alert(error.message);
    }
  });

  $("btn-search-res").addEventListener("click", () => loadResources($("res-search").value.trim()));
}

/* ---------------- 项目 ---------------- */
async function loadProjects() {
  try {
    const data = await api("/api/projects");
    const box = $("proj-list");
    if (!data.projects.length) {
      box.innerHTML = `<p class="muted">还没有项目，点击「获取 AI 推荐」选择毕业项目。</p>`;
    } else {
      box.innerHTML = data.projects
        .map(
          (project) => `
        <div class="item">
          <div class="item-head">
            <span class="item-title">${escapeHtml(project.name)}</span>
            <span class="muted">阶段 ${project.stage_no} · ${project.status}</span>
          </div>
          <p class="item-sub">${escapeHtml(project.intro)}${project.tech_stack ? "\n技术栈：" + escapeHtml(project.tech_stack) : ""}</p>
          <div class="item-actions">
            <select data-proj-status="${project.id}">
              <option value="planned"${project.status === "planned" ? " selected" : ""}>规划中</option>
              <option value="doing"${project.status === "doing" ? " selected" : ""}>开发中</option>
              <option value="done"${project.status === "done" ? " selected" : ""}>已完成</option>
            </select>
            <button class="ghost-btn" data-del-proj="${project.id}">删除</button>
          </div>
          ${project.ai_review ? `<div class="rich-text">${escapeHtml(project.ai_review)}</div>` : ""}
        </div>`
        )
        .join("");
      box.querySelectorAll("[data-proj-status]").forEach((select) => {
        select.addEventListener("change", async () => {
          try {
            await api(`/api/projects/${select.dataset.projStatus}`, {
              method: "PATCH",
              body: JSON.stringify({ status: select.value }),
            });
            loadProjects();
            loadPortfolio();
          } catch (error) {
            alert(error.message);
          }
        });
      });
      box.querySelectorAll("[data-del-proj]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          if (!window.confirm("确认删除该项目？")) return;
          await api(`/api/projects/${btn.dataset.delProj}`, { method: "DELETE" });
          loadProjects();
          loadPortfolio();
        });
      });
    }
    loadPortfolio();
  } catch (error) {
    console.warn(error.message);
  }
}

async function loadPortfolio() {
  const data = await api("/api/portfolio");
  $("portfolio").innerHTML = data.projects.length
    ? data.projects
        .map(
          (project) => `
      <div class="item">
        <div class="item-head"><span class="item-title">${escapeHtml(project.name)}</span>
        <span class="muted">阶段 ${project.stage_no} · ${project.status === "done" ? "已完成" : "进行中"}</span></div>
        <p class="item-sub">${escapeHtml(project.intro)}</p>
        <p class="item-sub">${escapeHtml(project.tech_stack || "")}${project.repo_url ? " · " + escapeHtml(project.repo_url) : ""}</p>
      </div>`
        )
        .join("")
    : `<p class="muted">暂无作品，完成项目后会出现在作品集。</p>`;
}

function bindProjectEvents() {
  $("btn-load-recs").addEventListener("click", async () => {
    try {
      const data = await api(`/api/projects/recommendations?stage=${$("proj-rec-stage").value}`);
      $("recs").innerHTML = data.recommendations
        .map(
          (rec, index) => `
        <div class="item">
          <div class="item-head"><span class="item-title">${escapeHtml(rec.name)}</span>
          <span class="muted">${escapeHtml(rec.difficulty || "")}</span></div>
          <p class="item-sub">${escapeHtml(rec.intro)}${rec.tech_stack ? "\n技术栈：" + escapeHtml(rec.tech_stack) : ""}${
            rec.outcome ? "\n预期成果：" + escapeHtml(rec.outcome) : ""
          }</p>
          <div class="item-actions"><button class="primary-btn" data-pick="${index}">选择该项目</button></div>
        </div>`
        )
        .join("");
      $("recs").querySelectorAll("[data-pick]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const rec = data.recommendations[Number(btn.dataset.pick)];
          $("proj-form").classList.remove("hidden");
          $("pf-stage").value = $("proj-rec-stage").value;
          $("pf-name").value = rec.name;
          $("pf-intro").value = rec.intro;
          $("pf-stack").value = rec.tech_stack || "";
          window.scrollTo({ top: document.body.scrollHeight, behavior: "smooth" });
        });
      });
    } catch (error) {
      alert(error.message);
    }
  });

  $("btn-new-project").addEventListener("click", () => $("proj-form").classList.toggle("hidden"));

  $("btn-save-project").addEventListener("click", async () => {
    if (!$("pf-name").value.trim()) return alert("请填写项目名称");
    try {
      await api("/api/projects", {
        method: "POST",
        body: JSON.stringify({
          stage_no: Number($("pf-stage").value),
          name: $("pf-name").value.trim(),
          intro: $("pf-intro").value.trim(),
          tech_stack: $("pf-stack").value.trim(),
          repo_url: $("pf-repo").value.trim(),
          deploy_url: $("pf-deploy").value.trim(),
          screenshot_url: $("pf-shot").value.trim(),
          process: $("pf-process").value.trim(),
          problems: $("pf-problems").value.trim(),
        }),
      });
      $("proj-form").classList.add("hidden");
      ["pf-name", "pf-intro", "pf-stack", "pf-repo", "pf-deploy", "pf-shot", "pf-process", "pf-problems"].forEach(
        (id) => ($(id).value = "")
      );
      loadProjects();
    } catch (error) {
      alert(error.message);
    }
  });

  $("btn-assess").addEventListener("click", async () => {
    try {
      const data = await api("/api/assessments", {
        method: "POST",
        body: JSON.stringify({
          kind: "stage",
          stage_no: Number($("assess-stage").value),
          score: Number($("assess-score").value),
          project_done: $("assess-project").checked,
          acceptance_passed: $("assess-accept").checked,
        }),
      });
      const box = $("assess-feedback");
      box.classList.remove("hidden");
      box.textContent = (data.passed ? "✅ 考核通过\n\n" : "⚠️ 未通过，已生成补强建议\n\n") + data.feedback;
    } catch (error) {
      alert(error.message);
    }
  });
}

/* ---------------- AI 助教 ---------------- */
const CATEGORY_TEXT = {
  general: "综合问答",
  plan: "计划管理",
  code: "编程教学",
  review: "代码审查",
  project: "项目指导",
  diagnosis: "学习诊断",
  assessment: "能力评估",
};

// 轻量 Markdown 渲染：标题、加粗、行内代码、代码块、列表、引用
function mdToHtml(text) {
  const lines = escapeHtml(text || "").split("\n");
  const html = [];
  let mode = null;
  const close = () => {
    if (mode === "ul") html.push("</ul>");
    if (mode === "ol") html.push("</ol>");
    if (mode === "code") html.push("</code></pre>");
    mode = null;
  };
  const inline = (value) =>
    value
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/`([^`]+)`/g, "<code>$1</code>");
  for (const raw of lines) {
    const line = raw.trim();
    if (line.startsWith("```")) {
      if (mode === "code") {
        close();
      } else {
        close();
        html.push("<pre><code>");
        mode = "code";
      }
      continue;
    }
    if (mode === "code") {
      html.push(raw + "\n");
      continue;
    }
    if (!line) {
      close();
      continue;
    }
    if (/^#{1,4}\s+/.test(line)) {
      close();
      html.push(`<p class="md-h">${inline(line.replace(/^#{1,4}\s+/, ""))}</p>`);
      continue;
    }
    if (/^>\s?/.test(line)) {
      close();
      html.push(`<blockquote>${inline(line.replace(/^>\s?/, ""))}</blockquote>`);
      continue;
    }
    if (/^[-*]\s+/.test(line)) {
      if (mode !== "ul") {
        close();
        html.push("<ul>");
        mode = "ul";
      }
      html.push(`<li>${inline(line.replace(/^[-*]\s+/, ""))}</li>`);
      continue;
    }
    if (/^\d+[.)]\s+/.test(line)) {
      if (mode !== "ol") {
        close();
        html.push("<ol>");
        mode = "ol";
      }
      html.push(`<li>${inline(line.replace(/^\d+[.)]\s+/, ""))}</li>`);
      continue;
    }
    close();
    html.push(`<p>${inline(line)}</p>`);
  }
  close();
  return html.join("");
}

function metaHtml(msg) {
  const starText = msg.starred ? "取消收藏" : "收藏";
  const reuse =
    msg.role === "user" ? `<button class="star-btn" data-reuse="${msg.id}">复用问题</button>` : "";
  const regen =
    msg.role === "assistant" ? `<button class="star-btn" data-regen="${msg.id}">重新生成</button>` : "";
  return `<div class="msg-meta">
      <span>${msg.created_at}</span>
      <span>${CATEGORY_TEXT[msg.category] || "综合问答"}</span>
      ${msg.ai_mode === "mock" ? "<span>本地 Mock</span>" : ""}
      <button class="star-btn" data-copy="${msg.id}">复制</button>
      ${regen}
      <button class="star-btn" data-star="${msg.id}" data-value="${msg.starred ? "0" : "1"}">${starText}</button>
      ${reuse}
    </div>`;
}

function renderMessages(messages) {
  const log = $("chat-log");
  if (!messages.length) {
    log.innerHTML = `<div class="chat-empty">和 AI 助教聊聊吧<br />计划、代码、项目、诊断都可以问</div>`;
    return;
  }
  log.innerHTML = messages
    .map((msg) => {
      if (msg.role === "user") {
        return `<div class="chat-row user">
          <div class="chat-avatar">我</div>
          <div class="chat-bubble">${escapeHtml(msg.content)}${metaHtml(msg)}</div>
        </div>`;
      }
      return `<div class="chat-row assistant">
        <div class="chat-avatar">AI</div>
        <div class="chat-bubble">${mdToHtml(msg.content)}${metaHtml(msg)}</div>
      </div>`;
    })
    .join("");
  log.scrollTop = log.scrollHeight;
  log.querySelectorAll("[data-copy]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const msg = state.messages.find((m) => m.id === Number(btn.dataset.copy));
      if (!msg) return;
      try {
        await navigator.clipboard.writeText(msg.content);
        btn.textContent = "已复制";
        setTimeout(() => (btn.textContent = "复制"), 1500);
      } catch (error) {
        alert("复制失败，请手动选择文本复制");
      }
    });
  });
  log.querySelectorAll("[data-regen]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      btn.textContent = "生成中…";
      try {
        const data = await api(`/api/ai/messages/${btn.dataset.regen}/regenerate`, {
          method: "POST",
        });
        showAINotice(data.notice || "");
        await loadMessages();
      } catch (error) {
        alert(error.message);
        btn.disabled = false;
        btn.textContent = "重新生成";
      }
    });
  });
  // 代码块复制按钮
  log.querySelectorAll("pre").forEach((pre) => {
    if (pre.querySelector(".code-copy")) return;
    const button = document.createElement("button");
    button.className = "code-copy";
    button.textContent = "复制代码";
    button.addEventListener("click", async () => {
      const code = pre.querySelector("code");
      try {
        await navigator.clipboard.writeText(code ? code.textContent : pre.textContent);
        button.textContent = "已复制";
        setTimeout(() => (button.textContent = "复制代码"), 1500);
      } catch (error) {
        alert("复制失败，请手动选择代码复制");
      }
    });
    pre.appendChild(button);
  });
  log.querySelectorAll("[data-star]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await api(`/api/ai/messages/${btn.dataset.star}`, {
        method: "PATCH",
        body: JSON.stringify({ starred: btn.dataset.value === "1" }),
      });
      loadMessages();
    });
  });
  log.querySelectorAll("[data-reuse]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const msg = state.messages.find((m) => m.id === Number(btn.dataset.reuse));
      if (msg) {
        $("chat-input").value = msg.content;
        $("chat-input").focus();
      }
    });
  });
}

async function loadMessages(search = "", starred = false) {
  const params = new URLSearchParams();
  if (search) params.set("search", search);
  if (starred) params.set("starred", "true");
  if (state.sessionId) params.set("session_id", state.sessionId);
  const data = await api(`/api/ai/messages?${params.toString()}`);
  state.messages = data.messages;
  renderMessages(data.messages);
}

function showAINotice(text) {
  const bar = $("ai-notice");
  if (!bar) return;
  if (text) {
    bar.textContent = text;
    bar.classList.remove("hidden");
  } else {
    bar.textContent = "";
    bar.classList.add("hidden");
  }
}

async function loadAIStatus() {
  try {
    state.aiStatus = await api("/api/ai/status");
    const status = state.aiStatus;
    $("ai-status").textContent = status.configured
      ? `真实 AI：${status.model} · 今日剩余 ${status.remaining_today}/${status.daily_limit} 次`
      : `本地 Mock 模式 · 今日剩余 ${status.remaining_today}/${status.daily_limit} 次`;
    if (!status.configured && status.missing_reason) showAINotice(status.missing_reason);
  } catch (error) {
    $("ai-status").textContent = "AI 状态获取失败";
  }
}

async function loadAISessions() {
  const data = await api("/api/ai/sessions");
  state.sessions = data.sessions || [];
  const select = $("chat-session");
  select.innerHTML = state.sessions
    .map(
      (item) =>
        `<option value="${item.id}" ${item.id === state.sessionId ? "selected" : ""}>${escapeHtml(
          item.title
        )}（${item.message_count}）</option>`
    )
    .join("");
  if (!state.sessions.length) {
    select.innerHTML = `<option value="">暂无对话</option>`;
  }
}

function bindChatEvents() {
  $("btn-send").addEventListener("click", sendMessage);
  $("chat-input").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) sendMessage();
  });
  $("btn-chat-search").addEventListener("click", () => loadMessages($("chat-search").value.trim()));
  $("btn-chat-starred").addEventListener("click", () => loadMessages($("chat-search").value.trim(), true));
  $("chat-session").addEventListener("change", async (event) => {
    state.sessionId = Number(event.target.value) || null;
    showAINotice("");
    await loadMessages();
  });
  $("btn-new-session").addEventListener("click", async () => {
    const data = await api("/api/ai/sessions", { method: "POST", body: JSON.stringify({}) });
    state.sessionId = data.session.id;
    await loadAISessions();
    await loadMessages();
    $("chat-input").focus();
  });
  $("btn-clear-session").addEventListener("click", async () => {
    if (!state.sessionId) return;
    if (!confirm("确认清空当前对话的全部消息？")) return;
    await api(`/api/ai/sessions/${state.sessionId}/messages`, { method: "DELETE" });
    await loadMessages();
    await loadAISessions();
  });
  $("btn-delete-session").addEventListener("click", async () => {
    if (!state.sessionId) return;
    if (!confirm("确认删除当前对话？删除后不可恢复。")) return;
    await api(`/api/ai/sessions/${state.sessionId}`, { method: "DELETE" });
    state.sessionId = null;
    state.messages = [];
    renderMessages([]);
    await loadAISessions();
  });
}

async function sendMessage() {
  const content = $("chat-input").value.trim();
  if (!content) return;
  const button = $("btn-send");
  button.disabled = true;
  button.textContent = "思考中…";
  try {
    const data = await api("/api/ai/chat", {
      method: "POST",
      body: JSON.stringify({
        message: content,
        category: $("chat-category").value,
        session_id: state.sessionId,
      }),
    });
    state.sessionId = data.session_id;
    showAINotice(data.notice || "");
    $("chat-input").value = "";
    await loadAISessions();
    await loadMessages();
    if (state.aiStatus) loadAIStatus();
  } catch (error) {
    alert(error.message);
  } finally {
    button.disabled = false;
    button.textContent = "发送";
  }
}

/* ---------------- AI 计划调整建议 ---------------- */
function renderPlanHistory(items) {
  const box = $("plan-history");
  if (!items.length) {
    box.innerHTML = `<p class="muted">暂无历史建议</p>`;
    return;
  }
  const statusText = { pending: "待确认", accepted: "已执行", rejected: "已拒绝" };
  box.innerHTML = items
    .map(
      (item) => `<div class="plan-history-item">
        <strong>${statusText[item.status] || item.status}</strong> · ${item.created_at}
        <div>${escapeHtml((item.suggestion || "").slice(0, 80))}</div>
      </div>`
    )
    .join("");
}

async function loadPlanHistory() {
  const data = await api("/api/ai/plan-suggestions");
  renderPlanHistory(data.suggestions || []);
}

async function openPlanSuggestion() {
  const button = $("btn-plan-suggest");
  button.disabled = true;
  button.textContent = "AI 分析中…";
  try {
    const data = await api("/api/ai/plan-suggestions", { method: "POST" });
    if (!data.suggestion) {
      alert(data.message || "当前没有需要调整的逾期任务");
      await loadPlanHistory();
      return;
    }
    state.pendingSuggestion = data.suggestion;
    showAINotice(data.notice || "");
    $("plan-suggestion-text").textContent = data.suggestion.suggestion;
    $("plan-changes").innerHTML = data.suggestion.changes
      .map(
        (item) =>
          `<tr><td>${escapeHtml(item.title)}</td><td>${item.from_date}</td><td>${item.to_date}</td></tr>`
      )
      .join("");
    await loadPlanHistory();
    $("plan-modal").classList.remove("hidden");
  } catch (error) {
    alert(error.message);
  } finally {
    button.disabled = false;
    button.textContent = "AI 计划建议";
  }
}

function bindPlanSuggestionEvents() {
  $("btn-plan-suggest").addEventListener("click", openPlanSuggestion);
  $("btn-plan-close").addEventListener("click", () => $("plan-modal").classList.add("hidden"));
  $("btn-plan-confirm").addEventListener("click", async () => {
    if (!state.pendingSuggestion) return;
    try {
      const data = await api(`/api/ai/plan-suggestions/${state.pendingSuggestion.id}/confirm`, {
        method: "POST",
      });
      alert(`已确认调整，新增 ${data.created.length} 条补充任务，原计划保留。`);
      $("plan-modal").classList.add("hidden");
      state.pendingSuggestion = null;
      await refreshDay();
      await refreshStats();
    } catch (error) {
      alert(error.message);
    }
  });
  $("btn-plan-reject").addEventListener("click", async () => {
    if (!state.pendingSuggestion) return;
    await api(`/api/ai/plan-suggestions/${state.pendingSuggestion.id}/reject`, { method: "POST" });
    alert("已拒绝该建议，正式学习计划未做任何修改。");
    $("plan-modal").classList.add("hidden");
    state.pendingSuggestion = null;
    await loadPlanHistory();
  });
}

/* ---------------- 备份与设置 ---------------- */
function renderIdentity() {
  $("identity-code").textContent = state.code;
  const key = localStorage.getItem("study_recovery_key");
  $("recovery-key").textContent = key || "（仅首次生成时显示，请查看当时的页面提示）";
  $("btn-export-json").href = `/api/export/json?code=${encodeURIComponent(state.code)}`;
  $("btn-export-json").setAttribute("download", `learning_backup_${state.code}.json`);
  $("btn-export-excel").href = `/api/export/excel?code=${encodeURIComponent(state.code)}`;
  $("btn-export-excel").setAttribute("download", `learning_stats_${state.code}.xlsx`);
}

async function loadSettings() {
  const data = await api("/api/settings");
  $("reminder-enabled").checked = data.reminder_enabled;
  $("reminder-time").value = data.reminder_time;
}

// 通过 blob 下载，避免浏览器拦截链接跳转式下载
async function downloadExport(path, fallbackName) {
  try {
    const response = await fetch(`${path}?code=${encodeURIComponent(state.code)}`);
    if (!response.ok) {
      let detail = `导出失败（HTTP ${response.status}）`;
      try {
        const data = await response.json();
        if (data.detail) detail = data.detail;
      } catch (error) {
        /* 忽略解析失败 */
      }
      throw new Error(detail);
    }
    const blob = await response.blob();
    const disposition = response.headers.get("Content-Disposition") || "";
    const matched = /filename="?([^";]+)"?/i.exec(disposition);
    const filename = matched ? matched[1] : fallbackName;
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 3000);
  } catch (error) {
    alert(error.message);
  }
}

function bindBackupEvents() {
  $("btn-export-excel").addEventListener("click", (event) => {
    event.preventDefault();
    downloadExport("/api/export/excel", `learning_stats_${state.code}.xlsx`);
  });
  $("btn-export-json").addEventListener("click", (event) => {
    event.preventDefault();
    downloadExport("/api/export/json", `learning_backup_${state.code}.json`);
  });
  $("btn-save-reminder").addEventListener("click", async () => {
    try {
      await api("/api/settings", {
        method: "PATCH",
        body: JSON.stringify({
          reminder_enabled: $("reminder-enabled").checked,
          reminder_time: $("reminder-time").value.trim(),
        }),
      });
      state.student.reminder_enabled = $("reminder-enabled").checked;
      state.student.reminder_time = $("reminder-time").value.trim();
      $("reminder-tip").textContent = "提醒设置已保存";
      renderReminderBanner();
    } catch (error) {
      $("reminder-tip").textContent = error.message;
    }
  });

  $("btn-notify").addEventListener("click", async () => {
    if (!("Notification" in window)) {
      $("reminder-tip").textContent = "当前浏览器不支持通知";
      return;
    }
    const permission = await Notification.requestPermission();
    $("reminder-tip").textContent =
      permission === "granted" ? "通知已开启（浏览器需保持打开）" : "未获得通知权限";
    if (permission === "granted") {
      new Notification("学习提醒已开启", { body: "上课日会在此提醒你开始学习。" });
    }
  });

  $("btn-reminder-quick").addEventListener("click", async () => {
    const enabled = !state.student.reminder_enabled;
    await api("/api/settings", {
      method: "PATCH",
      body: JSON.stringify({ reminder_enabled: enabled }),
    });
    state.student.reminder_enabled = enabled;
    $("reminder-enabled").checked = enabled;
    $("btn-reminder-quick").textContent = enabled ? "关闭提醒" : "开启提醒";
    renderReminderBanner();
  });

  $("btn-import").addEventListener("click", async () => {
    const file = $("import-file").files[0];
    if (!file) return alert("请选择 JSON 备份文件");
    if (!$("import-confirm").checked) return alert("请先勾选确认导入规则");
    const form = new FormData();
    form.append("file", file);
    form.append("confirm", "true");
    try {
      const data = await api("/api/import/json", { method: "POST", body: form });
      $("import-tip").textContent = `${data.message}（资料 ${data.restored.resources} 条，项目 ${data.restored.projects} 个，复盘 ${data.restored.reviews} 条）`;
      loadResources();
      loadProjects();
      loadReviews();
    } catch (error) {
      $("import-tip").textContent = error.message;
    }
  });

  $("btn-graduation").addEventListener("click", async () => {
    $("graduation-box").innerHTML = `<p class="muted">正在生成…</p>`;
    try {
      const data = await api("/api/graduation");
      const metrics = data.metrics;
      $("graduation-box").innerHTML = `
        <div class="review-dashboard">
          <div><span>${metrics.overall_completion}%</span><label>总体完成率</label></div>
          <div><span>${metrics.high_completion}%</span><label>高优先级完成率</label></div>
          <div><span>${metrics.total_minutes}</span><label>累计学习分钟</label></div>
          <div><span>${metrics.project_count}</span><label>完成项目数</label></div>
        </div>
        <p><b>能力等级：</b>${escapeHtml(data.report.level)}</p>
        <p><b>岗位匹配：</b>${escapeHtml(data.report.job_match)}</p>
        <div>${data.report.radar
          .map(
            (item) => `<div class="radar-row"><span class="radar-name">${item.name}</span>
            <div class="bar"><i style="width:${item.value}%"></i></div><span class="muted">${item.value}</span></div>`
          )
          .join("")}</div>
        <div class="rich-text">${escapeHtml(data.report.analysis)}</div>`;
    } catch (error) {
      $("graduation-box").textContent = error.message;
    }
  });
}

/* ---------------- 标签页与弹窗 ---------------- */
function bindTabs() {
  $("tabs").addEventListener("click", (event) => {
    const tab = event.target.closest(".tab");
    if (!tab) return;
    document.querySelectorAll(".tab").forEach((item) => item.classList.remove("active"));
    tab.classList.add("active");
    document.querySelectorAll(".panel").forEach((panel) => panel.classList.add("hidden"));
    $("panel-" + tab.dataset.panel).classList.remove("hidden");
    if (tab.dataset.panel === "reviews") {
      renderReviewDashboard(state.today);
      loadReviews();
    }
    if (tab.dataset.panel === "resources") loadResources();
    if (tab.dataset.panel === "projects") loadProjects();
    if (tab.dataset.panel === "assistant") {
      loadMessages();
      loadAISessions();
      loadAIStatus();
    }
    if (tab.dataset.panel === "weeks") renderWeekMap();
    if (tab.dataset.panel === "stages") {
      renderStages();
      api("/api/stages")
        .then((data) => {
          state.stages = data.stages;
          renderStages();
        })
        .catch(() => {});
    }
  });
}

function openModal(title, html) {
  $("modal-title").textContent = title;
  $("modal-body").innerHTML = html;
  $("modal").classList.remove("hidden");
}

function closeModal() {
  $("modal").classList.add("hidden");
}

$("modal-close").addEventListener("click", closeModal);
$("modal").addEventListener("click", (event) => {
  if (event.target === $("modal")) closeModal();
});

init();
