const chatLog = document.getElementById("chat-log");
const form = document.getElementById("chat-form");
const input = document.getElementById("question-input");
const sendBtn = document.getElementById("send-btn");
const newChatBtn = document.getElementById("new-chat-btn");
const convList = document.getElementById("conversation-list");
const convSearch = document.getElementById("conv-search");
const themeToggle = document.getElementById("theme-toggle");
const sidebar = document.getElementById("sidebar");
const sidebarToggle = document.getElementById("sidebar-toggle");
const sidebarScrim = document.getElementById("sidebar-scrim");
const csrfToken = document.querySelector("[name=csrfmiddlewaretoken]").value;

let currentConversationId = null;
let abortController = null;
let isStreaming = false;
const emptyStateHtml = document.getElementById("empty-state").outerHTML;

const AGENT_LABELS = {
  hr_policy: "HR Policy",
  it_helpdesk: "IT Helpdesk",
  tech_docs: "Tech Docs",
  project_knowledge: "Project Knowledge",
  people_asset: "People & Assets",
  general_assistant: "General Assistant",
  it_ticket: "IT Ticket",
};

function agentLabel(name) {
  return AGENT_LABELS[name] || name.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

/* ---------- Theme ---------- */

themeToggle.addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  localStorage.setItem("theme", next);
});

/* ---------- Mobile sidebar ---------- */

function closeSidebar() {
  sidebar.classList.remove("open");
  sidebarScrim.classList.remove("show");
}

sidebarToggle.addEventListener("click", () => {
  if (window.innerWidth > 760) {
    // Desktop: collapse/expand the sidebar in place.
    document.querySelector(".layout").classList.toggle("sidebar-collapsed");
  } else {
    // Mobile: slide the off-canvas sidebar in/out.
    sidebar.classList.toggle("open");
    sidebarScrim.classList.toggle("show", sidebar.classList.contains("open"));
  }
});

sidebarScrim.addEventListener("click", closeSidebar);

/* ---------- Markdown ---------- */

function escapeHtml(str) {
  return str
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

// Minimal markdown -> HTML (### headings, **bold**, _italic_, `code`, - bullets, paragraphs).
// Input is escaped first so this never introduces HTML from model output.
function renderMarkdown(text) {
  const escaped = escapeHtml(text);
  const lines = escaped.split("\n");
  const html = [];
  let listOpen = false;

  const closeList = () => {
    if (listOpen) {
      html.push("</ul>");
      listOpen = false;
    }
  };

  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) {
      closeList();
      continue;
    }
    const heading = line.match(/^###\s+(.*)$/);
    if (heading) {
      closeList();
      html.push(`<h3>${inline(heading[1])}</h3>`);
      continue;
    }
    const bullet = line.match(/^[-*]\s+(.*)$/);
    if (bullet) {
      if (!listOpen) {
        html.push("<ul>");
        listOpen = true;
      }
      html.push(`<li>${inline(bullet[1])}</li>`);
      continue;
    }
    closeList();
    html.push(`<p>${inline(line)}</p>`);
  }
  closeList();
  return html.join("");
}

function inline(str) {
  return str
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|\s)_([^_]+)_(?=\s|$)/g, "$1<em>$2</em>");
}

