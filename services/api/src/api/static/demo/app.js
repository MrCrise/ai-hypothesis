const STAGES = [
  "planning",
  "awaiting_plan_approval",
  "searching",
  "filtering",
  "ingesting",
  "overview",
  "hypotheses",
  "novelty_check",
  "ranking",
  "completed",
];

const STAGE_LABELS = {
  planning: "Планирование",
  awaiting_plan_approval: "Проверка плана",
  searching: "Поиск источников",
  filtering: "Отбор корпуса",
  ingesting: "Парсинг и индексация",
  overview: "Аналитический обзор",
  hypotheses: "Генерация гипотез",
  novelty_check: "Проверка новизны",
  ranking: "Ранжирование",
  completed: "Завершено",
  failed: "Ошибка",
};

const STAGE_SHORT_LABELS = {
  planning: "План",
  awaiting_plan_approval: "Проверка",
  searching: "Поиск",
  filtering: "Отбор",
  ingesting: "Парсинг",
  overview: "Обзор",
  hypotheses: "Гипотезы",
  novelty_check: "Новизна",
  ranking: "Рейтинг",
  completed: "Готово",
};

const NOVELTY_LABELS = {
  published: { text: "Опубликовано", state: "muted" },
  partially_studied: { text: "Частично изучено", state: "warn" },
  no_analogues: { text: "Аналогов не найдено", state: "ok" },
};

const SCORE_LABELS = {
  novelty: "Новизна",
  verifiability: "Проверяемость",
  expected_effect: "Эффект",
  verification_cost: "Доступность",
};

const ASPECT_LABELS = {
  process_stage: "Стадия процесса",
  mechanism: "Механизм",
  properties_defects: "Свойства и дефекты",
  materials_chemistry: "Материалы и химия",
  modeling_methods: "Моделирование",
  general: "Общее",
};

const GRADE_SOURCE_LABELS = {
  dictionary: "справочник",
  llm_inferred: "LLM",
};

const TAB_ORDER = ["chat", "plan", "results"];

const ACTIVE_POLL_STAGES = new Set([
  "planning",
  "searching",
  "filtering",
  "ingesting",
  "overview",
  "hypotheses",
  "novelty_check",
  "ranking",
]);

const state = {
  topics: [],
  selectedTopicId: null,
  selectedTopic: null,
  activeCiteBtn: null,
  activeTab: "chat",
  pollTimer: null,
  renderedPlanKey: null,
};

const $ = (id) => document.getElementById(id);

function clearEl(node) {
  while (node.firstChild) {
    node.removeChild(node.firstChild);
  }
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function svgIcon(symbolId, extraClass = "") {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("class", extraClass ? `icon ${extraClass}` : "icon");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(ns, "use");
  use.setAttribute("href", `#${symbolId}`);
  svg.appendChild(use);
  return svg;
}

function detectQueryLanguage(queryText) {
  return /[А-Яа-яЁё]/.test(queryText) ? "ru" : "en";
}

function queryItemText(item) {
  if (typeof item === "string") return item;
  return item && typeof item.query === "string" ? item.query : "";
}

/* --------------------------------------------------------------------------
   Theme Toggle (Modern Web Guidance: dark-mode-toggle)
   -------------------------------------------------------------------------- */
const THEME_STORAGE_KEY = "color-scheme";
const darkSchemeMedia = window.matchMedia("(prefers-color-scheme: dark)");

function getColorSchemeMeta() {
  return document.querySelector('meta[name="color-scheme"]');
}

function readStoredScheme() {
  try {
    const val = localStorage.getItem(THEME_STORAGE_KEY);
    return val === "light" || val === "dark" ? val : null;
  } catch {
    return null;
  }
}

function applySchemeMeta(scheme) {
  const meta = getColorSchemeMeta();
  if (meta) {
    meta.content = scheme === "light" || scheme === "dark" ? scheme : "light dark";
  }
}

function toggleColorScheme() {
  const systemScheme = darkSchemeMedia.matches ? "dark" : "light";
  const stored = readStoredScheme();
  const rendered = stored || systemScheme;
  const target = rendered === "dark" ? "light" : "dark";

  if (target === systemScheme) {
    try {
      localStorage.removeItem(THEME_STORAGE_KEY);
    } catch {
      // ignore storage errors
    }
    applySchemeMeta(null);
  } else {
    try {
      localStorage.setItem(THEME_STORAGE_KEY, target);
    } catch {
      // ignore storage errors
    }
    applySchemeMeta(target);
  }
}

window.addEventListener("storage", (e) => {
  if (e.key === THEME_STORAGE_KEY) {
    applySchemeMeta(e.newValue === "light" || e.newValue === "dark" ? e.newValue : null);
  }
});

/* --------------------------------------------------------------------------
   Native <dialog> Top-Layer Exit & Light-Dismiss Fallbacks
   -------------------------------------------------------------------------- */
let supportsDisplayTransition;

function canTransitionDisplay() {
  if (supportsDisplayTransition !== undefined) return supportsDisplayTransition;
  if (!window.CSS?.supports?.("transition-behavior", "allow-discrete") || !document.body) {
    return false;
  }
  const probe = document.createElement("div");
  probe.style.cssText = "transition: display 1s allow-discrete !important; display: block;";
  document.body.appendChild(probe);
  getComputedStyle(probe).display;
  probe.style.display = "none";
  supportsDisplayTransition = getComputedStyle(probe).display === "block";
  probe.remove();
  return supportsDisplayTransition;
}

function supportsTopLayerExit() {
  return Boolean(window.CSS?.supports?.("overlay", "auto") && canTransitionDisplay());
}

async function closeTopLayer(dialog) {
  if (!dialog || !dialog.open) return;
  if (!supportsTopLayerExit()) {
    dialog.setAttribute("data-closing", "");
    const animations = dialog.getAnimations({ subtree: true });
    if (animations.length > 0) {
      await Promise.race([
        Promise.allSettled(animations.map((a) => a.finished)),
        new Promise((r) => setTimeout(r, 400)),
      ]);
    }
    if (!dialog.hasAttribute("data-closing")) return;
    dialog.removeAttribute("data-closing");
  }
  dialog.close();
}

function openDialog(dialog) {
  if (!dialog || dialog.open) return;
  dialog.removeAttribute("data-closing");
  dialog.showModal();
}

function wireDialogs() {
  const dialogs = Array.from(document.querySelectorAll("dialog.modal"));
  const needsClosedByFallback = !("closedBy" in HTMLDialogElement.prototype);

  for (const dialog of dialogs) {
    dialog.addEventListener("cancel", (event) => {
      event.preventDefault();
      closeTopLayer(dialog);
    });

    dialog.addEventListener("close", () => {
      dialog.returnValue = "";
    });

    if (needsClosedByFallback && dialog.getAttribute("closedby") === "any") {
      const outside = (e) => {
        const r = dialog.getBoundingClientRect();
        return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
      };
      let pressedOutside = false;
      dialog.addEventListener("pointerdown", (e) => {
        pressedOutside = outside(e);
      });
      dialog.addEventListener("pointerup", (e) => {
        if (pressedOutside && outside(e)) {
          closeTopLayer(dialog);
        }
      });
    }
  }

  document.querySelectorAll("[data-dialog-close]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = $(btn.dataset.dialogClose);
      closeTopLayer(target);
    });
  });
}

