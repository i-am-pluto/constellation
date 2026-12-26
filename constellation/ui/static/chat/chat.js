// Chat page: chat list, a transcript rebuilt from the chat's event stream (the reply streams in as it is written),
// proposal cards a person accepts, rejects or edits, and the shared graph view when there is something to show.
// Ids are shown to people as names; agents and the API keep the ids.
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
  let refreshTimer = null, replayTimer = null, replaying = false, sending = false, streaming = null, steps = null;
  let graphId = null;  // the node the graph pane is about, once there is one
  const wide = window.matchMedia("(min-width: 901px)");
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
    if (node !== steps) steps = null;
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
  function label(id) {  // "application:pay" -> "pay"; an edge "logs_in:application:a>connector:b" -> "a → b"
    const s = String(id || "");
    if (s.includes(">")) return s.split(">").map(label).join(" → ");
    return s.slice(s.lastIndexOf(":") + 1) || s;
  }
  const words = (s) => String(s || "").replace(/_/g, " ");
  function ago(iso) {
    const s = (Date.now() - Date.parse(iso)) / 1000;
    if (!(s >= 0)) return "";
    if (s < 3600) return s < 90 ? "just now" : Math.floor(s / 60) + " min ago";
    if (s < 86400) return Math.floor(s / 3600) + " h ago";
    return Math.floor(s / 86400) + " d ago";
  }
  function md(parent, s) {  // an agent reply: markdown (markdown.js), with the same /jobs/<id> links
    return window.renderMarkdown ? window.renderMarkdown(parent, s, text) : text(parent, s);
  }

  // ---- state: status badge, working row, composer
  function setTurn(on) {
    turning = on;
    $("working").hidden = !on;
    $("working-text").textContent = "Thinking";
    $("stop").hidden = !on;
    $("stop").disabled = false;
    $("send").hidden = on;
    syncComposer();
  }
  function syncComposer() {
    const off = turning || sending;
    $("msg").disabled = off;
    $("send").disabled = off;
    $("msg").placeholder = turning ? "The agent is working..." : "Ask anything about your apps";
  }
  function setStatus(s) {
    status = s;
    const b = $("chat-status");
    b.textContent = words(s);
    b.className = "badge low";
    b.hidden = !(s === "failed" || s === "interrupted");
  }
  function banner(msg) { $("banner").hidden = !msg; $("banner").textContent = msg || ""; }

  // ---- what a proposal would do, in a sentence, then the few details that matter
  function details(pairs) {
    const dl = el("dl", "ch-prop");
    pairs.forEach(([k, v]) => {
      if (v === undefined || v === null || v === "") return;
      dl.append(el("dt", "", k), el("dd", "", typeof v === "object" ? JSON.stringify(v) : String(v)));
    });
    return dl;
  }
  function describe(p) {
    const payload = p.payload || {}, spec = payload.spec || payload;
    if (p.kind === "loop") {
      return {title: (spec.delete ? "Delete the loop " : spec.loop_id ? "Change the loop " : "New loop: ") + (spec.name || payload.name || ""),
              rows: [["Does", spec.instruction], ["Apps", (spec.application_ids || []).map(label).join(", ")],
                     ["Runs", payload.when],
                     ["Spend limit", spec.max_budget_usd ? "$" + spec.max_budget_usd + " per app and run" : ""]]};
    }
    if (p.kind === "link") {
      const verb = {http: "calls", library: "uses", table: "writes to", queue: "sends to", topic: "publishes to", event: "sends events to"};
      return {title: label(spec.from_app) + " " + (verb[spec.kind] || "talks to") + " " + label(spec.to_app),
              rows: [["Over", spec.name + " (" + spec.kind + ")"], ["How", spec.how],
                     ["Seen at", [...(spec.evidence_from || []), ...(spec.evidence_to || [])].join(", ")]]};
    }
    if (p.kind === "directory") {
      return {title: (spec.location ? "Add the directory " : "Update the directory ") + spec.name,
              rows: [["From", spec.location], ["For", (spec.app_ids || []).map(label).join(", ") || (spec.location ? "every app" : "")],
                     ["How to read it", spec.guide]]};
    }
    if (p.kind === "vendor") {
      return {title: "Add " + payload.name, rows: [["Gives agents", (payload.categories || []).join(", ")]]};
    }
    if (p.kind === "vendor_write") {
      return {title: "Run " + words(payload.tool) + " on " + payload.vendor_id,
              rows: Object.entries(payload.args || {})};
    }
    if (p.kind === "answer") {
      return {title: words(payload.action) === "reject" ? "Reject the suggested answer" : "Answer an open question",
              rows: [["Value", payload.value]]};
    }
    const rows = Object.entries(spec.props || {}).map(([k, v]) => [words(k), v]);
    if (spec.src && spec.dst) return {title: label(spec.src) + " " + words(spec.type) + " " + label(spec.dst), rows};
    return {title: "Add " + (spec.type || "node") + " " + (spec.name || label(spec.id)), rows};
  }
  const HEADINGS = {vendor_write: "Suggested action", answer: "Suggested answer", loop: "Suggested plan",
                    vendor: "Suggested connection", link: "Suggested link between apps", directory: "Suggested directory", graph_change: "Suggested change"};
  const EDITABLE = {graph_change: "spec", answer: "value", vendor_write: "args", loop: "spec"};  // a connection has nothing to edit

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
                     ];
    if (EDITABLE[p.kind]) buttons.push(btn("Edit details", "btn-sm", () => { edit.hidden = !edit.hidden; }));
    const actions = el("div", "row gap-2"); actions.append(...buttons);
    const what = describe(p);
    card.append(el("div", "ch-kind", HEADINGS[p.kind] || "Suggestion"), el("p", "ch-what", what.title),
                details([...what.rows, ["Why", p.reason]]), actions, edit, result, err);
    const spec = (p.payload || {}).spec || {};
    const target = spec.id || (spec.src && spec.dst ? spec.src : null);
    if (target) {
      const a = el("a", "ch-note", "Show on graph");
      a.href = "#"; a.onclick = (e) => { e.preventDefault(); showGraph(target); };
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
      if (status === "applied" && (p.kind === "vendor" || p.kind === "directory")) {
        const a = el("a", "", outcome && outcome.status === "needs_login" ? "Log in to finish" : "Open");
        a.href = "/vendors/" + encodeURIComponent((outcome || {}).vendor_id || "");
        result.append(document.createTextNode(" · "), a);
      }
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
        if (p.code === "stopped") {
          endStream(p.text === "Stopped." ? "" : p.text);
          add(el("div", "ch-note", "Stopped"));
        } else if (p.code === "harness_not_ready" || (p.text && NO_ACCESS.test(p.text) && !p.focus)) {
          endStream("");
          add(el("div", "ch-callout info", p.text)); banner(p.text);
        } else if (p.text) { endStream(p.text); banner(""); }
        if (p.focus) {
          const n = el("div", "ch-note");
          const a = el("a", "", "See " + label(p.focus) + " in the graph"); a.href = "#";
          a.onclick = (e) => { e.preventDefault(); showGraph(p.focus); };
          n.append(a);
          add(n);
          // open it by itself only where there is room beside the chat; on a phone it would cover the reply
          if (wide.matches && (!pane || !replaying)) showGraph(p.focus); else haveGraph(p.focus);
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
        if (!steps || !steps.isConnected) {
          const d = el("details", "ch-steps"); d.append(el("summary", ""), el("ul"));
          steps = d; add(d);
        }
        const li = el("li", "", words(p.name || "tool") + (p.summary ? " (" + p.summary + ")" : ""));
        steps.lastElementChild.append(li);
        const n = steps.lastElementChild.children.length;
        steps.firstElementChild.textContent = "Looked at " + n + (n === 1 ? " thing" : " things");
        $("working-text").textContent = doing(p.name);
        break;
      }
      case "proposal": if (!cards[p.id]) cards[p.id] = add(proposalCard(p)); break;
      case "proposal_decided": if (cards[p.id]) cards[p.id].decided(p.status, p.outcome); break;
      case "graph_change": {
        const n = el("div", "ch-note");
        n.append(document.createTextNode(words(p.action) + " " + p.target_kind + " "));
        const a = el("a", "", label(p.target_id)); a.href = "#";
        a.onclick = (e) => { e.preventDefault(); showGraph(p.target_id); };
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

  function doing(tool) {  // what the agent is doing now, from the tool it just called
    const name = String(tool || "");
    if (name.includes("/")) return "Reading from " + name.split("/")[0].replace(/^vendor[_-]/, "");
    if (name.startsWith("propose")) return "Writing a suggestion";
    if (/^(load|list)_/.test(name)) return "Checking connections";
    if (name === "start_scan") return "Starting a scan";
    return "Looking in the graph";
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

  const graphOpen = () => !document.querySelector(".ch-graph").hidden;
  function setGraphOpen(on) {
    document.querySelector(".ch-graph").hidden = !on;
    const b = $("toggle-graph");
    b.textContent = on ? "Hide graph" : "Show graph";
    b.setAttribute("aria-pressed", String(on));
  }
  function haveGraph(id) {
    if (!graphId) graphId = id;
    $("toggle-graph").hidden = false;
  }
  function showGraph(id) {
    haveGraph(id || graphId);
    setGraphOpen(true);
    if (!window.GraphView) return;
    if (!pane) { pane = window.GraphView.mount($("pane"), {rootId: id || graphId, depth: 1}); window.chatPane = pane; }
    const target = id;
    if (target) Promise.resolve(pane.ready).then(() => pane && pane.focus(target));
  }
  function resetGraph() {
    if (pane && pane.destroy) pane.destroy();
    pane = null; graphId = null;
    $("pane").textContent = "";
    $("toggle-graph").hidden = true;
    setGraphOpen(false);
  }
  async function syncApp() {
    if (!chatId || graphId) return;
    try {
      const j = await api("GET", "/api/chat/" + encodeURIComponent(chatId));
      if (j.application_id || j.subject_id) haveGraph(j.application_id || j.subject_id);
    } catch (e) { /* keep going */ }
  }
  $("toggle-graph").onclick = () => { if (graphOpen()) setGraphOpen(false); else showGraph(pane ? null : graphId); };
  const setList = (on) => { root.classList.toggle("list-open", on); $("scrim").hidden = !on; };
  $("open-list").onclick = () => setList(true);
  $("scrim").onclick = () => setList(false);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") setList(false); });

  async function open(id) {
    $("head").classList.remove("no-chat");
    chatId = id; lastSeq = 0; status = null; turning = false; sending = false; streaming = null; steps = null;
    setList(false);
    if (es) { es.close(); es = null; }
    clearFeed(); banner(""); setTurn(false);
    markCurrent();
    show("loading");
    let job;
    try { job = await api("GET", "/api/chat/" + encodeURIComponent(id)); }
    catch (e) {
      const box = $("st-error"); box.querySelector("strong").textContent = "Could not open the chat";
      box.querySelector("span").textContent = e.message + " Check the link or start a new chat.";
      show("error"); return;
    }
    show("feed");
    $("chat-title").textContent = job.title || "New chat";
    setStatus(job.status);
    resetGraph();
    const about = job.application_id || job.subject_id;
    if (about) { if (wide.matches) showGraph(about); else haveGraph(about); }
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
      const all = Array.isArray(d) ? d : (d.chats || d.items || []);
      // a chat nobody wrote in is not worth a row
      const items = all.filter((c) => c.id === chatId || c.last_message || c.title !== "New chat");
      listLoaded = true;
      $("ls-loading").hidden = true;
      $("ls-empty").hidden = items.length > 0;
      const current = items.find((c) => c.id === chatId);
      if (current) $("chat-title").textContent = current.title || "New chat";
      [...$("list").querySelectorAll(".ch-item")].forEach((n) => n.remove());
      items.forEach((c) => {
        const b = el("button", "ch-item"); b.type = "button"; b.dataset.id = c.id;
        b.append(el("span", "t", c.title || "New chat"), el("span", "p", ago(c.updated_at)));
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

  async function newChat(applicationId) {
    const c = await api("POST", "/api/chat", applicationId ? {application_id: applicationId} : {});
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
      box.value = ""; box.style.height = "auto";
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
  const grow = () => { const m = $("msg"); m.style.height = "auto"; m.style.height = m.scrollHeight + "px"; };
  $("msg").addEventListener("input", grow);
  $("stop").onclick = async () => {
    $("stop").disabled = true;
    try { await api("POST", "/api/chat/" + encodeURIComponent(chatId) + "/stop", {}); }
    catch (e) { fail(e.message); $("stop").disabled = false; }
  };

  // ---- starters: a question ending in "/" still needs a path, the rest are sent as they are
  async function loadStarters() {
    let items;
    try { items = await api("GET", "/api/chat/suggestions"); } catch (e) { return; }
    $("starters").textContent = "";
    items.forEach((s) => {
      const b = el("button", "ch-chip", s.label); b.type = "button";
      b.onclick = () => {
        const m = $("msg"); m.value = s.text; grow(); m.focus();
        if (!s.text.endsWith("/")) submit();
      };
      $("starters").append(b);
    });
  }

  async function start() {
    const about = new URLSearchParams(location.search).get("app");  // "Ask about this" on the Apps pages
    if (about) {
      try {
        await newChat(about);
        $("msg").value = "Tell me about " + label(about) + "."; grow();
        return;
      } catch (e) { fail(e.message); }
    }
    if (root.dataset.chat) open(root.dataset.chat); else show("empty");
  }

  loadList();
  loadStarters();
  start();
  window.addEventListener("popstate", () => {
    const s = new URLSearchParams(location.search).get("chat");
    if (s) open(s);
  });
})();
