// Chat page: chat list, transcript built from the session event stream, message box, graph pane.
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const root = $("chat");
  const ERRORS = {
    turn_in_progress: "The agent is still working on the last message. Wait for it to finish.",
    empty_message: "Type a message first.",
    chat_not_found: "That chat does not exist.",
    question_closed: "This question was already answered.",
  };
  const PAUSED = "The chat is interrupted. Press Resume to continue, then answer.";
  const EVENTS = ["state", "layer", "message", "tool", "question", "answer", "graph_change", "error", "user_message", "turn"];
  const NO_ACCESS = /model access|no model|credential|api[_ ]key|ANTHROPIC_API_KEY|ANTHROPIC_AUTH_TOKEN|claude auth login/i;
  let es = null, pane = null, chatId = null, appId = null, lastSeq = 0, status = null, turning = false;
  let refreshTimer = null, replayTimer = null, replaying = false, sending = false;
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
    b.textContent = s === "waiting_for_user" ? "waiting for you" : String(s || "idle").replace(/_/g, " ");
    b.className = "badge" + (s === "failed" || s === "interrupted" || s === "waiting_for_user" ? " low" : "");
    $("resume-btn").hidden = s !== "interrupted";
    Object.values(cards).forEach((c) => c.hold(s === "interrupted", PAUSED));
  }
  function banner(msg) { $("banner").hidden = !msg; $("banner").textContent = msg || ""; }

  // ---- proposal summary
  function summary(proposed, reason) {
    const dl = el("dl", "ch-prop");
    const row = (k, v) => { if (v === undefined || v === null || v === "") return; dl.append(el("dt", "", k), el("dd", "", String(v))); };
    const kind = proposed.kind, spec = proposed.spec || proposed.edge || proposed.node || proposed;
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

  // ---- question cards
  function questionCard(p) {
    const card = el("div", "card ch-q");
    const err = el("p", "ch-err"); err.hidden = true;
    const result = el("p", "ch-result"); result.hidden = true;
    const actions = el("div", "row gap-2");
    const inputs = [];
    const send = async (action, value) => {
      card.lock(); err.hidden = true;
      try {
        await api("POST", "/api/sessions/" + encodeURIComponent(chatId) + "/answer",
                  {question_id: p.question_id, action, value: value === undefined ? null : value});
      } catch (e) {
        if (e.code !== "question_closed") card.unlock();
        err.textContent = e.message; err.hidden = false;
      }
    };
    card.append(el("div", "", p.text));
    const proposed = p.proposed && Object.keys(p.proposed).length ? p.proposed : null;
    if (p.kind === "privacy_grant") {
      const src = (proposed && proposed.source) || "a private source";
      card.append(el("div", "muted", "Approving lets the agent read " + src + " for this application only. Denying keeps it closed."));
      inputs.push(btn("Approve", "btn-primary btn-sm", () => send("accept")), btn("Deny", "btn-sm", () => send("reject")));
      actions.append(...inputs);
      card.append(actions);
    } else if (p.kind === "free_text") {
      const box = el("textarea", "field"); box.rows = 2; box.setAttribute("aria-label", "Your answer");
      const go = btn("Send", "btn-primary btn-sm", () => {
        if (!box.value.trim()) { err.textContent = "Type an answer first."; err.hidden = false; return; }
        send("accept", box.value.trim());
      });
      inputs.push(box, go);
      card.append(box); actions.append(go); card.append(actions);
    } else {
      if (proposed) {
        const s = summary(proposed, p.reason);
        card.append(s || el("pre", "mono", JSON.stringify(proposed, null, 2)));
      }
      const edit = el("div", "ch-edit"); edit.hidden = true;
      const area = el("textarea", "field mono"); area.rows = 5; area.value = JSON.stringify(proposed || {}, null, 2);
      area.setAttribute("aria-label", "Edited value (JSON)");
      const save = btn("Save", "btn-primary btn-sm", () => {
        try { send("edit", JSON.parse(area.value)); } catch (e) { err.textContent = "That is not valid JSON."; err.hidden = false; }
      });
      edit.append(area, save);
      const b = [btn("Accept", "btn-primary btn-sm", () => send("accept")), btn("Reject", "btn-sm", () => send("reject")),
                 btn("Edit", "btn-sm", () => { edit.hidden = !edit.hidden; })];
      inputs.push(...b, area, save);
      actions.append(...b);
      card.append(actions, edit);
    }
    if (p.target_id) {
      const a = el("a", "ch-note", "Show on graph");
      a.href = "#"; a.onclick = (e) => { e.preventDefault(); if (pane) pane.focus(p.target_id); };
      card.append(a);
    }
    const hold = el("p", "ch-hold muted"); hold.hidden = true;
    card.append(result, err, hold);
    card.dataset.question = p.question_id;
    card.lock = () => { card.dataset.done = "1"; inputs.forEach((i) => { i.disabled = true; }); };
    card.unlock = () => { delete card.dataset.done; inputs.forEach((i) => { i.disabled = false; }); };
    card.hold = (on, why) => {
      if (card.dataset.answered) return;
      if (on) { card.dataset.hold = "1"; hold.textContent = why; hold.hidden = false; }
      else { delete card.dataset.hold; hold.hidden = true; }
      inputs.forEach((i) => { i.disabled = on; });
    };
    card.answered = (label) => { card.lock(); card.dataset.answered = "1"; hold.hidden = true; result.textContent = label; result.hidden = false; };
    if (status === "interrupted") card.hold(true, PAUSED);
    return card;
  }

  // ---- event rendering
  function render(ev) {
    const p = ev.payload || {};
    switch (ev.type) {
      case "state": setStatus(p.status); if (p.status === "idle") setTurn(false); break;
      case "turn": setTurn(p.state === "start"); if (p.state === "end") { loadList(); syncApp(); } break;
      case "user_message": add(el("div", "ch-msg ch-user", p.text)); break;
      case "message": {
        if (p.text) {
          const none = NO_ACCESS.test(p.text) && !p.focus;
          if (none) { add(el("div", "ch-callout info", p.text)); banner(p.text); }
          else { add(text(el("div", "ch-msg ch-agent"), p.text)); banner(""); }
        }
        if (p.focus) {
          const n = el("div", "ch-note");
          const a = el("a", "mono", p.focus); a.href = "#";
          a.onclick = (e) => { e.preventDefault(); if (pane) pane.focus(p.focus); };
          n.append(document.createTextNode("Showing "), a, document.createTextNode(" in the graph"));
          add(n);
          if (!replaying && pane) Promise.resolve(pane.ready).then(() => pane.focus(p.focus));
        }
        break;
      }
      case "tool": {
        const t = el("div", "ch-tool"); t.append(el("span", "mono", p.name || "tool"), document.createTextNode(" " + (p.summary || "")));
        t.title = (p.name || "tool") + " " + (p.summary || "");
        add(t); break;
      }
      case "question": cards[p.question_id] = add(questionCard(p)); break;
      case "answer": {
        const c = cards[p.question_id];
        if (c) c.answered(p.action === "accept" ? "Accepted" : p.action === "reject" ? "Rejected" : p.action === "edit" ? "Edited and accepted" : String(p.action));
        break;
      }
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
      case "error": add(el("div", "ch-callout" + (/credential|model/i.test((p.code || "") + (p.message || "")) ? " info" : ""), p.message || "Something went wrong.")); break;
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
    if (id && window.GraphPane) { pane = window.GraphPane.mount($("pane"), {appId: id}); pane.highlightLow(0.7); window.chatPane = pane; }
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
    chatId = id; lastSeq = 0; status = null; turning = false; sending = false;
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
  $("resume-btn").onclick = async () => {
    try { await api("POST", "/api/sessions/" + encodeURIComponent(chatId) + "/resume"); setStatus("idle"); connect(); }
    catch (e) { fail(e.message); }
  };

  loadList();
  const initial = root.dataset.chat;
  if (initial) open(initial); else show("empty");
  window.addEventListener("popstate", () => {
    const s = new URLSearchParams(location.search).get("chat");
    if (s) open(s);
  });
})();