/* --------------------------------------------------------------------------
   API & Health Status
   -------------------------------------------------------------------------- */
async function apiJson(url, options = {}) {
  const response = await fetch(url, options);
  const isJson = (response.headers.get("content-type") || "").includes("application/json");
  const payload = isJson ? await response.json() : await response.text();
  if (!response.ok) {
    const detail = typeof payload === "object" && payload && payload.detail
      ? String(payload.detail)
      : `HTTP ${response.status}`;
    const err = new Error(detail);
    err.status = response.status;
    throw err;
  }
  return payload;
}

function setHealthStatus(containerId, label, stateKind, statusText) {
  const wrap = $(containerId);
  if (!wrap) return;
  wrap.dataset.state = stateKind;
  wrap.querySelector(".health-text").textContent = statusText ? `${label} · ${statusText}` : label;
}

async function refreshHealth() {
  const map = [
    ["health-postgres", "PostgreSQL", "postgres"],
    ["health-pgvector", "pgvector", "pgvector"],
    ["health-s3", "S3", "s3"],
  ];
  try {
    const response = await fetch("/health/ready");
    const data = await response.json();
    for (const [id, label, key] of map) {
      const comp = data[key];
      const up = comp && comp.status === "up";
      setHealthStatus(id, label, up ? "ok" : "err", up ? "up" : "down");
    }
  } catch {
    for (const [id, label] of map) {
      setHealthStatus(id, label, "err", "down");
    }
  }
}

/* --------------------------------------------------------------------------
   Accessible 3-Tab Workspace (Chat | Search Plan | Overview & Hypotheses)
   -------------------------------------------------------------------------- */
function switchTab(tabName, { focusTab = false } = {}) {
  if (!TAB_ORDER.includes(tabName)) return;
  state.activeTab = tabName;
  for (const name of TAB_ORDER) {
    const isActive = name === tabName;
    const btn = $(`tab-btn-${name}`);
    const panel = $(`tab-panel-${name}`);
    if (btn) {
      btn.classList.toggle("active", isActive);
      btn.setAttribute("aria-selected", String(isActive));
      btn.tabIndex = isActive ? 0 : -1;
      if (isActive && focusTab) btn.focus();
    }
    if (panel) {
      panel.classList.toggle("hidden", !isActive);
    }
  }
}

function wireTabKeyboard() {
  const tablist = document.querySelector('[role="tablist"]');
  if (!tablist) return;
  tablist.addEventListener("keydown", (e) => {
    const idx = TAB_ORDER.indexOf(state.activeTab);
    if (idx === -1) return;
    let nextIdx = null;
    if (e.key === "ArrowRight") nextIdx = (idx + 1) % TAB_ORDER.length;
    else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + TAB_ORDER.length) % TAB_ORDER.length;
    else if (e.key === "Home") nextIdx = 0;
    else if (e.key === "End") nextIdx = TAB_ORDER.length - 1;
    if (nextIdx !== null) {
      e.preventDefault();
      switchTab(TAB_ORDER[nextIdx], { focusTab: true });
    }
  });
}

/* --------------------------------------------------------------------------
   Pipeline Telemetry & Proportional Corpus Funnel
   -------------------------------------------------------------------------- */
function setStageIndicator(label, stateKind, stepText = "") {
  const wrap = $("topic-stage");
  wrap.dataset.state = stateKind;
  wrap.querySelector(".stage-text").textContent = label;
  $("stage-step-count").textContent = stepText;
}

