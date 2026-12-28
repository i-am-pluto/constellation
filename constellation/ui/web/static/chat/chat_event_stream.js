// The open chat's event stream. It always replays from the start: that is how a reload restores the transcript.
(function (chat) {
  "use strict";
  const {$, state} = chat;

  chat.connect = function () {
    chat.disconnect();
    state.replaying = true;
    state.es = new EventSource(chat.api.eventsUrl(state.chatId, state.lastSeq));
    state.es.onopen = () => { $("conn").hidden = true; settleReplay(); };
    chat.eventTypes.forEach((type) => state.es.addEventListener(type, receive));
    state.es.addEventListener("end", chat.disconnect);
    state.es.onerror = reconnect;
  };

  chat.disconnect = function () {
    if (!state.es) return;
    state.es.close();
    state.es = null;
  };

  function settleReplay() {  // the replay is over once events pause
    clearTimeout(state.replayTimer);
    state.replayTimer = setTimeout(() => { state.replaying = false; }, 600);
  }

  function receive(message) {
    let ev;
    try { ev = JSON.parse(message.data); } catch (e) { return; }
    if (ev.seq <= state.lastSeq) return;
    state.lastSeq = ev.seq;
    settleReplay();
    chat.render(ev);
  }

  function reconnect() {
    if (!state.es) return;
    $("conn").hidden = false;
    if (state.es.readyState === EventSource.CLOSED) setTimeout(() => { if (state.chatId) chat.connect(); }, 2000);
  }
})(window.ChatPage);
