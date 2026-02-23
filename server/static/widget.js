/**
 * BotGPT Phase 5: Embeddable chat widget (vanilla JS).
 * Load via: <script src="https://your-api.com/widget.js" data-project-id="UUID" data-api-base="https://your-api.com"></script>
 * Connects to POST /api/query, displays answers; message history and scrolling on client.
 */
(function () {
  "use strict";

  var script = document.currentScript;
  var projectId = (script && script.getAttribute("data-project-id")) || "";
  var apiBase = (script && script.getAttribute("data-api-base")) || (window.location.origin || "").replace(/\/$/, "");

  var config = {
    bot_name: "Assistant",
    avatar_url: "",
    theme_color: "#6366f1",
    welcome_message: "Hi! How can I help you today?",
  };

  var messages = [];
  var open = false;
  var container = null;
  var panel = null;
  var messagesEl = null;
  var inputEl = null;

  function injectStyles() {
    var style = document.createElement("style");
    style.textContent =
      "#botgpt-root{font-family:system-ui,-apple-system,sans-serif;box-sizing:border-box}" +
      "#botgpt-root *,#botgpt-root *::before,#botgpt-root *::after{box-sizing:border-box}" +
      ".botgpt-btn{position:fixed;bottom:20px;right:20px;width:56px;height:56px;border-radius:50%;border:none;cursor:pointer;box-shadow:0 4px 12px rgba(0,0,0,.15);display:flex;align-items:center;justify-content:center;z-index:2147483646;transition:transform .2s}" +
      ".botgpt-btn:hover{transform:scale(1.05)}" +
      ".botgpt-btn svg{width:28px;height:28px;fill:currentColor}" +
      ".botgpt-panel{position:fixed;bottom:90px;right:20px;width:380px;max-width:calc(100vw - 40px);height:520px;max-height:calc(100vh - 120px);border-radius:16px;box-shadow:0 8px 32px rgba(0,0,0,.2);display:flex;flex-direction:column;z-index:2147483645;overflow:hidden;transition:opacity .2s,transform .2s}" +
      ".botgpt-panel.hidden{opacity:0;pointer-events:none;transform:scale(0.95)}" +
      ".botgpt-header{padding:14px 16px;display:flex;align-items:center;gap:10px;flex-shrink:0}" +
      ".botgpt-avatar{width:40px;height:40px;border-radius:50%;background:rgba(0,0,0,.2);display:flex;align-items:center;justify-content:center;flex-shrink:0;overflow:hidden}" +
      ".botgpt-avatar img{width:100%;height:100%;object-fit:cover}" +
      ".botgpt-title{flex:1;min-width:0}" +
      ".botgpt-title strong{display:block;font-size:15px;font-weight:600}" +
      ".botgpt-title span{font-size:12px;opacity:.8}" +
      ".botgpt-close{width:36px;height:36px;border:none;border-radius:8px;background:transparent;cursor:pointer;display:flex;align-items:center;justify-content:center;opacity:.7}" +
      ".botgpt-close:hover{opacity:1;background:rgba(0,0,0,.08)}" +
      ".botgpt-messages{flex:1;overflow-y:auto;padding:16px;display:flex;flex-direction:column;gap:12px}" +
      ".botgpt-msg{padding:10px 14px;border-radius:12px;max-width:90%;word-wrap:break-word;font-size:14px;line-height:1.5}" +
      ".botgpt-msg.user{margin-left:auto;border-bottom-right-radius:4px}" +
      ".botgpt-msg.bot{border-bottom-left-radius:4px}" +
      ".botgpt-msg.bot.typing{color:inherit;opacity:.8}" +
      ".botgpt-form{padding:12px 16px;border-top:1px solid rgba(0,0,0,.08);flex-shrink:0;display:flex;gap:8px}" +
      ".botgpt-input{flex:1;padding:10px 14px;border:1px solid rgba(0,0,0,.12);border-radius:20px;font-size:14px;outline:none}" +
      ".botgpt-input:focus{border-color:inherit;box-shadow:0 0 0 2px rgba(99,102,241,.25)}" +
      ".botgpt-send{width:40px;height:40px;border:none;border-radius:50%;cursor:pointer;display:flex;align-items:center;justify-content:center;flex-shrink:0}" +
      ".botgpt-send:disabled{opacity:.5;cursor:not-allowed}";
    document.head.appendChild(style);
  }

  function createButton() {
    var btn = document.createElement("button");
    btn.className = "botgpt-btn";
    btn.type = "button";
    btn.setAttribute("aria-label", "Open chat");
    btn.innerHTML =
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M20 2H4c-1.1 0-2 .9-2 2v18l4-4h14c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2-2zm0 14H6l-2 2V4h16v12z"/></svg>';
    return btn;
  }

  function createPanel() {
    var wrap = document.createElement("div");
    wrap.className = "botgpt-panel hidden";
    wrap.id = "botgpt-panel";

    var header = document.createElement("div");
    header.className = "botgpt-header";

    var avatar = document.createElement("div");
    avatar.className = "botgpt-avatar";
    if (config.avatar_url) {
      var img = document.createElement("img");
      img.src = config.avatar_url;
      img.alt = "";
      avatar.appendChild(img);
    } else {
      avatar.innerHTML =
        '<svg width="24" height="24" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm0 3c1.66 0 3 1.34 3 3s-1.34 3-3 3-3-1.34-3-3 1.34-3 3-3zm0 14.2c-2.5 0-4.71-1.28-6-3.22.03-1.99 4-3.08 6-3.08 1.99 0 5.97 1.09 6 3.08-1.29 1.94-3.5 3.22-6 3.22z"/></svg>';
    }

    var title = document.createElement("div");
    title.className = "botgpt-title";
    title.innerHTML = "<strong>" + escapeHtml(config.bot_name) + "</strong><span>Typically replies instantly</span>";

    var closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "botgpt-close";
    closeBtn.setAttribute("aria-label", "Close");
    closeBtn.innerHTML =
      '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 6L6 18M6 6l12 12"/></svg>';

    header.appendChild(avatar);
    header.appendChild(title);
    header.appendChild(closeBtn);

    var messagesDiv = document.createElement("div");
    messagesDiv.className = "botgpt-messages";
    messagesDiv.setAttribute("role", "log");

    var form = document.createElement("form");
    form.className = "botgpt-form";
    var input = document.createElement("input");
    input.type = "text";
    input.className = "botgpt-input";
    input.placeholder = "Type a message...";
    input.autocomplete = "off";
    var sendBtn = document.createElement("button");
    sendBtn.type = "submit";
    sendBtn.className = "botgpt-send";
    sendBtn.setAttribute("aria-label", "Send");
    sendBtn.innerHTML =
      '<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor"><path d="M2.01 21L23 12 2.01 3 2 10l15 2-15 2z"/></svg>';

    form.appendChild(input);
    form.appendChild(sendBtn);
    wrap.appendChild(header);
    wrap.appendChild(messagesDiv);
    wrap.appendChild(form);

    container = wrap;
    panel = wrap;
    messagesEl = messagesDiv;
    inputEl = input;

    applyTheme(header, wrap, form, input, sendBtn, closeBtn);

    closeBtn.addEventListener("click", toggle);
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var q = (input.value || "").trim();
      if (!q) return;
      input.value = "";
      sendMessage(q);
    });

    return wrap;
  }

  function applyTheme(header, wrap, form, input, sendBtn, closeBtn) {
    var c = config.theme_color || "#6366f1";
    header.style.background = c;
    header.style.color = "#fff";
    wrap.style.background = "#fff";
    wrap.style.color = "#1f2937";
    closeBtn.style.color = "#fff";
    sendBtn.style.background = c;
    sendBtn.style.color = "#fff";
    input.style.borderColor = "rgba(0,0,0,.12)";
  }

  function escapeHtml(s) {
    var div = document.createElement("div");
    div.textContent = s;
    return div.innerHTML;
  }

  function appendMessage(role, text, isTyping) {
    if (!messagesEl) return;
    var div = document.createElement("div");
    div.className = "botgpt-msg " + (role === "user" ? "user" : "bot") + (isTyping ? " typing" : "");
    div.setAttribute("role", role === "user" ? "status" : "article");
    div.textContent = text || "";
    messagesEl.appendChild(div);
    messagesEl.scrollTop = messagesEl.scrollHeight;
    return div;
  }

  function removeTypingIndicator() {
    var typing = messagesEl && messagesEl.querySelector(".botgpt-msg.bot.typing");
    if (typing) typing.remove();
  }

  function sendMessage(question) {
    messages.push({ role: "user", content: question });
    appendMessage("user", question, false);
    var typingEl = appendMessage("bot", "Thinking…", true);

    var url = apiBase + "/api/query";
    var body = { question: question };
    if (projectId) body.project_id = projectId;

    fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    })
      .then(function (res) {
        return res.text().then(function (text) {
          var data = null;
          try {
            data = text ? JSON.parse(text) : null;
          } catch (_) {}
          if (!res.ok) {
            var detail = (data && data.detail) ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : res.statusText || "Request failed";
            if (data && data.request_id) detail += " (Ref: " + data.request_id + ")";
            throw new Error(detail);
          }
          return data || {};
        });
      })
      .then(function (data) {
        removeTypingIndicator();
        var answer = (data && data.answer) ? data.answer : "Sorry, I couldn’t get an answer.";
        messages.push({ role: "bot", content: answer });
        appendMessage("bot", answer, false);
      })
      .catch(function (err) {
        removeTypingIndicator();
        var msg = "Something went wrong. Please try again.";
        if (err && err.message) msg = err.message;
        appendMessage("bot", msg, false);
      });
  }

  function renderWelcome() {
    if (config.welcome_message && messagesEl && messagesEl.children.length === 0) {
      appendMessage("bot", config.welcome_message, false);
    }
  }

  function toggle() {
    open = !open;
    if (panel) {
      panel.classList.toggle("hidden", !open);
      if (open) {
        renderWelcome();
        if (inputEl) inputEl.focus();
      }
    }
  }

  function loadConfig(cb) {
    var url = apiBase + "/api/widget/config" + (projectId ? "?project_id=" + encodeURIComponent(projectId) : "");
    fetch(url, { method: "GET", headers: { Accept: "application/json" } })
      .then(function (res) {
        return res.ok ? res.json() : Promise.resolve(null);
      })
      .then(function (data) {
        if (data) {
          config.bot_name = data.bot_name || config.bot_name;
          config.avatar_url = data.avatar_url || "";
          config.theme_color = data.theme_color || config.theme_color;
          config.welcome_message = data.welcome_message || config.welcome_message;
        }
        if (typeof cb === "function") cb();
      })
      .catch(function () {
        if (typeof cb === "function") cb();
      });
  }

  function init() {
    injectStyles();
    var root = document.createElement("div");
    root.id = "botgpt-root";
    document.body.appendChild(root);

    var btn = createButton();
    btn.style.background = config.theme_color;
    btn.style.color = "#fff";
    root.appendChild(btn);

    loadConfig(function () {
      btn.style.background = config.theme_color;
      var p = createPanel();
      root.appendChild(p);
      btn.addEventListener("click", toggle);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