function renderStepper(stage) {
  const container = $("stage-stepper");
  clearEl(container);
  const currentIdx = STAGES.indexOf(stage);
  for (let i = 0; i < STAGES.length; i++) {
    const s = STAGES[i];
    let stepState = "pending";
    if (stage === "failed") {
      stepState = "failed";
    } else if (stage === "completed" || (currentIdx >= 0 && i < currentIdx)) {
      stepState = "done";
    } else if (i === currentIdx) {
      stepState = "active";
    }

    const li = el("li", "rail-step");
    li.dataset.stepState = stepState;
    if (stepState === "active") {
      li.setAttribute("aria-current", "step");
    }
    li.appendChild(el("span", "rail-bar"));
    const lbl = el("span", "rail-step-label", STAGE_SHORT_LABELS[s] || s);
    lbl.title = `${i + 1}/10 · ${STAGE_LABELS[s] || s}`;
    li.appendChild(lbl);
    container.appendChild(li);
  }
}

function renderFunnel(funnel) {
  const found = Number(funnel.found_total ?? 0);
  const dedup = Number(funnel.after_dedup ?? 0);
  const relevant = Number(funnel.relevant ?? 0);
  const full = Number(funnel.with_full_text ?? 0);

  $("funnel-found").textContent = String(found);
  $("funnel-dedup").textContent = String(dedup);
  $("funnel-relevant").textContent = String(relevant);
  $("funnel-full").textContent = String(full);

  const baseline = Math.max(found, dedup, relevant, full, 0);
  const pct = (val) => (baseline > 0 ? `${Math.max(val > 0 ? 6 : 0, Math.round((val / baseline) * 100))}%` : "0%");
  $("funnel-bar-found").style.width = pct(found);
  $("funnel-bar-dedup").style.width = pct(dedup);
  $("funnel-bar-relevant").style.width = pct(relevant);
  $("funnel-bar-full").style.width = pct(full);
}

function resetFunnelUnknown() {
  for (const id of ["funnel-found", "funnel-dedup", "funnel-relevant", "funnel-full"]) {
    $(id).textContent = "—";
  }
  for (const id of ["funnel-bar-found", "funnel-bar-dedup", "funnel-bar-relevant", "funnel-bar-full"]) {
    $(id).style.width = "0%";
  }
}

