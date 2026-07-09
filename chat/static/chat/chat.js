const chatLog = document.getElementById("chat-log");
const emptyState = document.getElementById("empty-state");
const form = document.getElementById("chat-form");
const input = document.getElementById("question-input");
const sendBtn = document.getElementById("send-btn");
const newChatBtn = document.getElementById("new-chat-btn");
const csrfToken = document.querySelector("[name=csrfmiddlewaretoken]").value;

const AGENT_LABELS = {
  hr_policy: "HR Policy",
  it_helpdesk: "IT Helpdesk",
  tech_docs: "Tech Docs",
  project_knowledge: "Project Knowledge",
  people_asset: "People & Assets",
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

// Adds the route pills / resolved-note / timestamp footer under an already-filled bubble.
function appendMessageMeta(row, { route, resolvedNote }) {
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
  row.querySelector(".msg-col").appendChild(meta);

  chatLog.scrollTop = chatLog.scrollHeight;
}

function autoResize() {
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 160)}px`;
}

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
      body: JSON.stringify({ question }),
    });

    // Validation/config errors still come back as plain JSON.
    const contentType = response.headers.get("Content-Type") || "";
    if (!response.ok || contentType.includes("application/json")) {
      const data = await response.json();
      resolveAssistantMessage(pendingRow, { answer: `Error: ${data.error || "something went wrong."}`, isError: true });
      return;
    }

    // Streaming NDJSON: one JSON event per line (routing -> delta* -> done).
    const bubble = pendingRow.querySelector(".msg");
    let accumulated = "";
    let route = [];
    let resolvedNote = "";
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
      appendMessageMeta(pendingRow, { route, resolvedNote });
    }
  } catch (err) {
    resolveAssistantMessage(pendingRow, { answer: `Error: ${err.message}`, isError: true });
  } finally {
    sendBtn.disabled = false;
    input.disabled = false;
    input.focus();
  }
}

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

document.querySelectorAll(".suggestion-chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    input.value = chip.textContent;
    autoResize();
    input.focus();
  });
});

newChatBtn.addEventListener("click", async () => {
  try {
    await fetch("/reset/", { method: "POST", headers: { "X-CSRFToken": csrfToken } });
  } catch {
    // Reload happens regardless; session clears server-side once the request lands.
  }
  location.reload();
});

input.focus();