function formatTime(date) {
  return date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

function hideEmptyState() {
  const emptyState = document.getElementById("empty-state");
  if (emptyState) emptyState.remove();
}

/* ---------- Message rendering ---------- */

function appendUserMessage(question) {
  const row = document.createElement("div");
  row.className = "msg-row user";
  row.innerHTML = `
    <div class="avatar">You</div>
    <div class="msg-col">
      <div class="msg"></div>
      <div class="msg-meta"><span class="timestamp">${formatTime(new Date())}</span></div>
    </div>
  `;
  row.querySelector(".msg").textContent = question;
  chatLog.appendChild(row);
  chatLog.scrollTop = chatLog.scrollHeight;
  return row;
}

function appendPendingAssistantMessage() {
  const row = document.createElement("div");
  row.className = "msg-row assistant";
  row.innerHTML = `
    <div class="avatar" aria-hidden="true">◆</div>
    <div class="msg-col">
      <div class="msg pending">
        <span class="typing-dot"></span><span class="typing-dot"></span><span class="typing-dot"></span>
      </div>
    </div>
  `;
  chatLog.appendChild(row);
  chatLog.scrollTop = chatLog.scrollHeight;
  return row;
}

function resolveAssistantMessage(row, { answer, isError, route, resolvedNote }) {
  const bubble = row.querySelector(".msg");
  bubble.classList.remove("pending", "streaming");
  if (isError) {
    bubble.classList.add("error");
    bubble.textContent = answer;
  } else {
    bubble.innerHTML = renderMarkdown(answer);
  }
  appendMessageMeta(row, { route, resolvedNote });
}

// Expandable panel showing the actual retrieved chunks the agents read.
function attachSourcesPanel(row, chunks) {
  if (!chunks || !chunks.length) return;
  const panel = document.createElement("details");
  panel.className = "sources-panel";
  const summary = document.createElement("summary");
  summary.textContent = `Sources — ${chunks.length} retrieved chunk${chunks.length > 1 ? "s" : ""}`;
  panel.appendChild(summary);
  for (const chunk of chunks) {
    const item = document.createElement("div");
    item.className = "source-chunk";
    const header = document.createElement("div");
    header.className = "source-chunk-header";
    header.textContent = `${agentLabel(chunk.domain)} · ${chunk.source}`;
    if (typeof chunk.score === "number") {
      const badge = document.createElement("span");
      badge.className = "score-badge";
      badge.textContent = `${Math.round(chunk.score * 100)}% match`;
      badge.title = "Cross-encoder relevance score";
      header.appendChild(badge);
    }
    const body = document.createElement("pre");
    body.textContent = chunk.text;
    item.appendChild(header);
    item.appendChild(body);
    panel.appendChild(item);
  }
  row.querySelector(".msg-col").appendChild(panel);
}

// 👍/👎 buttons; clicking again clears the vote.
function attachFeedback(actionsEl, messageId, current) {
  for (const [value, symbol] of [[1, "👍"], [-1, "👎"]]) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "msg-action-btn" + (current === value ? " active" : "");
    btn.textContent = symbol;
    btn.title = value === 1 ? "Good answer" : "Bad answer";
    btn.dataset.vote = String(value);
    btn.addEventListener("click", async () => {
      const isActive = btn.classList.contains("active");
      const newValue = isActive ? null : value;
      const note = newValue === -1
        ? (prompt("Optional: what should be improved?") || "").trim().slice(0, 500)
        : "";
      try {
        const res = await fetch("/feedback/", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
          body: JSON.stringify({ message_id: messageId, value: newValue, note }),
        });
        if (!res.ok) return;
        actionsEl.querySelectorAll("[data-vote]").forEach((b) => b.classList.remove("active"));
        if (newValue !== null) btn.classList.add("active");
      } catch {
        /* ignore transient errors */
      }
    });
    actionsEl.appendChild(btn);
  }
}

