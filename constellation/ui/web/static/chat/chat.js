// Chat page entry point: chat list, a transcript rebuilt from the chat's event stream (the reply streams in as it is
// written), proposal cards a person accepts, rejects or edits, and the shared graph view when there is something to
// show. Ids are shown to people as names; agents and the API keep the ids.
// Load the other chat_*.js and proposal_*.js files before this one (chat/chat.html).
(function (chat) {
  "use strict";
  const {$} = chat;

  async function openInitialChat() {
    const about = new URLSearchParams(location.search).get("app");  // "Ask about this" on the Apps pages
    if (about && await startChatAbout(about)) return;
    const requested = $("chat").dataset.chat;
    if (requested) chat.openChat(requested); else chat.showFeedState("empty");
  }

  async function startChatAbout(applicationId) {
    try {
      await chat.newChat(applicationId);
      $("msg").value = "Tell me about " + chat.label(applicationId) + "."; chat.growMessageBox();
      return true;
    } catch (e) {
      chat.showSendError(e.message);
      return false;
    }
  }

  chat.bindPageEvents();
  chat.loadList();
  chat.loadStarters();
  openInitialChat();
})(window.ChatPage);
