// The shared graph view beside the chat, shown when there is something to show.
(function (chat) {
  "use strict";
  const {$, state} = chat;
  const graphPanel = () => document.querySelector(".ch-graph");

  function setGraphOpen(on) {
    graphPanel().hidden = !on;
    const b = $("toggle-graph");
    b.textContent = on ? "Hide graph" : "Show graph";
    b.setAttribute("aria-pressed", String(on));
  }

  chat.haveGraph = function (id) {
    if (!state.graphId) state.graphId = id;
    $("toggle-graph").hidden = false;
  };

  chat.showGraph = function (id) {
    chat.haveGraph(id || state.graphId);
    setGraphOpen(true);
    if (!window.GraphView) return;
    if (!state.pane) mountPane(id || state.graphId);
    if (id) Promise.resolve(state.pane.ready).then(() => state.pane && state.pane.focus(id));
  };

  function mountPane(rootId) {
    state.pane = window.GraphView.mount($("pane"), {rootId, depth: 1});
    window.chatPane = state.pane;
  }

  chat.toggleGraph = function () {
    if (!graphPanel().hidden) setGraphOpen(false);
    else chat.showGraph(state.pane ? null : state.graphId);
  };

  chat.resetGraph = function () {
    if (state.pane && state.pane.destroy) state.pane.destroy();
    state.pane = null;
    state.graphId = null;
    $("pane").textContent = "";
    $("toggle-graph").hidden = true;
    setGraphOpen(false);
  };

  chat.syncApp = async function () {
    if (!state.chatId || state.graphId) return;
    try {
      const j = await chat.api.getChat(state.chatId);
      if (j.application_id || j.subject_id) chat.haveGraph(j.application_id || j.subject_id);
    } catch (e) { /* keep going */ }
  };
})(window.ChatPage);
