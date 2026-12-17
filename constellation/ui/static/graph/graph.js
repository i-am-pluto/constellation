// Thin Cytoscape canvas. All logic lives in the Python API; this only renders and forwards edits.
(function () {
  const COLORS = {application: "#4c78a8", repository: "#72b7b2", deployment: "#54a24b", connector: "#b279a2",
                  party: "#e45756", task: "#9d755d", document: "#bab0ac"};
  const $ = (id) => document.getElementById(id);
  const enc = encodeURIComponent;  // ids contain ':' and '>'
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  let cy, selected = null, connectFrom = null, questions = [], gapIds = [], gapIdx = -1;

  async function api(method, url, body) {
    const r = await fetch(url, {method, headers: {"Content-Type": "application/json"},
                                body: body === undefined ? undefined : JSON.stringify(body)});
    if (!r.ok) { setMsg(await failure(method, r)); throw new Error(r.status); }
    setMsg("");
    return r.json();
  }
  async function failure(method, r) {  // one readable line instead of the raw JSON body
    let detail = "";
    try { const d = (await r.json()).detail; detail = typeof d === "string" ? d : (d && d.message) || ""; } catch (e) { /* not json */ }
    return (method === "GET" ? "Could not load" : "Could not save") + " (HTTP " + r.status + ")" + (detail ? ": " + detail : "") + ".";
  }
  function setMsg(t) { $("msg").textContent = t; }
  function esc(s) { const d = document.createElement("div"); d.textContent = s; return d.innerHTML; }
  function showState(which) {
    for (const k of ["loading", "empty", "error"]) $("st-" + k).hidden = k !== which;
  }
  function legend() {
    $("legend").innerHTML = Object.entries(COLORS).map(([t, c]) =>
      `<li><span class="dot" style="background:${c}"></span>${t}</li>`).join("");
  }

  function style() {
    const warn = css("--warn"), text = css("--text"), muted = css("--muted"), accent = css("--accent");
    return [
      {selector: "node", style: {label: "data(label)", "background-color": (n) => COLORS[n.data("type")] || muted,
        "font-size": 12, color: text, "text-valign": "bottom", "text-margin-y": 5, width: 34, height: 34,
        "text-wrap": "ellipsis", "text-max-width": 110}},
      {selector: "edge", style: {width: 2, "line-color": css("--border"), "target-arrow-color": css("--border"),
        "target-arrow-shape": "triangle", "curve-style": "bezier", label: "data(type)", "font-size": 10, color: muted,
        "text-background-color": css("--page"), "text-background-opacity": 1, "text-background-padding": 2}},
      {selector: "[?low_confidence]", style: {"border-width": 3, "border-style": "dashed", "border-color": warn,
        "line-style": "dashed", "line-color": warn, "target-arrow-color": warn}},
      {selector: "[?ghost], [?props.ghost]", style: {opacity: 0.4, "border-style": "dotted", "border-width": 2,
        "border-color": muted}},
      {selector: "[?tombstoned]", style: {opacity: 0.25}},
      {selector: "[?locked]", style: {"border-width": 3, "border-style": "solid", "border-color": text}},
      {selector: "node.gap", style: {"border-width": 5, "border-style": "solid", "border-color": warn,
        "underlay-color": warn, "underlay-opacity": 0.2, "underlay-padding": 6, color: warn, "font-weight": "bold",
        label: (n) => n.data("label") + "  (" + n.data("gaps") + ")"}},
      {selector: ":selected", style: {"overlay-color": accent, "overlay-opacity": 0.25}},
      {selector: ".from", style: {"border-width": 4, "border-color": accent}},
    ];
  }

  // ---- gaps: low-confidence nodes plus nodes that are the subject of an open question
  function gapCount(n) {
    const open = questions.filter((q) => q.subject_id === n.id()).length;
    return open || (n.data("low_confidence") ? 1 : 0);
  }
  function markGaps() {
    cy.nodes().forEach((n) => { const c = gapCount(n); n.data("gaps", c); n.toggleClass("gap", $("gaps-toggle").checked && c > 0); });
    gapIds = cy.nodes().filter((n) => n.data("gaps") > 0).map((n) => n.id());
    $("gaps-box").hidden = !$("gaps-toggle").checked;
    $("gaps-title").textContent = "Gaps (" + gapIds.length + ")";
    $("gaps-list").innerHTML = gapIds.map((id, i) =>
      `<li data-i="${i}" class="${i === gapIdx ? "cur" : ""}"><span class="badge low">${cy.getElementById(id).data("gaps")}</span><span class="mono grow">${esc(id)}</span></li>`).join("");
    document.querySelectorAll("#gaps-list li").forEach((li) => { li.onclick = () => jump(+li.dataset.i); });
  }
  function jump(i) {
    if (!gapIds.length) return;
    gapIdx = (i + gapIds.length) % gapIds.length;
    const n = cy.getElementById(gapIds[gapIdx]);
    cy.elements().unselect(); n.select(); cy.animate({center: {eles: n}}, {duration: 150});
    showForm(n);
  }

  async function loadQuestions() {
    try { questions = await api("GET", "/api/questions"); } catch (e) { questions = []; }
  }

  async function load(keepSelection) {
    const root = $("root").value.trim(), depth = $("depth").value, minConf = $("minconf").value;
    const q = new URLSearchParams({depth, min_conf: minConf});
    if (root) q.set("root", root);
    showState("loading");
    let g;
    try { g = await api("GET", "/api/graph?" + q); } catch (e) { showState("error"); throw e; }
    await loadQuestions();
    const want = new Set([...g.nodes, ...g.edges].map((e) => e.data.id));
    cy.batch(() => {
      let added = false;
      cy.elements().filter((e) => !want.has(e.id())).remove();
      for (const el of [...g.nodes, ...g.edges]) {
        const cur = cy.getElementById(el.data.id);
        if (cur.nonempty()) cur.data(el.data); else { cy.add(el); added = true; }
      }
      if (added || !keepSelection) cy.layout({name: "cose", animate: false, padding: 60, nodeRepulsion: 120000, nodeOverlap: 60}).run(); if (cy.zoom() > 1.1) { cy.zoom(1.1); cy.center(); }
    });
    showState(g.nodes.length ? "" : "empty");
    cy.resize();
    markGaps();
    const sel = selected && cy.getElementById(selected.id());
    if (keepSelection && sel && sel.nonempty()) { sel.select(); showForm(sel); } else clearForm();
  }

  function clearForm() {
    selected = null; $("form").hidden = true; $("qbox").hidden = true; $("hint").hidden = false;
  }

  function showForm(el) {
    selected = el;
    const d = el.data(), isNode = el.isNode();
    $("form").hidden = false; $("hint").hidden = true;
    $("f-id").textContent = d.id;
    $("f-name-row").hidden = !isNode;
    $("f-name").value = isNode ? d.label : "";
    $("f-conf").value = d.confidence;
    $("f-props").value = JSON.stringify(d.props || {}, null, 1);
    $("f-meta").textContent = [d.type, d.provenance, d.last_verified_at || "never verified",
      d.locked ? "locked" : "", d.tombstoned ? "tombstoned" : ""].filter(Boolean).join(" | ");
    showQuestions(el);
  }

  // ---- open questions for the selected node: accept / reject / edit, then update in place
  async function showQuestions(el) {
    const id = el.id();
    let all = [];
    try { all = await api("GET", "/api/questions?group=" + enc(id)); } catch (e) { return; }
    if (!selected || selected.id() !== id) return;
    // The group filter is a prefix match, so an application also returns its children's questions.
    // List only this item's own questions and say how many belong to linked items.
    const qs = all.filter((q) => q.subject_id === id);
    const others = all.length - qs.length;
    $("qbox").hidden = qs.length === 0 && others === 0;
    $("qother").hidden = others === 0;
    $("qother").innerHTML = others ? others + " more open question" + (others === 1 ? " belongs" : "s belong") + " to items linked to this one. <a href=\"/questions\">Open the Questions page</a>." : "";
    $("qlist").innerHTML = qs.map((q, i) => {
      const edit = q.proposed.mode === "missing_edge" ? {dst: q.proposed.dst || ""} : (q.proposed.props || {});
      return `<div class="card q" data-i="${i}"><p class="${q.confidence < 0.7 ? "low" : ""}">${esc(q.text)}</p>
        <span class="lbl">Proposed</span><pre class="mono">${esc(JSON.stringify(q.proposed, null, 1))}</pre>
        <div class="row gap-1"><button class="btn btn-primary btn-sm" data-act="accept">Accept</button>
        <button class="btn btn-danger btn-sm" data-act="reject">Reject</button>
        <button class="btn btn-sm" data-act="edit">Edit</button></div>
        <div class="edit" hidden><textarea class="field mono" rows="4">${esc(JSON.stringify(edit, null, 1))}</textarea>
        <button class="btn btn-primary btn-sm" data-act="save-edit">Submit edit</button></div>
        <div class="err" role="alert"></div></div>`;
    }).join("");
    document.querySelectorAll("#qlist .q").forEach((box) => {
      const q = qs[+box.dataset.i];
      box.querySelectorAll("button").forEach((b) => { b.onclick = () => answer(q, b.dataset.act, box); });
    });
  }

  async function answer(q, act, box) {
    if (act === "edit") { box.querySelector(".edit").hidden = false; return; }
    const body = {action: act === "save-edit" ? "edit" : act};
    if (act === "save-edit") {
      try { body.value = JSON.parse(box.querySelector("textarea").value || "{}"); }
      catch (e) { box.querySelector(".err").textContent = "Edit value is not valid JSON."; return; }
    }
    const r = await fetch("/api/questions/" + enc(q.id) + "/answer", {method: "POST",
      headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
    if (!r.ok) { box.querySelector(".err").textContent = "Answer failed (" + r.status + "): " + (await r.text()); return; }
    await load(true);
  }

  async function save() {
    if (!selected) return;
    let props;
    try { props = JSON.parse($("f-props").value || "{}"); } catch (e) { return setMsg("props is not valid JSON"); }
    const body = {props, confidence: parseFloat($("f-conf").value)};
    const isNode = selected.isNode();
    if (isNode) body.name = $("f-name").value;
    await api("PATCH", (isNode ? "/api/nodes/" : "/api/edges/") + enc(selected.id()), body);
    await load(true);
  }

  async function remove() {
    if (!selected || !confirm("Delete " + selected.id() + "?")) return;
    await api("DELETE", (selected.isNode() ? "/api/nodes/" : "/api/edges/") + enc(selected.id()));
    await load();
  }

  async function addNode() {
    const type = $("n-type").value, name = $("n-name").value.trim();
    if (!name) return setMsg("name required");
    await api("POST", "/api/nodes", {id: type + ":" + name.toLowerCase().replace(/\s+/g, "-"), type, name});
    $("n-name").value = "";
    await load();
  }

  // Connect mode: click source node, then target node; creates an edge of the chosen type.
  async function onTap(evt) {
    const t = evt.target;
    if (t === cy) { connectFrom = null; cy.nodes().removeClass("from"); return clearForm(); }
    if ($("connect").checked && t.isNode()) {
      if (!connectFrom) { connectFrom = t; t.addClass("from"); return; }
      const src = connectFrom.id(); cy.nodes().removeClass("from"); connectFrom = null;
      await api("POST", "/api/edges", {type: $("e-type").value, src, dst: t.id()});
      return load();
    }
    gapIdx = gapIds.indexOf(t.id());
    showForm(t);
  }

  async function init() {
    cy = cytoscape({container: $("cy"), style: style(), wheelSensitivity: 0.3, maxZoom: 2, minZoom: 0.2});
    window.cy = cy;
    legend();
    $("n-type").innerHTML = Object.keys(COLORS).map((t) => `<option>${t}</option>`).join("");
    try {
      const types = await api("GET", "/api/edge-types");
      $("e-type").innerHTML = types.map((t) => `<option>${t.name}</option>`).join("");
    } catch (e) { $("e-type").innerHTML = "<option disabled selected>Edge types unavailable</option>"; }
    cy.on("tap", onTap);
    $("reload").onclick = () => load(); $("save").onclick = save; $("delete").onclick = remove; $("add").onclick = addNode;
    $("fit").onclick = () => cy.fit();
    window.addEventListener("resize", () => cy.resize());
    $("gaps-toggle").onchange = markGaps;
    $("gap-next").onclick = () => jump(gapIdx + 1); $("gap-prev").onclick = () => jump(gapIdx - 1);
    try { await load(); } catch (e) { return; }
    const focus = $("graph-page").dataset.focus;
    if (focus) {
      const n = cy.getElementById(focus);
      if (n.nonempty()) { n.select(); cy.center(n); gapIdx = gapIds.indexOf(focus); showForm(n); }
      else setMsg("Focus " + focus + " is not in this view.");
    }
  }
  document.addEventListener("DOMContentLoaded", init);
})();
