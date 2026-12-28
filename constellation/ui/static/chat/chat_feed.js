// Chat transcript area: its empty/loading/error states, appended items and the reply being written.
(function (chat) {
  "use strict";
  const {$, el, state} = chat;

  chat.showFeedState = function (which) {  // empty | loading | error | feed
    ["empty", "loading", "error"].forEach((n) => { $("st-" + n).hidden = n !== which; });
  };

  chat.addToFeed = function (node) {
    if (node !== state.steps) state.steps = null;
    const feed = $("feed");
    $("st-empty").hidden = true;
    const stick = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 60;
    feed.append(node);
    if (stick) feed.scrollTop = feed.scrollHeight;
    return node;
  };

  chat.clearFeed = function () {
    [...$("feed").children].forEach((c) => { if (!c.id) c.remove(); });
    Object.keys(state.cards).forEach((k) => delete state.cards[k]);
  };

  // ---- the reply being written: deltas append to one bubble; the final `message` replaces its text
  function streamBubble() {
    if (!state.streaming) state.streaming = chat.addToFeed(el("div", "ch-msg ch-agent ch-streaming"));
    return state.streaming;
  }

  chat.appendDelta = function (delta) {
    const bubble = streamBubble();
    bubble.source = (bubble.source || "") + (delta || "");
    bubble.textContent = "";
    chat.markdown(bubble, bubble.source);
    const feed = $("feed");
    feed.scrollTop = feed.scrollHeight;
  };

  chat.endStream = function (finalText) {
    const bubble = state.streaming;
    state.streaming = null;
    if (!bubble) return finalText ? chat.addToFeed(chat.markdown(el("div", "ch-msg ch-agent"), finalText)) : null;
    bubble.classList.remove("ch-streaming");
    bubble.textContent = "";
    chat.markdown(bubble, finalText !== undefined ? finalText : bubble.source || "");
    if (!bubble.textContent) bubble.remove();
    return bubble;
  };
})(window.ChatPage);
