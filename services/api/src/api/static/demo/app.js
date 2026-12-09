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
  searching: "Поиск",
  filtering: "Отбор",
  ingesting: "Парсинг и индексация",
  overview: "Обзор",
  hypotheses: "Гипотезы",
  novelty_check: "Проверка новизны",
  ranking: "Ранжирование",
  completed: "Завершено",
  failed: "Ошибка",
};

const NOVELTY_LABELS = {
  published: "Опубликовано",
  partially_studied: "Частично изучено",
  no_analogues: "Аналогов не найдено",
};

const SCORE_LABELS = {
  novelty: "Новизна",
  verifiability: "Проверяемость",
  expected_effect: "Ожидаемый эффект",
  verification_cost: "Доступность проверки",
};

const state = {
  topics: [],
  selectedTopicId: null,
  selectedTopic: null,
  activeCiteBtn: null,
};

const $ = (id) => document.getElementById(id);

function clearEl(el) {
  while (el.firstChild) {
    el.removeChild(el.firstChild);
  }
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function setPill(node, text, kind) {
  node.textContent = text;
  node.className = `pill pill-${kind}`;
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
    ["health-s3", "S3 (SeaweedFS)", "s3"],
  ];
  try {
    const response = await fetch("/health/ready");
    const data = await response.json();
    for (const [id, label, key] of map) {
      const comp = data[key];
      const up = comp && comp.status === "up";
      setPill($(id), `${label}: ${up ? "UP" : "DOWN"}`, up ? "ok" : "err");
    }
  } catch {
    for (const [id, label] of map) {
      setPill($(id), `${label}: недоступно`, "err");
    }
  }
}

function renderStepper(stage) {
  const container = $("stage-stepper");
  clearEl(container);
  const currentIdx = STAGES.indexOf(stage);
  for (let i = 0; i < STAGES.length; i++) {
    const s = STAGES[i];
    let cls = "step-item";
    if (stage === "failed") {
      cls += " step-item";
    } else if (stage === "completed" || (currentIdx >= 0 && i < currentIdx)) {
      cls += " step-done";
    } else if (i === currentIdx) {
      cls += " step-active";
    }
    container.appendChild(el("span", cls, STAGE_LABELS[s] || s));
  }
  if (stage === "failed") {
    container.appendChild(el("span", "step-item step-failed", "Ошибка"));
  }
}

function renderTopicMeta(topic) {
  state.selectedTopic = topic;
  const stageEl = $("topic-stage");
  const stageLabel = STAGE_LABELS[topic.stage] || topic.stage;
  const kind = topic.stage === "completed"
    ? "ok"
    : topic.stage === "failed"
      ? "err"
      : topic.stage === "awaiting_plan_approval"
        ? "warn"
        : "info";
  setPill(stageEl, `${stageLabel} (${topic.stage})`, kind);
  $("topic-id-badge").textContent = topic.topic_id;
  renderStepper(topic.stage);

  // Plan box
  const planBox = $("plan-box");
  const planList = $("plan-queries");
  clearEl(planList);
  if (topic.stage === "awaiting_plan_approval" && topic.search_plan && topic.search_plan.sub_questions) {
    for (const sq of topic.search_plan.sub_questions) {
      const li = el("li");
      li.appendChild(el("strong", "", `${sq.sub_question}: `));
      li.appendChild(document.createTextNode((sq.search_queries || []).join(" · ")));
      planList.appendChild(li);
    }
    planBox.classList.remove("hidden");
  } else {
    planBox.classList.add("hidden");
  }

  // Error box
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
      btn.title = "Экспорт доступен после завершения обработки темы (completed)";
    }
  }
}