function stopPolling() {
  if (state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
}

function syncPolling(topic) {
  if (topic && ACTIVE_POLL_STAGES.has(topic.stage)) {
    if (!state.pollTimer) {
      state.pollTimer = setInterval(() => {
        if (state.selectedTopicId) {
          refreshTopicDetails(state.selectedTopicId, { isPoll: true });
        }
      }, 2500);
    }
  } else {
    stopPolling();
  }
}

/* --------------------------------------------------------------------------
   Search Plan Tab (Editable before approval, Read-only audit after)
   -------------------------------------------------------------------------- */
function renderPlanTab(topic) {
  const planEmpty = $("plan-empty");
  const planWorkspace = $("plan-workspace");
  const planBanner = $("plan-banner");
  const planBadge = $("plan-badge");
  const planActions = $("plan-actions");
  const planHeading = $("plan-heading");
  const planHint = $("plan-hint");
  const planGrades = $("plan-grades");
  const planContainer = $("plan-queries");

  const hasPlan = Boolean(
    topic
    && topic.search_plan
    && Array.isArray(topic.search_plan.sub_questions)
    && topic.search_plan.sub_questions.length > 0,
  );
  const isEditable = Boolean(topic && topic.stage === "awaiting_plan_approval" && hasPlan);

  planBanner.classList.toggle("hidden", !isEditable);
  planBadge.classList.toggle("hidden", !isEditable);

  if (!hasPlan) {
    state.renderedPlanKey = null;
    planEmpty.classList.remove("hidden");
    planWorkspace.classList.add("hidden");
    clearEl(planGrades);
    clearEl(planContainer);
    return;
  }

  planEmpty.classList.add("hidden");
  planWorkspace.classList.remove("hidden");
  planActions.classList.toggle("hidden", !isEditable);
  planHeading.textContent = isEditable ? "План поиска ожидает утверждения" : "Утверждённый план поиска";
  planHint.textContent = isEditable
    ? "Отредактируйте подвопросы или RU/EN-запросы (через точку с запятой) и запустите сбор литературы"
    : "Поиск уже запущен или завершён — план доступен для аудита в режиме чтения";

  const planKey = `${topic.topic_id}:${isEditable ? "edit" : "ro"}:${JSON.stringify(topic.search_plan)}`;
  if (state.renderedPlanKey === planKey) return;
  state.renderedPlanKey = planKey;

  clearEl(planGrades);
  const mappings = Array.isArray(topic.search_plan.steel_grade_mappings)
    ? topic.search_plan.steel_grade_mappings
    : [];
  if (mappings.length) {
    planGrades.appendChild(el("div", "section-label", "Аналоги марок ГОСТ"));
    const list = el("div", "plan-grades-list");
    for (const m of mappings) {
      const chip = el("div", "plan-grade-chip");
      chip.appendChild(el("span", "plan-grade-code", m.gost_grade));
      const analogues = Array.isArray(m.analogues) ? m.analogues.join(", ") : String(m.analogues || "");
      chip.appendChild(document.createTextNode(` → ${analogues}`));
      const srcLabel = GRADE_SOURCE_LABELS[m.source] || m.source || "";
      if (srcLabel) {
        chip.appendChild(el("span", "plan-grade-src", srcLabel));
      }
      list.appendChild(chip);
    }
    planGrades.appendChild(list);
    planGrades.classList.remove("hidden");
  } else {
    planGrades.classList.add("hidden");
  }

  clearEl(planContainer);
  topic.search_plan.sub_questions.forEach((sq, idx) => {
    const row = el("div", "plan-row");
    row.dataset.planIdx = String(idx);
    row.dataset.aspect = sq.aspect || "general";

    const subId = `plan-sub-${idx}`;
    const qId = `plan-q-${idx}`;
    const aspectLabel = ASPECT_LABELS[sq.aspect] || ASPECT_LABELS.general;

    const fSub = el("div", "plan-field");
    const lSub = el("label", "", `Подвопрос ${idx + 1} · ${aspectLabel}`);
    lSub.htmlFor = subId;
    const iSub = el("input", "input");
    iSub.type = "text";
    iSub.id = subId;
    iSub.dataset.role = "sub_question";
    iSub.value = sq.sub_question || "";
    iSub.readOnly = !isEditable;
    fSub.appendChild(lSub);
    fSub.appendChild(iSub);

    const fQ = el("div", "plan-field");
    const lQ = el("label", "", "Поисковые запросы RU/EN (через ; )");
    lQ.htmlFor = qId;
    const iQ = el("input", "input");
    iQ.type = "text";
    iQ.id = qId;
    iQ.dataset.role = "search_queries";
    iQ.value = (sq.search_queries || []).map(queryItemText).filter(Boolean).join("; ");
    iQ.readOnly = !isEditable;
    fQ.appendChild(lQ);
    fQ.appendChild(iQ);

    row.appendChild(fSub);
    row.appendChild(fQ);
    planContainer.appendChild(row);
  });
}

/* --------------------------------------------------------------------------
   Topic Metadata, Overview & Hypothesis Scorecards
   -------------------------------------------------------------------------- */
function renderTopicMeta(topic, { isPoll = false } = {}) {
  const prevTopicId = state.selectedTopic ? state.selectedTopic.topic_id : null;
  const prevStage = prevTopicId === topic.topic_id ? state.selectedTopic.stage : null;
  state.selectedTopic = topic;

  $("active-topic-heading").textContent = topic.query || "Исследовательская тема";
  const shortTitle = (topic.query || "Консоль").slice(0, 56);
  document.title = `${shortTitle} — Metallurgy R&D`;

  const stageIdx = STAGES.indexOf(topic.stage);
  const stepText = stageIdx >= 0 ? `Шаг ${stageIdx + 1} / ${STAGES.length}` : "";
  const stageLabel = STAGE_LABELS[topic.stage] || topic.stage;
  const stateKind = topic.stage === "completed"
    ? "ok"
    : topic.stage === "failed"
      ? "err"
      : topic.stage === "awaiting_plan_approval"
        ? "warn"
        : "active";
  setStageIndicator(stageLabel, stateKind, stepText);

  const uidEl = $("topic-id-badge");
  uidEl.textContent = topic.topic_id ? `ID ${topic.topic_id.slice(0, 8)}` : "";
  uidEl.title = topic.topic_id || "";

  renderStepper(topic.stage);
  renderPlanTab(topic);
  syncPolling(topic);

  // Auto-open Plan tab once when landing on a topic awaiting plan approval
  if (!isPoll && prevTopicId !== topic.topic_id && topic.stage === "awaiting_plan_approval") {
    switchTab("plan");
  }

  // Update option label if stage just finished
  if (prevStage && prevStage !== topic.stage) {
    const opt = $("topic-select").querySelector(`option[value="${topic.topic_id}"]`);
    if (opt) {
      opt.textContent = formatTopicOption(topic);
    }
  }

  // Failure callout
  const errBox = $("error-box");
  if (topic.stage === "failed") {
    $("error-text").textContent = topic.execution_error || "Причина не указана";
    errBox.classList.remove("hidden");
  } else {
    errBox.classList.add("hidden");
  }

  // Export links
  const ready = topic.stage === "completed";
  for (const [btnId, fmt] of [["btn-export-docx", "docx"], ["btn-export-pdf", "pdf"]]) {
    const btn = $(btnId);
    if (ready) {
      btn.href = `/api/v1/topics/${topic.topic_id}/reports/export?format=${fmt}`;
      btn.classList.remove("disabled");
      btn.setAttribute("aria-disabled", "false");
      btn.removeAttribute("title");
    } else {
      btn.removeAttribute("href");
      btn.classList.add("disabled");
      btn.setAttribute("aria-disabled", "true");
      btn.title = "Экспорт доступен после завершения обработки темы";
    }
  }
}

function formatTopicOption(topic) {
  const stageText = STAGE_LABELS[topic.stage] || topic.stage;
  return `${topic.query} (${stageText})`;
}

async function refreshTopicDetails(topicId, { isPoll = false } = {}) {
  if (!topicId) return;
  let topic;
  try {
    topic = await apiJson(`/api/v1/topics/${topicId}`);
    renderTopicMeta(topic, { isPoll });
  } catch (err) {
    if (!isPoll) {
      setStageIndicator(`Ошибка: ${err.message}`, "err");
    }
    return;
  }

  // Funnel
  try {
    const funnel = await apiJson(`/api/v1/topics/${topicId}/corpus/funnel`);
    renderFunnel(funnel);
  } catch {
    if (!isPoll) resetFunnelUnknown();
  }

  if (isPoll && !["overview", "hypotheses", "novelty_check", "ranking", "completed"].includes(topic.stage)) {
    return;
  }

  // Overview
  const ovEl = $("overview-content");
  try {
    const ov = await apiJson(`/api/v1/topics/${topicId}/overview`);
    ovEl.textContent = ov.summary || "Обзор пуст";
    ovEl.classList.remove("muted");
  } catch (err) {
    ovEl.textContent = err.status === 409
      ? "Обзор ещё не сформирован — тема находится на более раннем этапе"
      : `Не удалось загрузить обзор (${err.message})`;
    ovEl.classList.add("muted");
  }

  // Hypotheses
  const hypList = $("hypotheses-list");
  clearEl(hypList);
  try {
    const hyps = await apiJson(`/api/v1/topics/${topicId}/hypotheses`);
    $("hypotheses-count").textContent = String(hyps.length);
    if (!hyps.length) {
      hypList.appendChild(
        el(
          "div",
          "muted",
          state.selectedTopic && state.selectedTopic.stage === "completed"
            ? "Подтверждённых гипотез нет (недостаточно проверяемых обоснований в корпусе)"
            : "Гипотезы появятся после завершения генерации и ранжирования",
        ),
      );
      return;
    }
    for (let idx = 0; idx < hyps.length; idx++) {
      hypList.appendChild(renderHypothesisCard(hyps[idx], idx + 1));
    }
  } catch (err) {
    $("hypotheses-count").textContent = "0";
    hypList.appendChild(el("div", "muted", `Не удалось загрузить гипотезы (${err.message})`));
  }
}

function renderHypothesisCard(h, idx) {
  const card = el("article", "hyp-item");

  const head = el("div", "hyp-head");
  const titleWrap = el("div", "hyp-title-wrap");
  titleWrap.appendChild(el("span", "hyp-ord", String(idx).padStart(2, "0")));
  titleWrap.appendChild(el("h3", "hyp-statement", h.statement));
  head.appendChild(titleWrap);

  const meta = el("div", "hyp-rank-meta");
  meta.appendChild(el("span", "hyp-score", Number(h.rank_score || 0).toFixed(2)));
  const noveltyInfo = NOVELTY_LABELS[h.novelty_verdict] || {
    text: h.novelty_verdict || "—",
    state: "muted",
  };
  const nov = el("span", "hyp-novelty");
  nov.dataset.state = noveltyInfo.state;
  nov.appendChild(el("span", "status-dot"));
  nov.appendChild(document.createTextNode(noveltyInfo.text));
  meta.appendChild(nov);
  head.appendChild(meta);
  card.appendChild(head);

  const grid = el("div", "hyp-grid");
  const fields = [
    ["Механизм", h.mechanism],
    ["Ожидаемый эффект", h.expected_effect],
    [
      "План проверки",
      `${h.verification_method} · метрика: ${h.verification_plan.measurable_metric}; трудоёмкость: ${h.verification_plan.estimated_effort}`,
    ],
    ["Риски и ограничения", h.risks_and_limitations],
  ];
  for (const [label, value] of fields) {
    const f = el("div");
    f.appendChild(el("span", "hyp-field-lbl", label));
    f.appendChild(document.createTextNode(value || "—"));
    grid.appendChild(f);
  }
  card.appendChild(grid);

  if (h.score_breakdown) {
    const entries = Object.entries(h.score_breakdown);
    const maxVal = Math.max(...entries.map(([, v]) => Number(v) || 0), 0);
    const scoresStrip = el("div", "scores-strip");
    for (const [k, v] of entries) {
      const num = Number(v) || 0;
      const pct = Math.max(0, Math.min(100, Math.round(num * 100)));
      const cell = el("div", "score-cell");
      if (num > 0 && num === maxVal) cell.dataset.lead = "true";
      const top = el("div", "score-top");
      top.appendChild(el("span", "", SCORE_LABELS[k] || k));
      top.appendChild(el("strong", "", `${pct}%`));
      cell.appendChild(top);
      const track = el("div", "score-track");
      const fill = el("div", "score-fill");
      fill.style.width = `${pct}%`;
      track.appendChild(fill);
      cell.appendChild(track);
      scoresStrip.appendChild(cell);
    }
    card.appendChild(scoresStrip);
  }

  if (h.supporting_claims && h.supporting_claims.length) {
    const claims = el("div", "claims-block");
    claims.appendChild(el("span", "hyp-field-lbl", "Подтверждающие фрагменты"));
    h.supporting_claims.forEach((sc, cIdx) => {
      const row = el("div", "claim-row");
      const btn = el("button", "cite-btn", `[${cIdx + 1}]`);
      btn.type = "button";
      btn.title = `${sc.citation.title} (${sc.citation.section_or_page})`;
      btn.addEventListener("click", () => {
        inspectChunk(state.selectedTopicId, sc.citation.chunk_id, sc.citation.quote, btn);
      });
      row.appendChild(btn);
      row.appendChild(document.createTextNode(` ${sc.claim} — `));
      row.appendChild(el("span", "muted", `${sc.citation.title} (${sc.citation.section_or_page})`));
      claims.appendChild(row);
    });
    card.appendChild(claims);
  }
  return card;
}

async function refreshTopics(preferTopicId = null) {
  const select = $("topic-select");
  clearEl(select);
  try {
    const topics = await apiJson("/api/v1/topics");
    state.topics = topics;
    if (!topics.length) {
      select.appendChild(el("option", "", "Тем пока нет — создайте новую"));
      $("active-topic-heading").textContent = "Создайте первую исследовательскую тему";
      state.selectedTopicId = null;
      return;
    }
    for (const t of topics) {
      const opt = el("option", "", formatTopicOption(t));
      opt.value = t.topic_id;
      select.appendChild(opt);
    }
    const completedTopic = topics.find((t) => t.stage === "completed");
    const target =
      preferTopicId && topics.some((t) => t.topic_id === preferTopicId)
        ? preferTopicId
        : state.selectedTopicId && topics.some((t) => t.topic_id === state.selectedTopicId)
          ? state.selectedTopicId
          : (completedTopic ? completedTopic.topic_id : topics[0].topic_id);
    select.value = target;
    state.selectedTopicId = target;
    await refreshTopicDetails(target);
  } catch (err) {
    select.appendChild(el("option", "", `Ошибка загрузки тем: ${err.message}`));
  }
}

/* --------------------------------------------------------------------------
   Forensic Source Inspector
   -------------------------------------------------------------------------- */
function renderHighlightedContent(content, quote) {
  const box = el("div", "inspector-content");
  box.tabIndex = 0;
  box.setAttribute("role", "region");
  box.setAttribute("aria-label", "Текст исходного фрагмента");

  if (!quote) {
    box.textContent = content;
    return box;
  }
  const idx = content.indexOf(quote);
  if (idx === -1) {
    box.textContent = content;
    return box;
  }
  box.appendChild(document.createTextNode(content.slice(0, idx)));
  const mark = el("mark", "", content.slice(idx, idx + quote.length));
  box.appendChild(mark);
  box.appendChild(document.createTextNode(content.slice(idx + quote.length)));
  requestAnimationFrame(() => {
    const prefersReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    mark.scrollIntoView({ behavior: prefersReduced ? "auto" : "smooth", block: "center" });
  });
  return box;
}

async function inspectChunk(topicId, chunkId, quote = "", triggerBtn = null) {
  if (!topicId || !chunkId) return;
  if (state.activeCiteBtn) state.activeCiteBtn.classList.remove("active");
  state.activeCiteBtn = triggerBtn;
  if (triggerBtn) triggerBtn.classList.add("active");

  $("chunk-lookup-id").value = chunkId;
  const body = $("inspector-body");
  clearEl(body);
  body.className = "";
  body.appendChild(el("div", "status-line", "Загрузка фрагмента…"));

  try {
    const chunk = await apiJson(`/api/v1/topics/${topicId}/chunks/${encodeURIComponent(chunkId)}`);
    clearEl(body);
    const meta = el("div", "inspector-meta");
    meta.appendChild(el("div", "inspector-title", chunk.title));

    const facts = el("div", "inspector-facts");
    facts.appendChild(
      el("span", "inspector-fact-page", chunk.page ? `Стр. ${chunk.page}` : "Без страницы"),
    );
    facts.appendChild(el("span", "", chunk.section || "Без раздела"));

    const copyBtn = el("button", "copy-id-btn");
    copyBtn.type = "button";
    copyBtn.title = chunk.chunk_id;
    copyBtn.setAttribute("aria-label", `Скопировать UUID фрагмента ${chunk.chunk_id}`);
    copyBtn.appendChild(svgIcon("i-copy"));
    const idLabel = el("span", "", chunk.chunk_id.slice(0, 8));
    copyBtn.appendChild(idLabel);
    copyBtn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(chunk.chunk_id);
        idLabel.textContent = "Скопировано";
        setTimeout(() => {
          idLabel.textContent = chunk.chunk_id.slice(0, 8);
        }, 1400);
      } catch {
        // clipboard unavailable
      }
    });
    facts.appendChild(copyBtn);

    meta.appendChild(facts);
    body.appendChild(meta);
    body.appendChild(renderHighlightedContent(chunk.content, quote));
  } catch (err) {
    clearEl(body);
    if (err.status === 404) {
      const box = el("div", "notice notice-warn");
      const wrap = el("div", "notice-body");
      wrap.appendChild(svgIcon("i-alert", "notice-icon"));
      const txt = el("div");
      txt.appendChild(el("strong", "", "Фрагмент больше недоступен (HTTP 404)"));
      txt.appendChild(
        el(
          "span",
          "notice-sub",
          "Документ мог быть переиндексирован, либо указанный идентификатор не относится к выбранной теме",
        ),
      );
      wrap.appendChild(txt);
      box.appendChild(wrap);
      body.appendChild(box);
    } else {
      body.appendChild(el("div", "notice notice-err", `Ошибка загрузки фрагмента: ${err.message}`));
    }
  }
}

