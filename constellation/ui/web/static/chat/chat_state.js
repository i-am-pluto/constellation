// Chat page state: what the open chat is doing, shared by the chat page's files.
(function (chat) {
  "use strict";
  chat.state = {
    chatId: null,
    es: null,           // the open chat's event stream
    lastSeq: 0,
    status: null,
    turning: false,     // the agent is working on a reply
    sending: false,
    replaying: false,   // the stream is still replaying the transcript
    replayTimer: null,
    refreshTimer: null,
    streaming: null,    // the bubble the reply is being written into
    steps: null,        // the "Looked at N things" block tool events append to
    pane: null,         // the shared graph view, once mounted
    graphId: null,      // the node the graph pane is about, once there is one
    listLoaded: false,
    cards: {},          // proposal id -> card
  };
  chat.wide = window.matchMedia("(min-width: 901px)");
})(window.ChatPage);
