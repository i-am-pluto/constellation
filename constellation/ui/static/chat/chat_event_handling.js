// What the chat page does on clicks, keys and navigation.
(function (chat) {
  "use strict";
  const {$} = chat;

  chat.bindPageEvents = function () {
    bindListControls();
    bindComposer();
    $("toggle-graph").onclick = chat.toggleGraph;
    window.addEventListener("popstate", openChatFromUrl);
  };

  function bindListControls() {
    $("open-list").onclick = () => chat.setListOpen(true);
    $("scrim").onclick = () => chat.setListOpen(false);
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") chat.setListOpen(false); });
    $("ls-retry").onclick = chat.loadList;
    $("new-chat").onclick = startNewChat;
  }

  async function startNewChat() {
    try { await chat.newChat(); } catch (e) { chat.showSendError(e.message); }
  }

  function bindComposer() {
    $("composer").addEventListener("submit", (e) => { e.preventDefault(); chat.submit(); });
    $("msg").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); chat.submit(); }
    });
    $("msg").addEventListener("input", chat.growMessageBox);
    $("stop").onclick = chat.stopTurn;
  }

  function openChatFromUrl() {
    const id = new URLSearchParams(location.search).get("chat");
    if (id) chat.openChat(id);
  }
})(window.ChatPage);