function attachTicketConfirmation(row, ticketRequest) {
  if (!ticketRequest || !ticketRequest.summary) return;

  const panel = document.createElement("div");
  panel.className = "ticket-confirmation";
  const summary = document.createElement("p");
  summary.textContent = `Ticket summary: ${ticketRequest.summary}`;
  panel.appendChild(summary);

  const controls = document.createElement("div");
  controls.className = "ticket-controls";
  const priority = document.createElement("select");
  for (const value of ["low", "normal", "high", "urgent"]) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = `${value[0].toUpperCase()}${value.slice(1)} priority`;
    priority.appendChild(option);
  }
  const create = document.createElement("button");
  create.type = "button";
  create.className = "auth-submit dialog-submit";
  create.textContent = "Create ticket";
  const idempotencyKey = (window.crypto?.randomUUID?.() || `${Date.now()}${Math.random()}`).replace(/[^A-Za-z0-9_-]/g, "");
  const status = document.createElement("span");
  status.className = "ticket-status";
  controls.append(priority, create, status);
  panel.appendChild(controls);

  create.addEventListener("click", async () => {
    create.disabled = true;
    status.textContent = "Creating…";
    try {
      const res = await fetch("/tickets/confirm/", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
        body: JSON.stringify({ summary: ticketRequest.summary, priority: priority.value, idempotency_key: idempotencyKey }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Ticket could not be created.");
      const triage = data.ticket.triage || {};
      const recommended = triage.recommended_priority ? ` · AI suggests ${triage.recommended_priority} priority` : "";
      status.textContent = `${data.created ? "Created" : "Already created"}: ${data.ticket.number} · ${triage.category || "other"}${recommended}`;
      if (triage.suggested_resolution) {
        const suggestion = document.createElement("p");
        suggestion.className = "ticket-triage-suggestion";
        suggestion.textContent = `Suggested documented fix: ${triage.suggested_resolution}`;
        panel.appendChild(suggestion);
      }
      priority.disabled = true;
      create.remove();
    } catch (error) {
      status.textContent = error.message || "Ticket could not be created.";
      create.disabled = false;
    }
  });

  row.querySelector(".msg-col").appendChild(panel);
}

function attachCopy(actionsEl, rawText) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "msg-action-btn";
  btn.textContent = "📋";
  btn.title = "Copy answer";
  btn.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(rawText);
      btn.textContent = "✓";
      btn.classList.add("flash");
      setTimeout(() => {
        btn.textContent = "📋";
        btn.classList.remove("flash");
      }, 1200);
    } catch {
      /* clipboard unavailable */
    }
  });
  actionsEl.appendChild(btn);
}

function attachRegenerate(actionsEl, question) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "msg-action-btn";
  btn.textContent = "↻";
  btn.title = "Regenerate answer";
  btn.addEventListener("click", () => {
    if (!isStreaming) sendQuestion(question);
  });
  actionsEl.appendChild(btn);
}

// Route pills / resolved-note / timestamp / action buttons under a filled bubble.
function appendMessageMeta(row, { route, resolvedNote, messageId, feedback, rawText, question, confidence }) {
  const meta = document.createElement("div");
  meta.className = "msg-meta";
  if (resolvedNote) {
    const note = document.createElement("span");
    note.className = "resolved-note";
    note.textContent = resolvedNote;
    meta.appendChild(note);
  }
  if (route && route.length) {
    for (const domain of route) {
      const pill = document.createElement("span");
      pill.className = "route-pill";
      pill.textContent = agentLabel(domain);
      meta.appendChild(pill);
    }
  }
  if (confidence && confidence.label) {
    const badge = document.createElement("span");
    badge.className = `confidence-badge ${confidence.label}`;
    const score = typeof confidence.score === "number" && confidence.score > 0
      ? ` (${Math.round(confidence.score * 100)}%)`
      : "";
    badge.textContent = `Evidence: ${confidence.label}${score}`;
    badge.title = "Evidence confidence is based on retrieved document relevance, not model certainty.";
    meta.appendChild(badge);
  }
  const time = document.createElement("span");
  time.className = "timestamp";
  time.textContent = formatTime(new Date());
  meta.appendChild(time);

  const actions = document.createElement("span");
  actions.className = "msg-actions";
  if (rawText) attachCopy(actions, rawText);
  if (question) attachRegenerate(actions, question);
  if (messageId) attachFeedback(actions, messageId, feedback ?? null);
  if (actions.childElementCount) meta.appendChild(actions);

  row.querySelector(".msg-col").appendChild(meta);
  chatLog.scrollTop = chatLog.scrollHeight;
  return meta;
}

