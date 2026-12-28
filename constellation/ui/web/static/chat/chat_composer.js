// The message box: sending, stopping the agent and the starter questions.
(function (chat) {
  "use strict";
  const {$, el, state} = chat;

  chat.growMessageBox = function () {
    const m = $("msg");
    m.style.height = "auto";
    m.style.height = m.scrollHeight + "px";
  };

  chat.submit = async function () {
    const box = $("msg"), text = box.value.trim();
    if (!text || state.turning || state.sending) return;
    chat.showSendError("");
    state.sending = true; chat.syncComposer();
    try {
      await send(text);
      box.value = ""; box.style.height = "auto";
      chat.setTurn(true);  // the turn events confirm it; this closes the gap before they arrive
    } catch (e) {
      chat.showSendError(e.message);
      if (e.code === "turn_in_progress") chat.setTurn(true);
    } finally {
      state.sending = false; chat.syncComposer();
      if (!state.turning) box.focus();
    }
  };

  async function send(text) {
    if (!state.chatId) await chat.newChat();
    await chat.api.sendMessage(state.chatId, text);
  }

  chat.stopTurn = async function () {
    $("stop").disabled = true;
    try { await chat.api.stopTurn(state.chatId); }
    catch (e) { chat.showSendError(e.message); $("stop").disabled = false; }
  };

  // ---- starters: a question ending in "/" still needs a path, the rest are sent as they are
  chat.loadStarters = async function () {
    let items;
    try { items = await chat.api.suggestions(); } catch (e) { return; }
    $("starters").textContent = "";
    items.forEach((s) => $("starters").append(starterChip(s)));
  };

  function starterChip(starter) {
    const b = el("button", "ch-chip", starter.label);
    b.type = "button";
    b.onclick = () => {
      const m = $("msg");
      m.value = starter.text; chat.growMessageBox(); m.focus();
      if (!starter.text.endsWith("/")) chat.submit();
    };
    return b;
  }
})(window.ChatPage);
