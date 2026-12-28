// How each event of a chat's stream appears on the page.
(function (chat) {
  "use strict";
  const {$, el, state, words, label} = chat;
  const NO_ACCESS = /model access|no model|credential|api[_ ]key|ANTHROPIC_API_KEY|ANTHROPIC_AUTH_TOKEN|claude auth login/i;

  function renderState(p) {
    chat.setStatus(p.status);
    if (p.status === "idle") chat.setTurn(false);
  }

  function renderTurn(p) {
    chat.setTurn(p.state === "start");
    if (p.state === "end") { chat.endStream(); chat.loadList(); chat.syncApp(); }
  }

  function renderMessage(p) {
    renderReply(p);
    if (p.focus) renderFocus(p.focus);
  }

  function renderReply(p) {
    if (p.code === "stopped") {
      chat.endStream(p.text === "Stopped." ? "" : p.text);
      chat.addToFeed(el("div", "ch-note", "Stopped"));
    } else if (p.code === "harness_not_ready" || (p.text && NO_ACCESS.test(p.text) && !p.focus)) {
      chat.endStream("");
      chat.addToFeed(el("div", "ch-callout info", p.text)); chat.banner(p.text);
    } else if (p.text) {
      chat.endStream(p.text); chat.banner("");
    }
  }

  function renderFocus(focus) {
    const note = el("div", "ch-note");
    note.append(chat.link("See " + label(focus) + " in the graph", "#", () => chat.showGraph(focus)));
    chat.addToFeed(note);
    // open it by itself only where there is room beside the chat; on a phone it would cover the reply
    if (chat.wide.matches && (!state.pane || !state.replaying)) chat.showGraph(focus); else chat.haveGraph(focus);
  }

  function renderTool(p) {
    if (!state.steps || !state.steps.isConnected) startSteps();
    const list = state.steps.lastElementChild;
    list.append(el("li", "", words(p.name || "tool") + (p.summary ? " (" + p.summary + ")" : "")));
    const n = list.children.length;
    state.steps.firstElementChild.textContent = "Looked at " + n + (n === 1 ? " thing" : " things");
    chat.showActivity(p.name);
  }

  function startSteps() {
    const d = el("details", "ch-steps");
    d.append(el("summary", ""), el("ul"));
    state.steps = d;
    chat.addToFeed(d);
  }

  function renderProposal(p) {
    if (!state.cards[p.id]) state.cards[p.id] = chat.addToFeed(chat.proposalCard(p));
  }

  function renderProposalDecided(p) {
    if (state.cards[p.id]) state.cards[p.id].decided(p.status, p.outcome);
  }

  function renderGraphChange(p) {
    const note = el("div", "ch-note");
    note.append(document.createTextNode(words(p.action) + " " + p.target_kind + " "),
                chat.link(label(p.target_id), "#", () => chat.showGraph(p.target_id)));
    chat.addToFeed(note);
    if (!state.replaying) scheduleGraphRefresh();
  }

  function scheduleGraphRefresh() {
    clearTimeout(state.refreshTimer);
    state.refreshTimer = setTimeout(() => { if (state.pane) state.pane.refresh(); }, 500);
  }

  function renderError(p) {
    chat.endStream();
    const info = /credential|model/i.test((p.code || "") + (p.message || "")) ? " info" : "";
    chat.addToFeed(el("div", "ch-callout" + info, p.message || "Something went wrong."));
  }

  const RENDERERS = {
    state: renderState,
    turn: renderTurn,
    user_message: (p) => chat.addToFeed(el("div", "ch-msg ch-user", p.text)),
    message: renderMessage,
    message_delta: (p) => chat.appendDelta(p.text),
    tool: renderTool,
    proposal: renderProposal,
    proposal_decided: renderProposalDecided,
    graph_change: renderGraphChange,
    error: renderError,
  };

  chat.eventTypes = Object.keys(RENDERERS);
  chat.render = (ev) => RENDERERS[ev.type]?.(ev.payload || {});
})(window.ChatPage);