function autoResize() {
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 160)}px`;
}

/* ---------- Sidebar / conversations ---------- */

function setActiveConversation(id) {
  currentConversationId = id;
  document.querySelectorAll(".conv-item").forEach((item) => {
    item.classList.toggle("active", String(id) === item.dataset.id);
  });
}

function bindConvItem(item) {
  const id = Number(item.dataset.id);
  item.querySelector(".conv-title").addEventListener("click", () => {
    loadConversation(id);
    closeSidebar();
  });

  item.querySelector(".rename").addEventListener("click", async (e) => {
    e.stopPropagation();
    const titleEl = item.querySelector(".conv-title");
    const title = prompt("Rename conversation:", titleEl.textContent.trim());
    if (!title || !title.trim()) return;
    try {
      const res = await fetch(`/conversations/${id}/rename/`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
        body: JSON.stringify({ title: title.trim() }),
      });
      if (res.ok) titleEl.textContent = (await res.json()).title;
    } catch {
      /* ignore */
    }
  });

  item.querySelector(".delete").addEventListener("click", async (e) => {
    e.stopPropagation();
    if (!confirm("Delete this conversation?")) return;
    try {
      const res = await fetch(`/conversations/${id}/delete/`, {
        method: "POST",
        headers: { "X-CSRFToken": csrfToken },
      });
      if (!res.ok) return;
      item.remove();
      if (currentConversationId === id) startNewChat();
    } catch {
      /* ignore */
    }
  });
}

function addConversationToSidebar(id, title) {
  const item = document.createElement("div");
  item.className = "conv-item";
  item.dataset.id = String(id);
  item.innerHTML = `
    <button type="button" class="conv-title"></button>
    <span class="conv-actions">
      <button type="button" class="conv-action rename" title="Rename">
        <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M17 3a2.8 2.8 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/></svg>
      </button>
      <button type="button" class="conv-action delete" title="Delete">
        <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M3 6h18M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2m3 0v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/></svg>
      </button>
    </span>`;
  item.querySelector(".conv-title").textContent = title;
  bindConvItem(item);
  convList.prepend(item);
}

convSearch.addEventListener("input", () => {
  const q = convSearch.value.trim().toLowerCase();
  document.querySelectorAll(".conv-item").forEach((item) => {
    const title = item.querySelector(".conv-title").textContent.toLowerCase();
    item.style.display = title.includes(q) ? "" : "none";
  });
});

async function loadConversation(id) {
  try {
    const res = await fetch(`/conversations/${id}/`);
    if (!res.ok) return;
    const data = await res.json();

    chatLog.innerHTML = "";
    setActiveConversation(data.id);

    let lastQuestion = null;
    for (const msg of data.messages) {
      if (msg.role === "user") {
        lastQuestion = msg.content;
        appendUserMessage(msg.content);
      } else {
        const row = appendPendingAssistantMessage();
        const bubble = row.querySelector(".msg");
        bubble.classList.remove("pending");
        bubble.innerHTML = renderMarkdown(msg.content);
        attachSourcesPanel(row, msg.chunks);
        appendMessageMeta(row, {
          route: msg.route,
          confidence: msg.confidence,
          messageId: msg.id,
          feedback: msg.feedback,
          rawText: msg.content,
          question: lastQuestion,
        });
      }
    }
    chatLog.scrollTop = chatLog.scrollHeight;
  } catch {
    /* leave current view on failure */
  }
}

function startNewChat() {
  setActiveConversation(null);
  chatLog.innerHTML = emptyStateHtml;
  bindSuggestionChips();
  closeSidebar();
  input.focus();
}

/* ---------- Sending / streaming ---------- */

function setStreaming(on) {
  isStreaming = on;
  sendBtn.classList.toggle("stop-mode", on);
  sendBtn.title = on ? "Stop generating" : "Send message";
  input.disabled = on;
  sendBtn.disabled = false;
}

async function sendQuestion(question) {
  hideEmptyState();
  appendUserMessage(question);
  const pendingRow = appendPendingAssistantMessage();
  const bubble = pendingRow.querySelector(".msg");

  setStreaming(true);
  abortController = new AbortController();

  let accumulated = "";
  let route = [];
  let resolvedNote = "";
  let chunks = [];
  let saved = null;
  let confidence = { score: 0, label: "unverified" };
  let ticketRequest = null;
  let errored = false;
  let cachedAnswer = false;

  try {
    const response = await fetch("/ask/", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken,
      },
      body: JSON.stringify({ question, conversation_id: currentConversationId }),
      signal: abortController.signal,
    });

    // Validation/config errors still come back as plain JSON.
    const contentType = response.headers.get("Content-Type") || "";
    if (!response.ok || contentType.includes("application/json")) {
      const data = await response.json();
      resolveAssistantMessage(pendingRow, { answer: `Error: ${data.error || "something went wrong."}`, isError: true });
      return;
    }

    // Streaming NDJSON: one JSON event per line (routing -> delta* -> chunks -> done -> saved).
    const handleEvent = (event) => {
      if (event.type === "routing") {
        route = event.route || [];
        if (event.standalone_question && event.standalone_question !== question) {
          resolvedNote = `Resolved to: "${event.standalone_question}"`;
        }
      } else if (event.type === "delta") {
        accumulated += event.text;
        bubble.classList.remove("pending");
        bubble.classList.add("streaming");
        bubble.innerHTML = renderMarkdown(accumulated);
        chatLog.scrollTop = chatLog.scrollHeight;
      } else if (event.type === "chunks") {
        chunks = event.chunks || [];
      } else if (event.type === "ticket_confirmation") {
        ticketRequest = { summary: event.summary || "" };
      } else if (event.type === "saved") {
        saved = event;
      } else if (event.type === "done" && event.cached) {
        cachedAnswer = true;
        confidence = event.confidence || confidence;
      } else if (event.type === "done") {
        confidence = event.confidence || confidence;
      } else if (event.type === "error") {
        errored = true;
        bubble.classList.remove("pending", "streaming");
        bubble.classList.add("error");
        bubble.textContent = `Error: ${event.error}`;
      }
    };

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop(); // keep any incomplete trailing line
      for (const line of lines) {
        if (line.trim()) handleEvent(JSON.parse(line));
      }
    }
    if (buffer.trim()) handleEvent(JSON.parse(buffer));

    if (!errored) {
      bubble.classList.remove("pending", "streaming");
      attachSourcesPanel(pendingRow, chunks);
      appendMessageMeta(pendingRow, {
        route,
        confidence,
        resolvedNote: cachedAnswer ? [resolvedNote, "⚡ instant (cached)"].filter(Boolean).join(" · ") : resolvedNote,
        messageId: saved ? saved.message_id : null,
        rawText: accumulated,
        question,
      });
      attachTicketConfirmation(pendingRow, ticketRequest);
      if (saved && currentConversationId === null) {
        addConversationToSidebar(saved.conversation_id, saved.title);
        setActiveConversation(saved.conversation_id);
      }
    }
  } catch (err) {
    if (err.name === "AbortError") {
      bubble.classList.remove("pending", "streaming");
      if (accumulated) {
        bubble.innerHTML = renderMarkdown(accumulated);
        appendMessageMeta(pendingRow, { route, resolvedNote: "◼ stopped — not saved", rawText: accumulated, question });
      } else {
        bubble.textContent = "◼ Generation stopped.";
      }
    } else {
      resolveAssistantMessage(pendingRow, { answer: `Error: ${err.message}`, isError: true });
    }
  } finally {
    setStreaming(false);
    abortController = null;
    input.focus();
  }
}

/* ---------- Event wiring ---------- */

form.addEventListener("submit", (event) => {
  event.preventDefault();
  if (isStreaming) {
    if (abortController) abortController.abort();
    return;
  }
  const question = input.value.trim();
  if (!question) return;
  input.value = "";
  autoResize();
  sendQuestion(question);
});

input.addEventListener("input", autoResize);

input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    form.requestSubmit();
  }
});

function bindSuggestionChips() {
  document.querySelectorAll(".suggestion-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      input.value = chip.dataset.q || chip.textContent.trim();
      autoResize();
      input.focus();
    });
  });
}
bindSuggestionChips();

document.querySelectorAll(".conv-item").forEach(bindConvItem);

newChatBtn.addEventListener("click", startNewChat);

/* ---------- Document upload (staff only) ---------- */

async function watchIngestionJob(jobId, statusEl, source) {
  const maxAttempts = 120;
  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    await new Promise((resolve) => setTimeout(resolve, 2000));
    try {
      const res = await fetch(`/knowledge-jobs/${jobId}/`);
      const job = await res.json();
      if (!res.ok) throw new Error(job.error || "Could not read ingestion status.");
      if (job.status === "completed") {
        statusEl.textContent = `✓ Indexed ${job.chunks_added} chunks from "${source}" (version ${job.version}).`;
        return true;
      }
      if (job.status === "failed") {
        statusEl.textContent = `Indexing failed: ${job.error || "Please check the worker log and retry."}`;
        return false;
      }
      statusEl.textContent = `Knowledge job ${job.status}… Keep the knowledge worker running.`;
    } catch (error) {
      statusEl.textContent = error.message || "Could not read ingestion status.";
      return false;
    }
  }
  statusEl.textContent = "Still queued. Check that `python manage.py process_knowledge_jobs` is running.";
  return false;
}

const uploadBtn = document.getElementById("upload-btn");
if (uploadBtn) {
  const uploadDialog = document.getElementById("upload-dialog");
  const uploadForm = document.getElementById("upload-form");
  const uploadStatus = document.getElementById("upload-status");

  uploadBtn.addEventListener("click", () => {
    uploadStatus.textContent = "";
    uploadDialog.showModal();
  });

  document.getElementById("upload-cancel").addEventListener("click", () => uploadDialog.close());

  uploadForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const formData = new FormData(uploadForm);
    uploadStatus.textContent = "Uploading document to the indexing queue…";
    try {
      const res = await fetch("/upload/", {
        method: "POST",
        headers: { "X-CSRFToken": csrfToken },
        body: formData,
      });
      const data = await res.json();
      if (!res.ok) {
        uploadStatus.textContent = data.error || "Upload failed.";
        return;
      }
      uploadStatus.textContent = `Queued "${data.source}" for indexing.`;
      uploadForm.querySelector("input[type=file]").value = "";
      void watchIngestionJob(data.job_id, uploadStatus, data.source);
    } catch {
      uploadStatus.textContent = "Upload failed — check your connection.";
    }
  });
}

const removeFaceBtn = document.getElementById("remove-face-btn");
if (removeFaceBtn) {
  removeFaceBtn.addEventListener("click", async () => {
    if (!confirm("Remove your stored face profile? You will need your password to sign in afterward, or set up Face ID again.")) return;
    const res = await fetch("/accounts/face-profile/delete/", {
      method: "POST",
      headers: { "X-CSRFToken": csrfToken },
    });
    if (res.ok) removeFaceBtn.remove();
  });
}

/* ---------- Manual policy/data entry (staff only) ---------- */

const addTextBtn = document.getElementById("add-text-btn");
if (addTextBtn) {
  const textDialog = document.getElementById("text-dialog");
  const textForm = document.getElementById("text-form");
  const textStatus = document.getElementById("text-status");

  addTextBtn.addEventListener("click", () => {
    textStatus.textContent = "";
    textDialog.showModal();
  });

  document.getElementById("text-cancel").addEventListener("click", () => textDialog.close());

  textForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const formData = new FormData(textForm);
    textStatus.textContent = "Saving to the indexing queue…";
    try {
      const res = await fetch("/add-text/", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
        body: JSON.stringify({
          domain: formData.get("domain"),
          title: formData.get("title"),
          content: formData.get("content"),
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        textStatus.textContent = data.error || "Could not save the policy/data.";
        return;
      }
      textStatus.textContent = `Queued "${data.source}" for indexing.`;
      textForm.reset();
      void watchIngestionJob(data.job_id, textStatus, data.source);
    } catch {
      textStatus.textContent = "Could not save the policy/data — check your connection.";
    }
  });
}

/* ---------- Voice input (Web Speech API) ---------- */

const micBtn = document.getElementById("mic-btn");
const micStatus = document.getElementById("mic-status");
const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;

// Why speech recognition failed, in words the employee can act on.
const MIC_ERRORS = {
  "not-allowed": window.isSecureContext
    ? "Microphone access is blocked. Allow it from the address bar's site settings, then try again."
    : "Voice input needs a secure page. Open the app over https:// or at http://localhost.",
  "service-not-allowed": "This browser doesn't allow speech recognition here. Try Chrome, Edge or Safari.",
  "audio-capture": "No microphone was found, or another app is using it.",
  network: "The browser's speech service couldn't be reached. Check your connection; Brave and some Chromium builds don't include it — try Chrome, Edge or Safari.",
  "no-speech": "Didn't hear anything. Click the mic and speak again.",
  "language-not-supported": "Speech recognition doesn't support the selected language in this browser.",
};

function setMicStatus(message, isError = false) {
  if (!micStatus) return;
  micStatus.textContent = message;
  micStatus.classList.toggle("error", isError);
  micStatus.hidden = !message;
}

if (micBtn && SpeechRec) {
  const recognition = new SpeechRec();
  recognition.lang = "en-IN";
  recognition.interimResults = false;
  recognition.maxAlternatives = 1;
  let listening = false;

  const stopListening = () => {
    listening = false;
    micBtn.classList.remove("recording");
    micBtn.setAttribute("aria-pressed", "false");
  };

  recognition.onstart = () => setMicStatus("Listening… click the mic again to stop.");
  recognition.onresult = (event) => {
    const transcript = event.results[0][0].transcript;
    input.value = input.value ? `${input.value} ${transcript}` : transcript;
    autoResize();
    input.focus();
    setMicStatus("");
  };
  recognition.onend = () => {
    stopListening();
    if (micStatus && !micStatus.classList.contains("error")) setMicStatus("");
  };
  recognition.onerror = (event) => {
    stopListening();
    if (event.error === "aborted") return; // stopped by the user
    setMicStatus(MIC_ERRORS[event.error] || `Voice input failed (${event.error}).`, true);
  };

  micBtn.addEventListener("click", () => {
    if (listening) {
      recognition.stop();
      return;
    }
    setMicStatus("");
    try {
      recognition.start();
    } catch {
      // start() throws if a previous session hasn't fully ended yet.
      recognition.abort();
      setMicStatus("Voice input was still busy. Click the mic again.", true);
      return;
    }
    listening = true;
    micBtn.classList.add("recording");
    micBtn.setAttribute("aria-pressed", "true");
  });
} else if (micBtn) {
  // Firefox and some browsers have no speech recognition: explain instead of hiding the button.
  micBtn.disabled = true;
  micBtn.title = "Voice input isn't supported in this browser. Try Chrome, Edge or Safari.";
}

/* ---------- KB manager (inside the upload dialog) ---------- */

const kbList = document.getElementById("kb-list");
if (kbList && uploadBtn) {
  const domainSelect = document.querySelector("#upload-form select[name=domain]");

  async function loadKbList() {
    kbList.innerHTML = '<span class="kb-tag">Loading...</span>';
    try {
      const res = await fetch(`/kb/${domainSelect.value}/`);
      if (!res.ok) throw new Error();
      const data = await res.json();
      kbList.innerHTML = "";
      if (!data.documents.length) {
        kbList.innerHTML = '<span class="kb-tag">No documents yet.</span>';
        return;
      }
      for (const doc of data.documents) {
        const item = document.createElement("div");
        item.className = "kb-item";
        const name = document.createElement("span");
        name.className = "kb-name";
        name.textContent = doc.source;
        item.appendChild(name);
        const tag = document.createElement("span");
        tag.className = "kb-tag";
        const type = doc.source_type === "manual" ? "manual" : doc.uploaded ? "uploaded" : "built-in";
        tag.textContent = doc.version ? `${type} · v${doc.version}` : type;
        item.appendChild(tag);
        if (doc.uploaded) {
          const del = document.createElement("button");
          del.type = "button";
          del.className = "kb-del";
          del.title = "Remove from knowledge base";
          del.textContent = "🗑";
          del.addEventListener("click", async () => {
            if (!confirm(`Remove "${doc.source}" from the knowledge base?`)) return;
            const r = await fetch("/kb-delete/", {
              method: "POST",
              headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
              body: JSON.stringify({ domain: domainSelect.value, source: doc.source }),
            });
            if (r.ok) loadKbList();
          });
          item.appendChild(del);
        }
        kbList.appendChild(item);
      }
    } catch {
      kbList.innerHTML = '<span class="kb-tag">Could not load documents.</span>';
    }
  }

  domainSelect.addEventListener("change", loadKbList);
  uploadBtn.addEventListener("click", loadKbList);
  document.getElementById("upload-form").addEventListener("submit", () => {
    setTimeout(loadKbList, 1500); // refresh the list once indexing finishes
  });
}

input.focus();
