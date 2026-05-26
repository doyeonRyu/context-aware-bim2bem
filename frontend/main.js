const chatLog = document.getElementById("chat-log");
const composer = document.getElementById("composer");
const promptInput = document.getElementById("prompt");
const sendButton = composer.querySelector(".send-button");

if (window.marked) {
  window.marked.setOptions({ gfm: true, breaks: true });
}

function renderMarkdown(text) {
  if (window.marked) {
    return window.marked.parse(text);
  }
  const div = document.createElement("div");
  div.textContent = text;
  return div.innerHTML;
}

document.querySelectorAll(".message-body").forEach((el) => {
  el.innerHTML = renderMarkdown(el.textContent.trim());
});

function appendMessage(role, body, evidence = []) {
  const article = document.createElement("article");
  article.className = `message ${role}`;

  const roleDiv = document.createElement("div");
  roleDiv.className = "message-role";
  roleDiv.textContent = role === "user" ? "User" : "Assistant";

  const bodyDiv = document.createElement("div");
  bodyDiv.className = "message-body";
  bodyDiv.innerHTML = renderMarkdown(body);

  article.append(roleDiv, bodyDiv);

  if (evidence.length > 0) {
    const evidenceDiv = document.createElement("div");
    evidenceDiv.className = "message-evidence";
    evidence.forEach((item) => {
      const chip = document.createElement("span");
      chip.textContent = item;
      evidenceDiv.appendChild(chip);
    });
    article.appendChild(evidenceDiv);
  }

  chatLog.appendChild(article);
  chatLog.scrollTop = chatLog.scrollHeight;
}

async function requestAssistantResponse(prompt) {
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ prompt }),
  });

  if (!response.ok) {
    let message = "API request failed";
    try {
      const payload = await response.json();
      if (payload.error) {
        message = payload.error;
      }
    } catch (error) {
      // Ignore JSON parse failure and use the default message.
    }
    throw new Error(message);
  }

  return response.json();
}

composer.addEventListener("submit", async (event) => {
  event.preventDefault();
  const prompt = promptInput.value.trim();
  if (!prompt) {
    return;
  }

  appendMessage("user", prompt);
  promptInput.value = "";
  promptInput.disabled = true;
  sendButton.disabled = true;

  try {
    const response = await requestAssistantResponse(prompt);
    appendMessage("assistant", response.body, response.evidence || []);
  } catch (error) {
    appendMessage(
      "assistant",
      `API 연결에 실패했습니다: ${error.message}. 서버가 실행 중인지 확인해 주세요.`,
      ["API: /api/chat"],
    );
  } finally {
    promptInput.disabled = false;
    sendButton.disabled = false;
    promptInput.focus();
  }
});