/* --------------------------------------------------------------------------
   Grounded Corpus Chat
   -------------------------------------------------------------------------- */
function renderChatResponse(data) {
  const box = $("chat-result");
  clearEl(box);
  box.classList.remove("hidden", "answer-pane-ok", "answer-pane-abstain");

  if (!data.has_answer_in_corpus) {
    box.classList.add("answer-pane-abstain");
    const meta = el("div", "answer-meta");
    meta.dataset.state = "warn";
    meta.appendChild(el("span", "status-dot"));
    meta.appendChild(document.createTextNode("Нет подтверждённых данных в корпусе"));
    box.appendChild(meta);

    const lines = el("div", "answer-lines");
    lines.appendChild(el("div", "", data.answer));
    box.appendChild(lines);
    return;
  }

  box.classList.add("answer-pane-ok");
  const meta = el("div", "answer-meta");
  meta.dataset.state = "ok";
  meta.appendChild(el("span", "status-dot"));
  meta.appendChild(document.createTextNode(`Подтверждено корпусом · цитат: ${data.citations.length}`));
  box.appendChild(meta);

  const linesWrap = el("div", "answer-lines");
  const citeRegex = /\[(\d+)\]/g;
  const normalizedAnswer = String(data.answer || "").replace(/\n+\s*(\[\d+\])/g, " $1");
  for (const line of normalizedAnswer.split("\n")) {
    if (!line.trim()) continue;
    const p = el("div");
    let last = 0;
    let match;
    while ((match = citeRegex.exec(line)) !== null) {
      if (match.index > last) {
        p.appendChild(document.createTextNode(line.slice(last, match.index)));
      }
      const num = Number(match[1]);
      const citation = data.citations[num - 1];
      if (citation) {
        const btn = el("button", "cite-btn", `[${num}]`);
        btn.type = "button";
        btn.dataset.chunkId = citation.chunk_id;
        btn.title = `${citation.title} (${citation.section_or_page})`;
        btn.addEventListener("click", () => {
          inspectChunk(state.selectedTopicId, citation.chunk_id, citation.quote, btn);
        });
        p.appendChild(btn);
      } else {
        p.appendChild(document.createTextNode(match[0]));
      }
      last = match.index + match[0].length;
    }
    if (last < line.length) {
      p.appendChild(document.createTextNode(line.slice(last)));
    }
    linesWrap.appendChild(p);
  }
  box.appendChild(linesWrap);

  if (data.citations && data.citations.length) {
    const strip = el("div", "footnotes");
    strip.appendChild(el("div", "footnotes-title", "Использованные источники"));
    data.citations.forEach((c, idx) => {
      const row = el("div", "footnote-row");
      const btn = el("button", "cite-btn", `[${idx + 1}]`);
      btn.type = "button";
      btn.addEventListener("click", () => {
        inspectChunk(state.selectedTopicId, c.chunk_id, c.quote, btn);
      });
      row.appendChild(btn);
      const bodySpan = el("span");
      bodySpan.appendChild(document.createTextNode(`${c.title} · ${c.section_or_page} — `));
      bodySpan.appendChild(el("span", "footnote-quote", `«${c.quote}»`));
      row.appendChild(bodySpan);
      strip.appendChild(row);
    });
    box.appendChild(strip);
  }
}

