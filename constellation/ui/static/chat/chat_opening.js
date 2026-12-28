// Opening an existing chat and starting a new one.
(function (chat) {
  "use strict";
  const {$, state} = chat;

  chat.pushChatUrl = (id) => history.pushState({}, "", "/chat?chat=" + encodeURIComponent(id));

  chat.openChat = async function (id) {
    switchTo(id);
    let job;
    try { job = await chat.api.getChat(id); }
    catch (e) { showOpenError(e); return; }
    showChat(job);
    chat.connect();
    // a chat with nothing in it yet keeps the hint visible until the first event arrives
    setTimeout(() => showHintIfEmpty(id), 700);
    $("msg").focus();
  };

  function switchTo(id) {
    $("head").classList.remove("no-chat");
    Object.assign(state, {chatId: id, lastSeq: 0, status: null, turning: false, sending: false, streaming: null,
                          steps: null});
    chat.setListOpen(false);
    chat.disconnect();
    chat.clearFeed(); chat.banner(""); chat.setTurn(false);
    chat.markCurrentChat();
    chat.showFeedState("loading");
  }

  function showOpenError(error) {
    const box = $("st-error");
    box.querySelector("strong").textContent = "Could not open the chat";
    box.querySelector("span").textContent = error.message + " Check the link or start a new chat.";
    chat.showFeedState("error");
  }

  function showChat(job) {
    chat.showFeedState("feed");
    $("chat-title").textContent = job.title || "New chat";
    chat.setStatus(job.status);
    chat.resetGraph();
    const about = job.application_id || job.subject_id;
    if (about) { if (chat.wide.matches) chat.showGraph(about); else chat.haveGraph(about); }
  }

  function showHintIfEmpty(id) {
    if (state.chatId === id && !$("feed").querySelector(":scope > :not([id])")) chat.showFeedState("empty");
  }

  chat.newChat = async function (applicationId) {
    const c = await chat.api.createChat(applicationId);
    chat.pushChatUrl(c.id);
    await chat.openChat(c.id);
    chat.loadList();
    return c.id;
  };
})(window.ChatPage);
