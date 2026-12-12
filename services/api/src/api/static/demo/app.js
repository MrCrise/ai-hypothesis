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
  awaiting_plan_approval: "Ожидает утверждения",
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

const NOVELTY_LABELS = {
  published: { text: "Опубликовано", dot: "muted" },
  partially_studied: { text: "Частично изучено", dot: "warn" },
  no_analogues: { text: "Аналогов не найдено", dot: "ok" },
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

function detectQueryLanguage(queryText) {
  return /[А-Яа-яЁё]/.test(queryText) ? "ru" : "en";
}

function queryItemText(item) {
  if (typeof item === "string") return item;
  return item && typeof item.query === "string" ? item.query : "";
}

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

function setHealthStatus(containerId, label, dotKind, statusText) {
  const wrap = $(containerId);
  const dot = wrap.querySelector(".dot");
  const textEl = wrap.querySelector(".health-text");
  dot.className = `dot dot-${dotKind}`;
  textEl.textContent = statusText ? `${label}: ${statusText}` : label;
}

function setStageIndicator(label, dotKind) {
  const wrap = $("topic-stage");
  wrap.querySelector(".dot").className = `dot dot-${dotKind}`;
  wrap.querySelector(".stage-text").textContent = label;
}

function switchTab(tabName) {
  state.activeTab = tabName;
  const isChat = tabName === "chat";
  $("tab-btn-chat").classList.toggle("active", isChat);
  $("tab-btn-chat").setAttribute("aria-selected", String(isChat));
  $("tab-btn-results").classList.toggle("active", !isChat);
  $("tab-btn-results").setAttribute("aria-selected", String(!isChat));
  $("tab-panel-chat").classList.toggle("hidden", !isChat);
  $("tab-panel-results").classList.toggle("hidden", isChat);
}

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
      setHealthStatus(id, label, up ? "ok" : "err", up ? "UP" : "DOWN");
    }
  } catch {
    for (const [id, label] of map) {
      setHealthStatus(id, label, "err", "DOWN");
    }
  }
}