async function handleChatSubmit(event) {
  event.preventDefault();
  if (!state.selectedTopicId) return;
  const question = $("chat-question").value.trim();
  if (!question) return;

  $("chat-error").classList.add("hidden");
  $("chat-loading").classList.remove("hidden");
  $("btn-ask").disabled = true;
  try {
    const data = await apiJson("/api/v1/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ topic_id: state.selectedTopicId, question }),
    });
    renderChatResponse(data);
  } catch (err) {
    const errEl = $("chat-error");
    errEl.textContent = `Ошибка запроса к чату: ${err.message}`;
    errEl.classList.remove("hidden");
  } finally {
    $("chat-loading").classList.add("hidden");
    $("btn-ask").disabled = false;
  }
}

/* --------------------------------------------------------------------------
   Topic Creation, Upload, Plan Actions & Retry
   -------------------------------------------------------------------------- */
async function handleCreateTopic(event) {
  event.preventDefault();
  const query = $("new-topic-query").value.trim();
  if (!query) return;

  const errEl = $("new-topic-error");
  errEl.classList.add("hidden");
  $("btn-create-topic-submit").disabled = true;
  try {
    const created = await apiJson("/api/v1/topics", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query }),
    });
    $("new-topic-query").value = "";
    await closeTopLayer($("dialog-new-topic"));
    await refreshTopics(created.topic_id);
  } catch (err) {
    errEl.textContent = `Не удалось создать тему: ${err.message}`;
    errEl.classList.remove("hidden");
  } finally {
    $("btn-create-topic-submit").disabled = false;
  }
}

