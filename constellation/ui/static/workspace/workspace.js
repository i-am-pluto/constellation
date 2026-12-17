// Onboarding workspace: start form, conversation built from the session event stream, graph pane on the right.
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const root = $("ws");
  const TERMINAL = ["completed", "partial", "failed"];
  const ERRORS = {
    path_outside_repos: "That folder is not under the repos folder.",
    path_not_directory: "That path is not a folder.",
    session_not_found: "That session does not exist.",
    question_closed: "This question was already answered.",
  };
  const ENDED = "This session ended before the question was answered.";
  const PAUSED = "The session is interrupted. Press Resume to continue, then answer.";
  const EVENTS = ["state", "layer", "message", "tool", "question", "answer", "graph_change", "error"];
  let es = null, pane = null, jobId = null, lastSeq = 0, status = null, refreshTimer = null, reposRoot = "";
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
      const d = data && data.detail;
      const code = d && typeof d === "object" ? d.code : null;
      const msg = (code && ERRORS[code]) || (d && d.message) || (typeof d === "string" ? d : "Request failed (" + r.status + ").");
      const err = new Error(msg);
      err.code = code;
      throw err;
    }
    return data;
  }
  function show(which) {  // empty | loading | error | feed
    ["empty", "loading", "error"].forEach((n) => { $("st-" + n).hidden = n !== which; });
  }
  function add(node) {
    const feed = $("conv");
    const stick = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 40;
    feed.append(node);
    if (stick) feed.scrollTop = feed.scrollHeight;
    return node;
  }
  function clearFeed() {
    [...$("conv").children].forEach((c) => { if (!c.id) c.remove(); });
    Object.keys(cards).forEach((k) => delete cards[k]);
  }

  // ---- status bar
  function setStatus(s) {
    status = s;
    const chip = $("job-chip");
    chip.textContent = s === "waiting_for_user" ? "waiting for you" : String(s).replace(/_/g, " ");
    chip.className = "badge" + (s === "failed" || s === "interrupted" || s === "waiting_for_user" ? " low" : "");
    $("status-text").textContent = s === "waiting_for_user" ? "Waiting for your answer"
      : s === "interrupted" ? "Interrupted, can resume"
      : s === "running" ? "Working" : "";
    $("resume-btn").hidden = s !== "interrupted";
    // An interrupted session cannot take answers until it is resumed; a finished one never can.
    Object.values(cards).forEach((c) => {
      c.hold(TERMINAL.includes(s) || s === "interrupted", TERMINAL.includes(s) ? ENDED : PAUSED);
    });
  }
  function setLayer(name, state) {
    const d = document.querySelector('#layer-dots [data-layer="' + name + '"]');
    if (d) d.dataset.state = state;
  }

  // ---- question cards
  function questionCard(p) {
    const card = el("div", "card ws-q");
    card.dataset.question = p.question_id;
    const err = el("p", "ws-err"); err.hidden = true;
    const actions = el("div", "row gap-2");
    const inputs = [];
    const send = async (action, value) => {
      card.lock();
      err.hidden = true;
      try {
        await api("POST", "/api/sessions/" + encodeURIComponent(jobId) + "/answer",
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
    } else if (p.kind === "free_text") {
      const box = el("textarea", "field"); box.rows = 2; box.setAttribute("aria-label", "Your answer");
      card.append(box);
      inputs.push(box, btn("Send", "btn-primary btn-sm", () => {
        if (!box.value.trim()) { err.textContent = "Type an answer first."; err.hidden = false; return; }
        send("accept", box.value.trim());
      }));
    } else {
      if (proposed) card.append(el("pre", "mono", JSON.stringify(proposed, null, 2)));
      const edit = el("div", "ws-edit"); edit.hidden = true;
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
    if (p.kind !== "confirm_fact") actions.append(...inputs.filter((i) => i.tagName === "BUTTON"));
    if (p.kind !== "confirm_fact") card.append(actions);
    if (p.target_id) {
      const a = el("a", "ws-note", "Show on graph");
      a.href = "#"; a.onclick = (e) => { e.preventDefault(); if (pane) pane.focus(p.target_id); };
      card.append(a);
    }
    card.append(err);
    const hold = el("p", "ws-hold"); hold.hidden = true;
    card.append(hold);
    card.lock = () => { card.dataset.done = "1"; inputs.forEach((i) => { i.disabled = true; }); };
    card.unlock = () => { delete card.dataset.done; inputs.forEach((i) => { i.disabled = false; }); };
    // hold: disable the controls with an explanation, without marking the question answered
    card.hold = (on, why) => {  // disable the controls with an explanation, without marking it answered
      if (card.dataset.answered) return;
      if (on) { card.dataset.hold = "1"; hold.textContent = why; hold.hidden = false; }
      else { delete card.dataset.hold; hold.hidden = true; }
      inputs.forEach((i) => { i.disabled = on; });
    };
    if (TERMINAL.includes(status)) card.hold(true, ENDED);
    else if (status === "interrupted") card.hold(true, PAUSED);
    return card;
  }

  // ---- event rendering
  function render(ev) {
    const p = ev.payload || {};
    switch (ev.type) {
      case "state": setStatus(p.status); add(el("div", "ws-div", "Session " + p.status.replace(/_/g, " "))); break;
      case "layer": setLayer(p.name, p.status);
        add(el("div", "ws-div", p.name + ": " + p.status)); break;
      case "message": {
        const noCreds = /ANTHROPIC_API_KEY|ANTHROPIC_AUTH_TOKEN|claude auth login|credential/i.test(p.text || "") && status !== "failed";
        add(el("div", noCreds ? "ws-callout info" : "ws-msg ws-agent", p.text));
        break;
      }
      case "tool": {
        const t = el("div", "ws-tool"); t.append(el("span", "mono", p.name), document.createTextNode(" " + (p.summary || "")));
        add(t); break;
      }
      case "question": cards[p.question_id] = add(questionCard(p)); break;
      case "answer": {
        if (cards[p.question_id]) { cards[p.question_id].lock(); cards[p.question_id].dataset.answered = "1"; }
        const v = p.value === null || p.value === undefined ? "" : ": " + (typeof p.value === "string" ? p.value : "edited");
        add(el("div", "ws-msg ws-user", p.action + v));
        break;
      }
      case "graph_change": {
        const n = el("div", "ws-note");
        n.append(document.createTextNode(p.action + " " + p.target_kind + " "));
        const a = el("a", "mono", p.target_id); a.href = "#";
        a.onclick = (e) => { e.preventDefault(); if (pane) pane.focus(p.target_id); };
        n.append(a);
        add(n);
        clearTimeout(refreshTimer);
        refreshTimer = setTimeout(() => { if (pane) pane.refresh(); }, 500);
        break;
      }
      case "error": {
        const info = p.code === "no_model_credentials";
        add(el("div", "ws-callout" + (info ? " info" : ""), p.message));
        break;
      }
    }
  }

  // ---- stream
  function connect() {
    if (es) es.close();
    es = new EventSource("/api/sessions/" + encodeURIComponent(jobId) + "/events" + (lastSeq ? "?after=" + lastSeq : ""));
    es.onopen = () => { $("conn").hidden = true; };
    EVENTS.forEach((t) => es.addEventListener(t, (m) => {
      let ev; try { ev = JSON.parse(m.data); } catch (e) { return; }
      if (ev.seq <= lastSeq) return;
      lastSeq = ev.seq;
      render(ev);
    }));
    es.addEventListener("end", () => { es.close(); es = null; $("conn").hidden = true; });
    es.onerror = () => {
      if (!es) return;
      $("conn").hidden = false;  // EventSource retries by itself with Last-Event-ID; only a closed one needs help
      if (es.readyState === EventSource.CLOSED) setTimeout(() => { if (jobId) connect(); }, 2000);
    };
  }

  async function open(id) {
    jobId = id; lastSeq = 0; status = null;
    if (es) { es.close(); es = null; }
    clearFeed();
    show("loading");
    $("status-bar").hidden = false;
    $("job-link").href = "/jobs/" + encodeURIComponent(id);
    document.querySelectorAll("#layer-dots [data-layer]").forEach((d) => delete d.dataset.state);
    let job;
    try { job = await api("GET", "/api/sessions/" + encodeURIComponent(id)); }
    catch (e) {
      $("status-bar").hidden = true;
      const box = $("st-error"); box.querySelector("strong").textContent = "Could not open the session";
      box.querySelector("span").textContent = e.message + " Check the link or start a new session.";
      show("error"); return;
    }
    show("feed");
    setStatus(job.status);
    if (job.subject_id && window.GraphPane) {
      if (pane && pane.destroy) pane.destroy();
      pane = window.GraphPane.mount($("pane"), {appId: job.subject_id});
      pane.highlightLow(0.7);
      window.workspacePane = pane;  // handle for tests and the console
    }
    connect();
  }

  // ---- start form
  async function loadRepos() {
    const note = $("repo-status");
    note.className = "ws-repo-status muted";
    note.textContent = "Loading the folder list...";
    try {
      const d = await api("GET", "/api/repos");
      reposRoot = d.root;
      const dl = $("repo-list");
      dl.replaceChildren();
      d.repos.forEach((n) => { const o = el("option"); o.value = n; dl.append(o); });
      note.textContent = d.repos.length ? "" : "No folders found under " + d.root + ". Type a path to a folder that exists.";
    } catch (e) {
      note.className = "ws-repo-status err";
      note.textContent = "Could not load the folder list (" + e.message.replace(/\.$/, "") + "). You can still type a folder name. ";
      const retry = el("a", "", "Retry"); retry.href = "#";
      retry.onclick = (ev) => { ev.preventDefault(); loadRepos(); };
      note.append(retry);
    }
  }
  $("start-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target, err = $("start-error");
    err.hidden = true;
    let path = f.path.value.trim();
    if (path && !path.startsWith("/") && reposRoot) path = reposRoot.replace(/\/$/, "") + "/" + path;
    const body = {name: f.name.value.trim(), path, private_sources: [...f.querySelectorAll("[name=private_sources]:checked")].map((c) => c.value)};
    $("start-btn").disabled = true;
    try {
      const r = await api("POST", "/api/sessions", body);
      history.pushState({}, "", "/onboard?session=" + encodeURIComponent(r.job_id));
      await open(r.job_id);
    } catch (ex) {
      err.textContent = ex.message; err.hidden = false;
    } finally { $("start-btn").disabled = false; }
  });
  $("resume-btn").onclick = async () => {
    try {
      await api("POST", "/api/sessions/" + encodeURIComponent(jobId) + "/resume");
      setStatus("running"); connect();
    } catch (e) { $("status-text").textContent = e.message; }
  };

  loadRepos();
  const initial = root.dataset.session;
  if (initial) open(initial); else show("empty");
  window.addEventListener("popstate", () => {
    const s = new URLSearchParams(location.search).get("session");
    if (s) open(s);
  });
})();
