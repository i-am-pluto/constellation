// The chat list beside the transcript.
(function (chat) {
  "use strict";
  const {$, el, state} = chat;

  chat.setListOpen = function (on) {
    $("chat").classList.toggle("list-open", on);
    $("scrim").hidden = !on;
  };

  chat.markCurrentChat = function () {
    document.querySelectorAll("#list .ch-item").forEach((b) => {
      b.setAttribute("aria-current", b.dataset.id === state.chatId ? "true" : "false");
    });
  };

  chat.loadList = async function () {
    if (!state.listLoaded) $("ls-loading").hidden = false;
    $("ls-error").hidden = true;
    try {
      showChats(await chat.api.listChats());
    } catch (e) {
      $("ls-loading").hidden = true;
      if (!state.listLoaded) { $("ls-empty").hidden = true; $("ls-error").hidden = false; }
    }
  };

  function showChats(response) {
    const all = Array.isArray(response) ? response : (response.chats || response.items || []);
    // a chat nobody wrote in is not worth a row
    const items = all.filter((c) => c.id === state.chatId || c.last_message || c.title !== "New chat");
    state.listLoaded = true;
    $("ls-loading").hidden = true;
    $("ls-empty").hidden = items.length > 0;
    const current = items.find((c) => c.id === state.chatId);
    if (current) $("chat-title").textContent = current.title || "New chat";
    [...$("list").querySelectorAll(".ch-item")].forEach((n) => n.remove());
    items.forEach((c) => $("list").append(chatRow(c)));
    chat.markCurrentChat();
  }

  function chatRow(c) {
    const b = el("button", "ch-item");
    b.type = "button";
    b.dataset.id = c.id;
    b.append(el("span", "t", c.title || "New chat"), el("span", "p", chat.ago(c.updated_at)));
    b.onclick = () => { chat.pushChatUrl(c.id); chat.openChat(c.id); };
    return b;
  }
})(window.ChatPage);