async function handleUpload(event) {
  event.preventDefault();
  if (!state.selectedTopicId) return;
  const fileInput = $("upload-file");
  const file = fileInput.files && fileInput.files[0];
  if (!file) return;
  const title = $("upload-title").value.trim() || file.name;
  const form = new FormData();
  form.append("title", title);
  form.append("is_internal", $("upload-internal").checked ? "true" : "false");
  form.append("file", file);

  const statusEl = $("upload-status");
  statusEl.classList.remove("hidden");
  statusEl.textContent = "Загрузка файла и постановка в очередь парсинга…";
  $("btn-upload-submit").disabled = true;

  try {
    const paper = await apiJson(`/api/v1/topics/${state.selectedTopicId}/corpus/upload`, {
      method: "POST",
      body: form,
    });
    statusEl.textContent = `Файл принят (${paper.paper_id.slice(0, 8)}). Ожидание парсинга…`;
    for (let i = 0; i < 120; i++) {
      const st = await apiJson(
        `/api/v1/topics/${state.selectedTopicId}/corpus/papers/${paper.paper_id}/status`,
      );
      statusEl.textContent = `Статус парсинга: ${st.parse_status}${st.parse_error ? ` (${st.parse_error})` : ""}`;
      if (st.parse_status === "done" || st.parse_status === "failed") {
        break;
      }
      await new Promise((r) => setTimeout(r, 2500));
    }
    await refreshTopicDetails(state.selectedTopicId);
  } catch (err) {
    statusEl.textContent = `Ошибка загрузки: ${err.message}`;
  } finally {
    $("btn-upload-submit").disabled = false;
  }
}

