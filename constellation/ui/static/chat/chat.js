// Chat page: chat list, a transcript rebuilt from the chat's event stream (the reply streams in as it is written),
// proposal cards a person accepts, rejects or edits, and the shared graph view on the right.
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const root = $("chat");
  const ERRORS = {
    turn_in_progress: "The agent is still working on the last message. Wait for it to finish.",
    empty_message: "Type a message first.",
    chat_not_found: "That chat does not exist.",
    proposal_closed: "This proposal was already decided.",
  };
  const EVENTS = ["state", "message", "message_delta", "tool", "proposal", "proposal_decided", "graph_change", "error",
                  "user_message", "turn"];
  const DECIDED = {applied: "Applied", rejected: "Rejected", accepted: "Accepted", failed: "Failed"};
  const NO_ACCESS = /model access|no model|credential|api[_ ]key|ANTHROPIC_API_KEY|ANTHROPIC_AUTH_TOKEN|claude auth login/i;
  let es = null, pane = null, chatId = null, appId = null, lastSeq = 0, status = null, turning = false;
  let refreshTimer = null, replayTimer = null, replaying = false, sending = false, streaming = null;
  const cards = {};

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function btn(label, cls, fn) {
    const b = el("button", "btn " + (cls || ""), label);
    b.type = "button";
    b.onclick = fn;
    return b;
  }
  async function api(method, url, body) {
    const r = await fetch(url, {method, headers: body ? {"Content-Type": "application/json"} : {},
                                body: body ? JSON.stringify(body) : undefined});
    let data = null;
    try { data = await r.json(); } catch (e) { /* not json */ }
    if (!r.ok) {
      const d = data && (data.error || data.detail);
      const code = d && typeof d === "object" ? d.code : null;
      const err = new Error((code && ERRORS[code]) || (d && d.message) || (typeof d === "string" ? d : "Request failed (" + r.status + ")."));
      err.code = code;
      throw err;
    }
    return data;
  }
  function show(which) {  // empty | loading | error | feed
    ["empty", "loading", "error"].forEach((n) => { $("st-" + n).hidden = n !== which; });
  }
  function add(node) {
    const feed = $("feed");
    $("st-empty").hidden = true;
    const stick = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 60;
    feed.append(node);
    if (stick) feed.scrollTop = feed.scrollHeight;
    return node;
  }
  function clearFeed() {
    [...$("feed").children].forEach((c) => { if (!c.id) c.remove(); });
    Object.keys(cards).forEach((k) => delete cards[k]);
  }
  function text(parent, s) {  // plain text, with /jobs/<id> turned into a link
    String(s || "").split(/(\/jobs\/[\w-]+)/).forEach((part, i) => {
      if (i % 2) { const a = el("a", "", part); a.href = part; parent.append(a); }
      else if (part) parent.append(document.createTextNode(part));
    });
    return parent;
  }
  function md(parent, s) {  // an agent reply: markdown (markdown.js), with the same /jobs/<id> links
    return window.renderMarkdown ? window.renderMarkdown(parent, s, text) : text(parent, s);
  }

  // ---- state: status badge, working row, composer
  function setTurn(on) {
    turning = on;
    $("working").hidden = !on;
    syncComposer();
  }
  function syncComposer() {
    const off = turning || sending;
    $("msg").disabled = off;
    $("send").disabled = off;
    $("msg").placeholder = turning ? "The agent is working..." : "Message the agent. Enter sends, Shift+Enter adds a line.";
  }
  function setStatus(s) {
    status = s;
    const b = $("chat-status");
    b.textContent = String(s || "idle").replace(/_/g, " ");
    b.className = "badge" + (s === "failed" || s === "interrupted" ? " low" : "");
  }
  function banner(msg) { $("banner").hidden = !msg; $("banner").textContent = msg || ""; }

  // ---- proposal summary
  function summary(proposed, reason) {
    const dl = el("dl", "ch-prop");
    const row = (k, v) => { if (v === undefined || v === null || v === "") return; dl.append(el("dt", "", k), el("dd", "", String(v))); };
    const kind = proposed.kind, spec = proposed.spec || proposed;
    const isEdge = proposed.edge || kind === "edge" || (spec.src && spec.dst);
    if (isEdge) {
      row("Change", "Add a relationship" + (spec.type ? ": " + spec.type : ""));
      row("From", spec.src); row("To", spec.dst);
    } else {
      row("Change", "Add " + (spec.type || "a") + " node");
      row("Name", spec.name); row("Id", spec.id);
    }
    if (typeof spec.confidence === "number") row("Confidence", spec.confidence.toFixed(2));
    const props = spec.props && typeof spec.props === "object" ? Object.entries(spec.props) : [];
    props.forEach(([k, v]) => row(k, typeof v === "object" ? JSON.stringify(v) : v));
    row("Why", reason || proposed.reason || spec.reason);
    return dl.children.length ? dl : null;
  }

  // ---- proposal cards: the agent never changes the graph or a vendor itself; a person decides here
  function proposalBody(p) {
    const payload = p.payload || {};
    if (p.kind === "graph_change") return summary(payload, p.reason) || el("pre", "mono", JSON.stringify(payload, null, 2));
    const dl = el("dl", "ch-prop");
    const row = (k, v) => { if (v !== undefined && v !== null && v !== "") dl.append(el("dt", "", k), el("dd", "", String(v))); };
    if (p.kind === "loop") {
      const s = payload.spec || {};
      row("Change", s.delete ? "Delete a loop" : s.loop_id ? "Change a loop" : "New loop");
      row("Name", s.name || payload.name); row("Does", s.instruction);
      row("Applications", (s.application_ids || []).join(", "));
      row("Runs", payload.when);
      if (s.max_budget_usd) row("Spend limit", "$" + s.max_budget_usd + " per application and run");
    } else if (p.kind === "vendor_write") {
      row("Change", "Run " + payload.tool + " on " + payload.vendor_id + (payload.server ? " (" + payload.server + ")" : ""));
      row("Arguments", JSON.stringify(payload.args || {}));
    } else {
      row("Question", payload.question_id); row("Answer", payload.action);
      if (payload.value !== undefined && payload.value !== null) row("Value", typeof payload.value === "object" ? JSON.stringify(payload.value) : payload.value);
    }
    row("Why", p.reason);
    return dl;
  }
  const EDITABLE = {graph_change: "spec", answer: "value", vendor_write: "args", loop: "spec"};

  function proposalCard(p) {
    const card = el("div", "card ch-proposal");
    const err = el("p", "ch-err"); err.hidden = true;
    const result = el("p", "ch-result"); result.hidden = true;
    const area = el("textarea", "field mono"); area.rows = 6;
    area.value = JSON.stringify((p.payload || {})[EDITABLE[p.kind]] || {}, null, 2);
    area.setAttribute("aria-label", "Edited value (JSON)");
    const edit = el("div", "ch-edit"); edit.hidden = true;
    const decide = async (action, value) => {
      card.lock(); err.hidden = true;
      try {
        const done = await api("POST", "/api/chat/" + encodeURIComponent(chatId) + "/proposals/" + encodeURIComponent(p.id),
                               value === undefined ? {action} : {action, value});
        card.decided(done.status, done.outcome);
      } catch (e) {
        if (e.code !== "proposal_closed") card.unlock();
        err.textContent = e.message; err.hidden = false;
      }
    };
    const save = btn("Save and accept", "btn-primary btn-sm", () => {
      try { decide("edit", JSON.parse(area.value)); } catch (e) { err.textContent = "That is not valid JSON."; err.hidden = false; }
    });
    edit.append(area, save);
    const buttons = [btn("Accept", "btn-primary btn-sm", () => decide("accept")), btn("Reject", "btn-sm", () => decide("reject")),
                     btn("Edit", "btn-sm", () => { edit.hidden = !edit.hidden; })];
    const actions = el("div", "row gap-2"); actions.append(...buttons);
    card.append(el("div", "ch-kind muted", p.kind === "vendor_write" ? "Proposed action" : p.kind === "answer" ? "Proposed answer" : p.kind === "loop" ? "Proposed plan" : "Proposed change"),
                proposalBody(p), actions, edit, result, err);
    const spec = (p.payload || {}).spec || {};
    const target = spec.id || (spec.src && spec.dst ? spec.src : null);
    if (target) {
      const a = el("a", "ch-note", "Show on graph");
      a.href = "#"; a.onclick = (e) => { e.preventDefault(); if (pane) pane.focus(target); };
      card.append(a);
    }
    const inputs = [...buttons, area, save];
    card.lock = () => { inputs.forEach((i) => { i.disabled = true; }); };
    card.unlock = () => { if (!card.dataset.status) inputs.forEach((i) => { i.disabled = false; }); };
    card.decided = (status, outcome) => {
      card.dataset.status = status; card.lock(); edit.hidden = true;
      const why = outcome && outcome.error ? ": " + outcome.error : "";
      result.textContent = (DECIDED[status] || status) + why; result.hidden = false;
      result.className = "ch-result" + (status === "failed" ? " ch-err" : "");
      if (status === "applied" && pane && !replaying) pane.refresh();
    };
    card.dataset.proposal = p.id;
    return card;
  }

  // ---- the reply being written: deltas append to one bubble; the final `message` replaces its text
  function streamBubble() {
    if (!streaming) streaming = add(el("div", "ch-msg ch-agent ch-streaming"));
    return streaming;
  }
  function endStream(finalText) {
    const bubble = streaming;
    streaming = null;
    if (!bubble) return finalText ? add(md(el("div", "ch-msg ch-agent"), finalText)) : null;
    bubble.classList.remove("ch-streaming");
    bubble.textContent = "";
    md(bubble, finalText !== undefined ? finalText : bubble.source || "");
    if (!bubble.textContent) bubble.remove();
    return bubble;
  }

  // ---- event rendering
  function render(ev) {
    const p = ev.payload || {};
    switch (ev.type) {
      case "state": setStatus(p.status); if (p.status === "idle") setTurn(false); break;
      case "turn": setTurn(p.state === "start"); if (p.state === "end") { endStream(); loadList(); syncApp(); } break;
      case "user_message": add(el("div", "ch-msg ch-user", p.text)); break;
      case "message": {
        if (p.code === "harness_not_ready" || (p.text && NO_ACCESS.test(p.text) && !p.focus)) {
          endStream("");
          add(el("div", "ch-callout info", p.text)); banner(p.text);
        } else if (p.text) { endStream(p.text); banner(""); }
        if (p.focus) {
          const n = el("div", "ch-note");
          const a = el("a", "mono", p.focus); a.href = "#";
          a.onclick = (e) => { e.preventDefault(); if (pane) pane.focus(p.focus); };
          n.append(document.createTextNode("Showing "), a, document.createTextNode(" in the graph"));
          add(n);
          const fresh = !pane;  // a chat with no application yet has no graph: open it on what the agent shows
          if (fresh) mountPane(p.focus);
          if (pane && (fresh || !replaying)) Promise.resolve(pane.ready).then(() => pane.focus(p.focus));
        }
        break;
      }
      case "message_delta": {
        const bubble = streamBubble();
        bubble.source = (bubble.source || "") + (p.text || "");
        bubble.textContent = "";
        md(bubble, bubble.source);
        const feed = $("feed"); feed.scrollTop = feed.scrollHeight;
        break;
      }
      case "tool": {
        const t = el("div", "ch-tool"); t.append(el("span", "mono", p.name || "tool"), document.createTextNode(" " + (p.summary || "")));
        t.title = (p.name || "tool") + " " + (p.summary || "");
        add(t); break;
      }
      case "proposal": if (!cards[p.id]) cards[p.id] = add(proposalCard(p)); break;
      case "proposal_decided": if (cards[p.id]) cards[p.id].decided(p.status, p.outcome); break;
      case "graph_change": {
        const n = el("div", "ch-note");
        n.append(document.createTextNode(p.action + " " + p.target_kind + " "));
        const a = el("a", "mono", p.target_id); a.href = "#";
        a.onclick = (e) => { e.preventDefault(); if (pane) pane.focus(p.target_id); };
        n.append(a);
        add(n);
        if (!replaying) {
          clearTimeout(refreshTimer);
          refreshTimer = setTimeout(() => { if (pane) pane.refresh(); }, 500);
        }
        break;
      }
      case "error": endStream(); add(el("div", "ch-callout" + (/credential|model/i.test((p.code || "") + (p.message || "")) ? " info" : ""), p.message || "Something went wrong.")); break;
    }
  }

  // ---- stream (always replays from the start: that is how a reload restores the transcript)
  function connect() {
    if (es) es.close();
    replaying = true;
    es = new EventSource("/api/sessions/" + encodeURIComponent(chatId) + "/events" + (lastSeq ? "?after=" + lastSeq : ""));
    const settle = () => { clearTimeout(replayTimer); replayTimer = setTimeout(() => { replaying = false; }, 600); };
    es.onopen = () => { $("conn").hidden = true; settle(); };
    EVENTS.forEach((t) => es.addEventListener(t, (m) => {
      let ev; try { ev = JSON.parse(m.data); } catch (e) { return; }
      if (ev.seq <= lastSeq) return;
      lastSeq = ev.seq;
      settle();
      render(ev);
    }));
    es.addEventListener("end", () => { es.close(); es = null; });
    es.onerror = () => {
      if (!es) return;
      $("conn").hidden = false;
      if (es.readyState === EventSource.CLOSED) setTimeout(() => { if (chatId) connect(); }, 2000);
    };
  }

  function mountPane(id) {
    if (pane && pane.destroy) pane.destroy();
    pane = null; appId = id || null;
    $("pane").textContent = "";
    if (id && window.GraphView) { pane = window.GraphView.mount($("pane"), {rootId: id, depth: 1}); window.chatPane = pane; }
    else {
      const st = el("div", "state state-empty"); st.append(el("strong", "", "The graph appears here"), el("span", "", "Ask about an application, or scan one, to see its graph."));
      $("pane").append(st);
    }
  }
  async function syncApp() {
    if (!chatId || appId) return;
    try { const j = await api("GET", "/api/chat/" + encodeURIComponent(chatId)); if (j.application_id || j.subject_id) mountPane(j.application_id || j.subject_id); } catch (e) { /* keep going */ }
  }

  async function open(id) {
    chatId = id; lastSeq = 0; status = null; turning = false; sending = false; streaming = null;
    if (es) { es.close(); es = null; }
    clearFeed(); banner(""); setTurn(false);
    markCurrent();
    show("loading");
    let job;
    try { job = await api("GET", "/api/chat/" + encodeURIComponent(id)); }
    catch (e) {
      $("head").hidden = true;
      const box = $("st-error"); box.querySelector("strong").textContent = "Could not open the chat";
      box.querySelector("span").textContent = e.message + " Check the link or start a new chat.";
      show("error"); return;
    }
    show("feed");
    $("head").hidden = false;
    $("chat-title").textContent = job.title || "New chat";
    setStatus(job.status);
    mountPane(job.application_id || job.subject_id);
    connect();
    // a chat with nothing in it yet keeps the hint visible until the first event arrives
    setTimeout(() => { if (chatId === id && !$("feed").querySelector(":scope > :not([id])")) show("empty"); }, 700);
    $("msg").focus();
  }

  // ---- chat list
  let listLoaded = false;
  function markCurrent() {
    document.querySelectorAll("#list .ch-item").forEach((b) => { b.setAttribute("aria-current", b.dataset.id === chatId ? "true" : "false"); });
  }
  async function loadList() {
    if (!listLoaded) { $("ls-loading").hidden = false; }
    $("ls-error").hidden = true;
    try {
      const d = await api("GET", "/api/chat");
      const items = Array.isArray(d) ? d : (d.chats || d.items || []);
      listLoaded = true;
      $("ls-loading").hidden = true;
      $("ls-empty").hidden = items.length > 0;
      [...$("list").querySelectorAll(".ch-item")].forEach((n) => n.remove());
      items.forEach((c) => {
        const b = el("button", "ch-item"); b.type = "button"; b.dataset.id = c.id;
        b.append(el("span", "t", c.title || "New chat"), el("span", "p", c.last_message || (c.status || "").replace(/_/g, " ")));
        b.onclick = () => { history.pushState({}, "", "/chat?chat=" + encodeURIComponent(c.id)); open(c.id); };
        $("list").append(b);
      });
      markCurrent();
    } catch (e) {
      $("ls-loading").hidden = true;
      if (!listLoaded) { $("ls-empty").hidden = true; $("ls-error").hidden = false; }
    }
  }
  $("ls-retry").onclick = loadList;

  async function newChat() {
    const c = await api("POST", "/api/chat", {});
    history.pushState({}, "", "/chat?chat=" + encodeURIComponent(c.id));
    await open(c.id);
    loadList();
    return c.id;
  }
  $("new-chat").onclick = async () => {
    try { await newChat(); } catch (e) { fail(e.message); }
  };

  // ---- composer
  function fail(m) { const e = $("send-error"); e.textContent = m; e.hidden = !m; }
  async function submit() {
    const box = $("msg"), t = box.value.trim();
    if (!t || turning || sending) return;
    fail("");
    sending = true; syncComposer();
    try {
      if (!chatId) await newChat();
      await api("POST", "/api/chat/" + encodeURIComponent(chatId) + "/messages", {text: t});
      box.value = "";
      setTurn(true);  // the turn events confirm it; this closes the gap before they arrive
    } catch (e) {
      fail(e.message);
      if (e.code === "turn_in_progress") setTurn(true);
    } finally { sending = false; syncComposer(); if (!turning) box.focus(); }
  }
  $("composer").addEventListener("submit", (e) => { e.preventDefault(); submit(); });
  $("msg").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); }
  });
  document.querySelectorAll("#chips [data-fill]").forEach((c) => {
    c.onclick = () => { const m = $("msg"); m.value = c.dataset.fill; m.focus(); m.setSelectionRange(m.value.length, m.value.length); };
  });

  loadList();
  const initial = root.dataset.chat;
  if (initial) open(initial); else show("empty");
  window.addEventListener("popstate", () => {
    const s = new URLSearchParams(location.search).get("chat");
    if (s) open(s);
  });
})();
