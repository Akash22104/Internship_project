const chatLog = document.getElementById("chat-log");
const form = document.getElementById("chat-form");
const input = document.getElementById("question-input");
const sendBtn = document.getElementById("send-btn");
const newChatBtn = document.getElementById("new-chat-btn");
const convList = document.getElementById("conversation-list");
const csrfToken = document.querySelector("[name=csrfmiddlewaretoken]").value;

let currentConversationId = null;
const emptyStateHtml = document.getElementById("empty-state").outerHTML;

const AGENT_LABELS = {
  hr_policy: "HR Policy",
  it_helpdesk: "IT Helpdesk",
  tech_docs: "Tech Docs",
  project_knowledge: "Project Knowledge",
  people_asset: "People & Assets",
  general_assistant: "General Assistant",
};

function agentLabel(name) {
  return AGENT_LABELS[name] || name.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function escapeHtml(str) {
  return str
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

// Minimal markdown -> HTML for the agents' output (### headings, **bold**, _italic_,
// `code`, - bullet lists, and blank-line paragraphs). Input is escaped first so this
// never introduces HTML from model output.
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
  bubble.classList.remove("pending");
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
    const body = document.createElement("pre");
    body.textContent = chunk.text;
    item.appendChild(header);
    item.appendChild(body);
    panel.appendChild(item);
  }
  row.querySelector(".msg-col").appendChild(panel);
}

// 👍/👎 buttons; clicking again clears the vote.
function attachFeedback(metaEl, messageId, current) {
  const wrap = document.createElement("span");
  wrap.className = "feedback";
  for (const [value, symbol] of [[1, "👍"], [-1, "👎"]]) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "feedback-btn" + (current === value ? " active" : "");
    btn.textContent = symbol;
    btn.title = value === 1 ? "Good answer" : "Bad answer";
    btn.addEventListener("click", async () => {
      const isActive = btn.classList.contains("active");
      const newValue = isActive ? null : value;
      try {
        const res = await fetch("/feedback/", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
          body: JSON.stringify({ message_id: messageId, value: newValue }),
        });
        if (!res.ok) return;
        wrap.querySelectorAll(".feedback-btn").forEach((b) => b.classList.remove("active"));
        if (newValue !== null) btn.classList.add("active");
      } catch {
        /* ignore transient errors */
      }
    });
    wrap.appendChild(btn);
  }
  metaEl.appendChild(wrap);
}

// Adds the route pills / resolved-note / timestamp footer under an already-filled bubble.
function appendMessageMeta(row, { route, resolvedNote, messageId, feedback }) {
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
  const time = document.createElement("span");
  time.className = "timestamp";
  time.textContent = formatTime(new Date());
  meta.appendChild(time);
  if (messageId) attachFeedback(meta, messageId, feedback ?? null);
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

function addConversationToSidebar(id, title) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "conv-item";
  btn.dataset.id = String(id);
  btn.textContent = title;
  btn.addEventListener("click", () => loadConversation(id));
  convList.prepend(btn);
}

async function loadConversation(id) {
  try {
    const res = await fetch(`/conversations/${id}/`);
    if (!res.ok) return;
    const data = await res.json();

    chatLog.innerHTML = "";
    setActiveConversation(data.id);

    for (const msg of data.messages) {
      if (msg.role === "user") {
        appendUserMessage(msg.content);
      } else {
        const row = appendPendingAssistantMessage();
        const bubble = row.querySelector(".msg");
        bubble.classList.remove("pending");
        bubble.innerHTML = renderMarkdown(msg.content);
        attachSourcesPanel(row, msg.chunks);
        appendMessageMeta(row, { route: msg.route, messageId: msg.id, feedback: msg.feedback });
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
  input.focus();
}

/* ---------- Sending / streaming ---------- */

async function sendQuestion(question) {
  hideEmptyState();
  appendUserMessage(question);
  const pendingRow = appendPendingAssistantMessage();

  sendBtn.disabled = true;
  input.disabled = true;

  try {
    const response = await fetch("/ask/", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken,
      },
      body: JSON.stringify({ question, conversation_id: currentConversationId }),
    });

    // Validation/config errors still come back as plain JSON.
    const contentType = response.headers.get("Content-Type") || "";
    if (!response.ok || contentType.includes("application/json")) {
      const data = await response.json();
      resolveAssistantMessage(pendingRow, { answer: `Error: ${data.error || "something went wrong."}`, isError: true });
      return;
    }

    // Streaming NDJSON: one JSON event per line (routing -> delta* -> chunks -> done -> saved).
    const bubble = pendingRow.querySelector(".msg");
    let accumulated = "";
    let route = [];
    let resolvedNote = "";
    let chunks = [];
    let saved = null;
    let errored = false;

    const handleEvent = (event) => {
      if (event.type === "routing") {
        route = event.route || [];
        if (event.standalone_question && event.standalone_question !== question) {
          resolvedNote = `Resolved to: "${event.standalone_question}"`;
        }
      } else if (event.type === "delta") {
        accumulated += event.text;
        bubble.classList.remove("pending");
        bubble.innerHTML = renderMarkdown(accumulated);
        chatLog.scrollTop = chatLog.scrollHeight;
      } else if (event.type === "chunks") {
        chunks = event.chunks || [];
      } else if (event.type === "saved") {
        saved = event;
      } else if (event.type === "error") {
        errored = true;
        bubble.classList.remove("pending");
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
      bubble.classList.remove("pending");
      attachSourcesPanel(pendingRow, chunks);
      appendMessageMeta(pendingRow, {
        route,
        resolvedNote,
        messageId: saved ? saved.message_id : null,
      });
      if (saved && currentConversationId === null) {
        addConversationToSidebar(saved.conversation_id, saved.title);
        setActiveConversation(saved.conversation_id);
      }
    }
  } catch (err) {
    resolveAssistantMessage(pendingRow, { answer: `Error: ${err.message}`, isError: true });
  } finally {
    sendBtn.disabled = false;
    input.disabled = false;
    input.focus();
  }
}

/* ---------- Event wiring ---------- */

form.addEventListener("submit", (event) => {
  event.preventDefault();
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
      input.value = chip.textContent;
      autoResize();
      input.focus();
    });
  });
}
bindSuggestionChips();

document.querySelectorAll(".conv-item").forEach((item) => {
  item.addEventListener("click", () => loadConversation(Number(item.dataset.id)));
});

newChatBtn.addEventListener("click", startNewChat);

input.focus();
// end of chat.js