async function handleApprovePlan() {
  const topic = state.selectedTopic;
  if (!topic || !topic.search_plan) return;
  const rows = Array.from($("plan-queries").querySelectorAll(".plan-row"));
  const subQuestions = rows.length
    ? rows.map((row) => {
      const subText = row.querySelector('[data-role="sub_question"]').value.trim();
      const queries = row
        .querySelector('[data-role="search_queries"]')
        .value
        .split(";")
        .map((q) => q.trim())
        .filter(Boolean)
        .map((q) => ({ query: q, language: detectQueryLanguage(q) }));
      return {
        sub_question: subText || topic.query,
        aspect: row.dataset.aspect || "general",
        search_queries: queries,
      };
    }).filter((sq) => sq.search_queries.length > 0)
    : topic.search_plan.sub_questions;

  if (!subQuestions.length) return;
  $("btn-approve-plan").disabled = true;
  try {
    await apiJson(`/api/v1/topics/${topic.topic_id}/plan`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        topic_id: topic.topic_id,
        sub_questions: subQuestions,
        steel_grade_mappings: topic.search_plan.steel_grade_mappings || [],
        approved: true,
        error: null,
        generated_at: topic.search_plan.generated_at || null,
      }),
    });
    state.renderedPlanKey = null;
    await refreshTopicDetails(topic.topic_id);
  } finally {
    $("btn-approve-plan").disabled = false;
  }
}

async function handleRegeneratePlan() {
  if (!state.selectedTopicId) return;
  $("btn-regenerate-plan").disabled = true;
  try {
    await apiJson(`/api/v1/topics/${state.selectedTopicId}/plan/regenerate`, { method: "POST" });
    state.renderedPlanKey = null;
    await refreshTopicDetails(state.selectedTopicId);
  } finally {
    $("btn-regenerate-plan").disabled = false;
  }
}

async function handleRetryTopic() {
  if (!state.selectedTopicId) return;
  $("btn-retry-topic").disabled = true;
  try {
    await apiJson(`/api/v1/topics/${state.selectedTopicId}/retry`, { method: "POST" });
    await refreshTopics(state.selectedTopicId);
  } finally {
    $("btn-retry-topic").disabled = false;
  }
}

/* --------------------------------------------------------------------------
   Event Wiring & Bootstrap
   -------------------------------------------------------------------------- */
function wireEvents() {
  $("btn-theme-toggle").addEventListener("click", toggleColorScheme);
  $("btn-refresh-health").addEventListener("click", refreshHealth);
  $("btn-refresh-topics").addEventListener("click", () => refreshTopics(state.selectedTopicId));

  $("topic-select").addEventListener("change", (e) => {
    state.selectedTopicId = e.target.value;
    $("chat-result").classList.add("hidden");
    refreshTopicDetails(state.selectedTopicId);
  });

  document.querySelectorAll(".tab[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });
  wireTabKeyboard();

  $("btn-jump-plan").addEventListener("click", () => {
    switchTab("plan", { focusTab: true });
    $("tab-panel-plan").scrollIntoView({
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
      block: "nearest",
    });
  });

  $("btn-open-new-topic").addEventListener("click", () => {
    $("new-topic-error").classList.add("hidden");
    openDialog($("dialog-new-topic"));
  });
  $("form-new-topic").addEventListener("submit", handleCreateTopic);

  $("btn-open-upload").addEventListener("click", () => {
    $("upload-status").classList.add("hidden");
    openDialog($("dialog-upload"));
  });
  $("form-upload").addEventListener("submit", handleUpload);

  wireDialogs();

  // Prevent navigation on aria-disabled export links
  for (const id of ["btn-export-docx", "btn-export-pdf"]) {
    $(id).addEventListener("click", (e) => {
      if (e.currentTarget.getAttribute("aria-disabled") === "true") {
        e.preventDefault();
      }
    });
  }

  $("btn-approve-plan").addEventListener("click", handleApprovePlan);
  $("btn-regenerate-plan").addEventListener("click", handleRegeneratePlan);
  $("btn-retry-topic").addEventListener("click", handleRetryTopic);
  $("form-chat").addEventListener("submit", handleChatSubmit);

  $("chat-question").addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      $("form-chat").requestSubmit();
    }
  });

  document.querySelectorAll(".example-link[data-question]").forEach((btn) => {
    btn.addEventListener("click", () => {
      $("chat-question").value = btn.dataset.question;
      switchTab("chat");
      $("form-chat").requestSubmit();
    });
  });

  $("form-chunk-lookup").addEventListener("submit", (e) => {
    e.preventDefault();
    const cid = $("chunk-lookup-id").value.trim();
    if (cid && state.selectedTopicId) {
      inspectChunk(state.selectedTopicId, cid, "", null);
    }
  });
}

document.addEventListener("DOMContentLoaded", async () => {
  wireEvents();
  await Promise.all([refreshHealth(), refreshTopics()]);
});