function renderStepper(stage) {
  const container = $("stage-stepper");
  clearEl(container);
  const currentIdx = STAGES.indexOf(stage);
  for (let i = 0; i < STAGES.length; i++) {
    const s = STAGES[i];
    let cls = "rail-seg";
    if (stage === "failed") {
      cls += " rail-seg-failed";
    } else if (stage === "completed" || (currentIdx >= 0 && i < currentIdx)) {
      cls += " rail-seg-done";
    } else if (i === currentIdx) {
      cls += " rail-seg-active";
    }
    const seg = el("div", cls);
    seg.title = `${i + 1}/10 · ${STAGE_LABELS[s] || s}`;
    container.appendChild(seg);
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

function renderPlanEditor(topic) {
  const planBox = $("plan-box");
  const planGrades = $("plan-grades");
  const planContainer = $("plan-queries");
  if (
    topic.stage === "awaiting_plan_approval"
    && topic.search_plan
    && Array.isArray(topic.search_plan.sub_questions)
  ) {
    const planKey = `${topic.topic_id}:${JSON.stringify(topic.search_plan)}`;
    if (state.renderedPlanKey !== planKey) {
      state.renderedPlanKey = planKey;
      clearEl(planGrades);
      const mappings = Array.isArray(topic.search_plan.steel_grade_mappings)
        ? topic.search_plan.steel_grade_mappings
        : [];
      if (mappings.length) {
        planGrades.appendChild(el("span", "eyebrow", "Аналоги марок ГОСТ"));
        for (const m of mappings) {
          const item = el("span", "plan-grade-item");
          item.appendChild(el("strong", "", m.gost_grade));
          item.appendChild(document.createTextNode(` → ${(m.analogues || []).join(", ")}`));
          const srcLabel = GRADE_SOURCE_LABELS[m.source] || m.source || "";
          if (srcLabel) {
            item.appendChild(el("span", "plan-grade-src", `[${srcLabel}]`));
          }
          planGrades.appendChild(item);
        }
        planGrades.classList.remove("hidden");
      } else {
        planGrades.classList.add("hidden");
      }

      clearEl(planContainer);
      topic.search_plan.sub_questions.forEach((sq, idx) => {
        const row = el("div", "plan-row");
        row.dataset.planIdx = String(idx);
        row.dataset.aspect = sq.aspect || "general";

        const fSub = el("div", "plan-field");
        const aspectLabel = ASPECT_LABELS[sq.aspect] || ASPECT_LABELS.general;
        const lSub = el("label", "", `Подвопрос ${idx + 1} · ${aspectLabel}`);
        const iSub = el("input", "input");
        iSub.type = "text";
        iSub.dataset.role = "sub_question";
        iSub.value = sq.sub_question || "";
        fSub.appendChild(lSub);
        fSub.appendChild(iSub);

        const fQ = el("div", "plan-field");
        const lQ = el("label", "", "Поисковые запросы RU/EN (через ; )");
        const iQ = el("input", "input");
        iQ.type = "text";
        iQ.dataset.role = "search_queries";
        iQ.value = (sq.search_queries || []).map(queryItemText).filter(Boolean).join("; ");
        fQ.appendChild(lQ);
        fQ.appendChild(iQ);

        row.appendChild(fSub);
        row.appendChild(fQ);
        planContainer.appendChild(row);
      });
    }
    planBox.classList.remove("hidden");
  } else {
    state.renderedPlanKey = null;
    clearEl(planGrades);
    planGrades.classList.add("hidden");
    clearEl(planContainer);
    planBox.classList.add("hidden");
  }
}

function renderTopicMeta(topic) {
  const prevStage = state.selectedTopic && state.selectedTopic.topic_id === topic.topic_id
    ? state.selectedTopic.stage
    : null;
  state.selectedTopic = topic;
  const stageLabel = STAGE_LABELS[topic.stage] || topic.stage;
  const dotKind = topic.stage === "completed"
    ? "ok"
    : topic.stage === "failed"
      ? "err"
      : topic.stage === "awaiting_plan_approval"
        ? "warn"
        : "info";
  setStageIndicator(stageLabel, dotKind);

  const uidEl = $("topic-id-badge");
  uidEl.textContent = topic.topic_id ? topic.topic_id.slice(0, 8) : "";
  uidEl.title = topic.topic_id || "";
  renderStepper(topic.stage);
  renderPlanEditor(topic);
  syncPolling(topic);

  if (prevStage && prevStage !== topic.stage && topic.stage === "completed") {
    const opt = $("topic-select").querySelector(`option[value="${topic.topic_id}"]`);
    if (opt && !opt.textContent.startsWith("✓ ")) {
      opt.textContent = `✓ ${opt.textContent}`;
    }
  }

  // Failure box
  const errBox = $("error-box");
  if (topic.stage === "failed") {
    $("error-text").textContent = topic.execution_error || "Причина не указана";
    errBox.classList.remove("hidden");
  } else {
    errBox.classList.add("hidden");
  }

  // Export links
  const docxBtn = $("btn-export-docx");
  const pdfBtn = $("btn-export-pdf");
  const ready = topic.stage === "completed";
  for (const [btn, fmt] of [[docxBtn, "docx"], [pdfBtn, "pdf"]]) {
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

async function refreshTopicDetails(topicId, { isPoll = false } = {}) {
  if (!topicId) return;
  let topic;
  try {
    topic = await apiJson(`/api/v1/topics/${topicId}`);
    renderTopicMeta(topic);
  } catch (err) {
    if (!isPoll) {
      setStageIndicator(`Ошибка: ${err.message}`, "err");
    }
    return;
  }

  // Funnel
  try {
    const funnel = await apiJson(`/api/v1/topics/${topicId}/corpus/funnel`);
    $("funnel-found").textContent = String(funnel.found_total ?? 0);
    $("funnel-dedup").textContent = String(funnel.after_dedup ?? 0);
    $("funnel-relevant").textContent = String(funnel.relevant ?? 0);
    $("funnel-full").textContent = String(funnel.with_full_text ?? 0);
  } catch {
    if (!isPoll) {
      $("funnel-found").textContent = "—";
      $("funnel-dedup").textContent = "—";
      $("funnel-relevant").textContent = "—";
      $("funnel-full").textContent = "—";
    }
  }

  // While actively polling early stages, avoid unnecessary 409 noise on overview/hypotheses
  if (isPoll && !["overview", "hypotheses", "novelty_check", "ranking", "completed"].includes(topic.stage)) {
    return;
  }

  // Overview
  const ovEl = $("overview-content");
  try {
    const ov = await apiJson(`/api/v1/topics/${topicId}/overview`);
    ovEl.textContent = ov.summary || "Обзор пуст.";
    ovEl.classList.remove("muted");
  } catch (err) {
    ovEl.textContent = err.status === 409
      ? "Обзор ещё не сформирован — тема находится на более раннем этапе."
      : `Не удалось загрузить обзор (${err.message}).`;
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
            ? "Подтверждённых гипотез нет (недостаточно проверяемых обоснований в корпусе)."
            : "Гипотезы появятся после завершения генерации и ранжирования.",
        ),
      );
      return;
    }
    for (let idx = 0; idx < hyps.length; idx++) {
      hypList.appendChild(renderHypothesisCard(hyps[idx], idx + 1));
    }
  } catch (err) {
    $("hypotheses-count").textContent = "0";
    hypList.appendChild(el("div", "muted", `Не удалось загрузить гипотезы (${err.message}).`));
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
    dot: "muted",
  };
  const nov = el("span", "hyp-novelty");
  nov.appendChild(el("span", `dot dot-${noveltyInfo.dot}`));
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
    const scoresStrip = el("div", "scores-strip");
    for (const [k, v] of Object.entries(h.score_breakdown)) {
      const pct = Math.max(0, Math.min(100, Math.round(Number(v) * 100)));
      const cell = el("div", "score-cell");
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
      state.selectedTopicId = null;
      return;
    }
    for (const t of topics) {
      const prefix = t.stage === "completed" ? "✓ " : "";
      const opt = el("option", "", `${prefix}${t.query}`);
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

function renderHighlightedContent(content, quote) {
  const box = el("div", "inspector-content");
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
    mark.scrollIntoView({ behavior: "smooth", block: "center" });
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
    const idSpan = el("span", "mono", chunk.chunk_id.slice(0, 8));
    idSpan.title = chunk.chunk_id;
    facts.appendChild(idSpan);

    meta.appendChild(facts);
    body.appendChild(meta);
    body.appendChild(renderHighlightedContent(chunk.content, quote));
  } catch (err) {
    clearEl(body);
    if (err.status === 404) {
      const box = el("div", "notice notice-warn");
      box.appendChild(el("strong", "", "Фрагмент больше недоступен (HTTP 404). "));
      box.appendChild(
        document.createTextNode(
          "Документ мог быть переиндексирован, либо указанный идентификатор не относится к выбранной теме.",
        ),
      );
      body.appendChild(box);
    } else {
      body.appendChild(el("div", "notice notice-err", `Ошибка загрузки фрагмента: ${err.message}`));
    }
  }
}

function renderChatResponse(data) {
  const box = $("chat-result");
  clearEl(box);
  box.classList.remove("hidden", "answer-pane-ok", "answer-pane-abstain");

  if (!data.has_answer_in_corpus) {
    box.classList.add("answer-pane-abstain");
    const meta = el("div", "answer-meta");
    meta.appendChild(el("span", "dot dot-warn"));
    meta.appendChild(document.createTextNode("Нет подтверждённых данных в корпусе"));
    box.appendChild(meta);

    const lines = el("div", "answer-lines");
    lines.appendChild(el("div", "", data.answer));
    box.appendChild(lines);
    return;
  }

  box.classList.add("answer-pane-ok");
  const meta = el("div", "answer-meta");
  meta.appendChild(el("span", "dot dot-ok"));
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

async function handleCreateTopic(event) {
  event.preventDefault();
  const query = $("new-topic-query").value.trim();
  if (!query) return;
  const created = await apiJson("/api/v1/topics", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query }),
  });
  $("new-topic-query").value = "";
  $("form-new-topic").classList.add("hidden");
  await refreshTopics(created.topic_id);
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

function wireEvents() {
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

  $("btn-toggle-new-topic").addEventListener("click", () => {
    $("form-new-topic").classList.toggle("hidden");
    $("form-upload").classList.add("hidden");
  });
  $("btn-cancel-new-topic").addEventListener("click", () => $("form-new-topic").classList.add("hidden"));
  $("form-new-topic").addEventListener("submit", handleCreateTopic);

  $("btn-toggle-upload").addEventListener("click", () => {
    $("form-upload").classList.toggle("hidden");
    $("form-new-topic").classList.add("hidden");
  });
  $("btn-cancel-upload").addEventListener("click", () => $("form-upload").classList.add("hidden"));
  $("form-upload").addEventListener("submit", handleUpload);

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
