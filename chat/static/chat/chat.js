const chatLog = document.getElementById("chat-log");
const form = document.getElementById("chat-form");
const input = document.getElementById("question-input");
const csrfToken = document.querySelector("[name=csrfmiddlewaretoken]").value;

function appendMessage(role, text, meta) {
  const el = document.createElement("div");
  el.className = `msg ${role}`;
  el.textContent = text;
  if (meta) {
    const metaEl = document.createElement("span");
    metaEl.className = "meta";
    metaEl.textContent = meta;
    el.appendChild(metaEl);
  }
  chatLog.appendChild(el);
  chatLog.scrollTop = chatLog.scrollHeight;
  return el;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = input.value.trim();
  if (!question) return;

  appendMessage("user", question);
  input.value = "";
  input.disabled = true;

  const pending = appendMessage("assistant", "Routing to the right specialist agent(s)...");

  try {
    const response = await fetch("/ask/", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken,
      },
      body: JSON.stringify({ question }),
    });
    const data = await response.json();

    if (!response.ok) {
      pending.textContent = `Error: ${data.error || "something went wrong."}`;
    } else {
      let meta = "";
      if (data.standalone_question && data.standalone_question !== question) {
        meta += `Resolved to: ${data.standalone_question}\n`;
      }
      if (data.route && data.route.length) {
        meta += `Routed to: ${data.route.join(", ")}`;
      }
      pending.textContent = data.final_answer;
      if (meta) {
        const metaEl = document.createElement("span");
        metaEl.className = "meta";
        metaEl.textContent = meta;
        pending.appendChild(metaEl);
      }
    }
  } catch (err) {
    pending.textContent = `Error: ${err.message}`;
  } finally {
    input.disabled = false;
    input.focus();
  }
});