async function refreshTopicDetails(topicId) {
  if (!topicId) return;
  try {
    const topic = await apiJson(`/api/v1/topics/${topicId}`);
    renderTopicMeta(topic);
  } catch (err) {
    setPill($("topic-stage"), `Ошибка: ${err.message}`, "err");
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
    $("funnel-found").textContent = "—";
    $("funnel-dedup").textContent = "—";
    $("funnel-relevant").textContent = "—";
    $("funnel-full").textContent = "—";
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
            : "Гипотезы появятся после завершения этапов генерации и ранжирования.",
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
  const card = el("article", "hyp-card");
  const top = el("div", "hyp-top");
  const left = el("div", "stage-badges");
  left.appendChild(el("span", "pill pill-info", `Гипотеза #${idx} · Ранг ${Number(h.rank_score || 0).toFixed(2)}`));
  left.appendChild(
    el("span", "pill pill-warn", NOVELTY_LABELS[h.novelty_verdict] || h.novelty_verdict),
  );
  left.appendChild(el("span", "pill pill-muted", `Проверяемость: ${h.verifiability_score}/5`));
  top.appendChild(left);
  card.appendChild(top);

  card.appendChild(el("p", "hyp-statement", h.statement));

  const grid = el("div", "hyp-grid");
  const fields = [
    ["Механизм", h.mechanism],
    ["Ожидаемый эффект", h.expected_effect],
    [
      "План проверки",
      `${h.verification_method} (метрика: ${h.verification_plan.measurable_metric}; трудоёмкость: ${h.verification_plan.estimated_effort})`,
    ],
    ["Риски и ограничения", h.risks_and_limitations],
  ];
  for (const [label, value] of fields) {
    const f = el("div", "hyp-field");
    f.appendChild(el("strong", "", label));
    f.appendChild(document.createTextNode(value || "—"));
    grid.appendChild(f);
  }
  card.appendChild(grid);

  if (h.score_breakdown) {
    const scoresRow = el("div", "scores-row");
    for (const [k, v] of Object.entries(h.score_breakdown)) {
      const box = el("div", "score-bar");
      box.appendChild(el("span", "", `${SCORE_LABELS[k] || k}: ${Math.round(Number(v) * 100)}%`));
      const track = el("div", "score-track");
      const fill = el("div", "score-fill");
      fill.style.width = `${Math.max(0, Math.min(100, Number(v) * 100))}%`;
      track.appendChild(fill);
      box.appendChild(track);
      scoresRow.appendChild(box);
    }
    card.appendChild(scoresRow);
  }

  if (h.supporting_claims && h.supporting_claims.length) {
    const claims = el("div", "claims-list");
    claims.appendChild(el("strong", "field-label", "Доказательная база (кликабельные цитаты)"));
    h.supporting_claims.forEach((sc, cIdx) => {
      const row = el("div", "claim-row");
      const btn = el("button", "cite-btn", `[${cIdx + 1}]`);
      btn.type = "button";
      btn.addEventListener("click", () => {
        inspectChunk(state.selectedTopicId, sc.citation.chunk_id, sc.citation.quote, btn);
        $("inspector-card").scrollIntoView({ behavior: "smooth", block: "nearest" });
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
      const opt = el("option", "", `[${STAGE_LABELS[t.stage] || t.stage}] ${t.query}`);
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
  box.appendChild(el("mark", "", content.slice(idx, idx + quote.length)));
  box.appendChild(document.createTextNode(content.slice(idx + quote.length)));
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
  body.appendChild(el("div", "status-line", "Загрузка фрагмента из базы…"));

  try {
    const chunk = await apiJson(`/api/v1/topics/${topicId}/chunks/${encodeURIComponent(chunkId)}`);
    clearEl(body);
    const meta = el("div", "inspector-meta");
    meta.appendChild(el("div", "inspector-title", chunk.title));
    const tags = el("div", "inspector-tags");
    tags.appendChild(el("span", "pill pill-info", chunk.page ? `Страница ${chunk.page}` : "Без номера страницы"));
    tags.appendChild(el("span", "pill pill-muted", `Раздел: ${chunk.section || "Без раздела"}`));
    tags.appendChild(el("span", "pill pill-muted mono", `chunk: ${chunk.chunk_id}`));
    meta.appendChild(tags);
    body.appendChild(meta);
    body.appendChild(renderHighlightedContent(chunk.content, quote));
  } catch (err) {
    clearEl(body);
    if (err.status === 404) {
      const box = el("div", "alert alert-warn");
      box.appendChild(el("strong", "", "Фрагмент больше недоступен (HTTP 404). "));
      box.appendChild(
        document.createTextNode(
          "Документ мог быть переиндексирован (старые ссылки на фрагменты заменяются новыми), либо указанный chunk_id не принадлежит выбранной теме.",
        ),
      );
      body.appendChild(box);
    } else {
      const box = el("div", "alert alert-danger", `Ошибка загрузки фрагмента: ${err.message}`);
      body.appendChild(box);
    }
  }
}

function renderChatResponse(data) {
  const box = $("chat-result");
  clearEl(box);
  box.classList.remove("hidden", "chat-result-ok", "chat-result-abstain");

  if (!data.has_answer_in_corpus) {
    box.classList.add("chat-result-abstain");
    box.appendChild(
      el("span", "pill pill-warn", "Честный отказ — подтверждённых данных в корпусе нет (ФТ-16)"),
    );
    box.appendChild(el("p", "answer-lines", data.answer));
    box.appendChild(el("div", "muted", "Цитат: 0"));
    return;
  }

  box.classList.add("chat-result-ok");
  box.appendChild(
    el("span", "pill pill-ok", `Подтверждено корпусом · Цитат: ${data.citations.length}`),
  );

  const linesWrap = el("div", "answer-lines");
  const citeRegex = /\[(\d+)\]/g;
  for (const line of String(data.answer || "").split("\n")) {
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
    const strip = el("div", "citations-strip");
    data.citations.forEach((c, idx) => {
      const row = el("div", "citation-item");
      const btn = el("button", "cite-btn", `[${idx + 1}]`);
      btn.type = "button";
      btn.addEventListener("click", () => {
        inspectChunk(state.selectedTopicId, c.chunk_id, c.quote, btn);
      });
      row.appendChild(btn);
      row.appendChild(
        document.createTextNode(`${c.title} · ${c.section_or_page} — «${c.quote}»`),
      );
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
    statusEl.textContent = `Файл принят (paper_id: ${paper.paper_id}). Ожидание парсинга…`;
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
  $("btn-approve-plan").disabled = true;
  try {
    await apiJson(`/api/v1/topics/${topic.topic_id}/plan`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...topic.search_plan, approved: true }),
    });
    await refreshTopics(topic.topic_id);
  } finally {
    $("btn-approve-plan").disabled = false;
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
  $("btn-retry-topic").addEventListener("click", handleRetryTopic);
  $("form-chat").addEventListener("submit", handleChatSubmit);

  document.querySelectorAll(".chip[data-question]").forEach((btn) => {
    btn.addEventListener("click", () => {
      $("chat-question").value = btn.dataset.question;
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
