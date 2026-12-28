// Chat turn state on screen: status badge, working row, banner, send error and the composer's enabled state.
(function (chat) {
  "use strict";
  const {$, state} = chat;

  chat.setTurn = function (on) {
    state.turning = on;
    $("working").hidden = !on;
    $("working-text").textContent = "Thinking";
    $("stop").hidden = !on;
    $("stop").disabled = false;
    $("send").hidden = on;
    chat.syncComposer();
  };

  chat.syncComposer = function () {
    const off = state.turning || state.sending;
    $("msg").disabled = off;
    $("send").disabled = off;
    $("msg").placeholder = state.turning ? "The agent is working..." : "Ask anything about your apps";
  };

  chat.setStatus = function (s) {
    state.status = s;
    const b = $("chat-status");
    b.textContent = chat.words(s);
    b.className = "badge low";
    b.hidden = !(s === "failed" || s === "interrupted");
  };

  chat.banner = function (message) {
    $("banner").hidden = !message;
    $("banner").textContent = message || "";
  };

  chat.showSendError = function (message) {
    const e = $("send-error");
    e.textContent = message;
    e.hidden = !message;
  };

  chat.showActivity = (tool) => { $("working-text").textContent = activity(tool); };

  function activity(tool) {  // what the agent is doing now, from the tool it just called
    const name = String(tool || "");
    if (name.includes("/")) return "Reading from " + name.split("/")[0].replace(/^vendor[_-]/, "");
    if (name.startsWith("propose")) return "Writing a suggestion";
    if (/^(load|list)_/.test(name)) return "Checking connections";
    if (name === "start_scan") return "Starting a scan";
    return "Looking in the graph";
  }
})(window.ChatPage);
