// GraphView: the one graph widget, used by the Graph page and by the chat's side pane.
//
//   const view = GraphView.mount(el, {rootId, depth, editable});
//   view.focus(id); view.refresh(); view.on("select", (data) => ...);
//
// It never loads the whole graph: with a root it shows that node's neighbourhood, without one a capped overview,
// and clicking a node adds that node's neighbours. Layout is fcose (cytoscape-fcose, vendored).
(function () {
  "use strict";
  const OVERVIEW_LIMIT = 100;  // nodes in the overview; edges are capped the same, so at most 200 elements
  const enc = encodeURIComponent;  // ids contain ':' and '>'

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function button(label, cls, onClick) {
    const b = el("button", "btn btn-sm " + (cls || ""), label);
    b.type = "button";
    b.onclick = onClick;
    return b;
  }
  async function api(method, url, body) {
    const response = await fetch(url, {method, headers: body ? {"Content-Type": "application/json"} : {},
                                       body: body ? JSON.stringify(body) : undefined});
    let data = null;
    try { data = await response.json(); } catch (e) { /* not json */ }
    if (!response.ok) {
      const detail = data && (data.detail || data.error);
      const message = typeof detail === "string" ? detail : (detail && detail.message) || "";
      throw new Error("HTTP " + response.status + (message ? ": " + message : ""));
    }
    return data;
  }
  const token = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

  function style() {
    const text = token("--text"), muted = token("--muted"), warn = token("--warn"), accent = token("--accent");
    return [
      {selector: "node", style: {label: "data(label)", "font-size": 12, color: text, "text-valign": "bottom",
        "text-margin-y": 5, width: 30, height: 30, "text-wrap": "ellipsis", "text-max-width": 120,
        "background-color": muted}},
      {selector: "node[type = 'application']", style: {"background-color": token("--accent"), shape: "round-rectangle"}},
      {selector: "node[type = 'repository']", style: {"background-color": token("--info")}},
      {selector: "node[type = 'deployment']", style: {"background-color": token("--ok")}},
      {selector: "node[type = 'connector']", style: {"background-color": token("--chip-scanner"), shape: "diamond"}},
      {selector: "node[type = 'interface']", style: {"background-color": token("--warn"), shape: "hexagon"}},
      {selector: "node[type = 'party']", style: {"background-color": token("--danger"), shape: "ellipse"}},
      {selector: "edge", style: {width: 1.5, "line-color": token("--border"), "target-arrow-color": token("--border"),
        "target-arrow-shape": "triangle", "curve-style": "bezier", "font-size": 10, color: muted,
        "text-rotation": "autorotate", "text-background-color": token("--page"), "text-background-opacity": 1}},
      {selector: "edge[connection_info != '']", style: {width: 2.5}},
      // relationship names only where someone is looking: on every edge at once they bury the graph
      {selector: "edge.gv-named, edge:selected", style: {label: (e) => e.data("type").replace(/_/g, " ")}},
      {selector: "[?low_confidence]", style: {"border-width": 3, "border-style": "dashed", "border-color": warn,
        "line-style": "dashed", "line-color": warn, "target-arrow-color": warn}},
      {selector: "[?locked]", style: {"border-width": 2, "border-color": text}},
      {selector: ".gv-hidden", style: {display: "none"}},
      {selector: ":selected", style: {"overlay-color": accent, "overlay-opacity": 0.2}},
    ];
  }

  function mount(container, options) {
    const opts = Object.assign({depth: 1, editable: false}, options || {});
    const handlers = {};
    const emit = (name, arg) => (handlers[name] || []).forEach((cb) => cb(arg));
    const hiddenTypes = new Set();
    let rootId = opts.rootId || null;

    // ---- skeleton
    container.textContent = "";
    container.classList.add("gv");
    const bar = el("div", "gv-bar");
    const search = el("input", "field gv-search");
    Object.assign(search, {type: "search", placeholder: "Search nodes by name or id"});
    search.setAttribute("aria-label", "Search nodes");
    const chips = el("div", "gv-chips");
    chips.setAttribute("aria-label", "Show or hide node types");
    const fit = button("Fit", "", () => cy.fit(undefined, 40));
    bar.append(search, chips, fit);
    const results = el("ul", "gv-results");
    results.hidden = true;
    const canvas = el("div", "gv-canvas");
    const cyBox = el("div", "gv-cy");
    const state = el("div", "gv-state");
    state.setAttribute("role", "status");
    canvas.append(cyBox, state);
    const side = el("aside", "gv-side");
    side.hidden = true;
    const note = el("p", "gv-note muted");
    note.hidden = true;
    const body = el("div", "gv-body");
    body.append(canvas, side);
    container.append(bar, results, note, body);

    const cy = cytoscape({container: cyBox, style: style(), wheelSensitivity: 0.3, minZoom: 0.15, maxZoom: 2.5});
    window.cy = cy;  // for debugging in the console and for browser tests

    function showState(message, retry) {
      state.textContent = "";
      state.hidden = !message;
      if (!message) return;
      state.append(el("span", "", message));
      if (retry) state.append(button("Retry", "", retry));
    }

    function layout(fitAfter) {
      const name = cytoscape("layout", "fcose") ? "fcose" : "cose";
      cy.scratch("gv-layout", name);
      cy.layout({name, animate: false, randomize: fitAfter, fit: fitAfter, padding: 40, nodeRepulsion: 9000,
                 idealEdgeLength: 90, quality: "default"}).run();
      if (fitAfter && cy.zoom() > 1.4) { cy.zoom(1.4); cy.center(); }
    }

    // New nodes start scattered around `anchor`: fcose (randomize off) cannot separate nodes that share a point.
    function merge(graph, replace, anchor) {
      const elements = [...graph.nodes, ...graph.edges];
      const wanted = new Set(elements.map((e) => e.data.id));
      const at = anchor || {x: 0, y: 0};
      let added = 0;
      cy.batch(() => {
        if (replace) cy.elements().filter((e) => !wanted.has(e.id())).remove();
        for (const element of elements) {
          const current = cy.getElementById(element.data.id);
          if (current.nonempty()) { current.data(element.data); continue; }
          const position = element.data.source ? undefined
            : {x: at.x + (Math.random() - 0.5) * 120, y: at.y + (Math.random() - 0.5) * 120};
          cy.add(Object.assign({}, element, {position}));
          added += 1;
        }
        applyTypeFilter();
      });
      return added;
    }

    async function load() {
      showState("Loading the graph");
      const query = rootId ? "root=" + enc(rootId) + "&depth=" + opts.depth : "limit=" + OVERVIEW_LIMIT;
      let graph;
      try { graph = await api("GET", "/api/graph?" + query); }
      catch (e) {
        showState("Could not load the graph (" + e.message + ").", () => load());
        return false;
      }
      merge(graph, true);
      layout(true);
      note.hidden = !!rootId || graph.nodes.length < OVERVIEW_LIMIT;
      note.textContent = "Showing the first " + OVERVIEW_LIMIT + " nodes. Search to open one node's neighbourhood.";
      showState(graph.nodes.length ? "" : "Nothing here yet. Ask the chat to scan a repository.");
      cy.scratch("gv-loaded", true);
      emit("load", {root: rootId, nodes: graph.nodes.length});
      return true;
    }

    async function expand(id) {
      let graph;
      try { graph = await api("GET", "/api/graph?root=" + enc(id) + "&depth=1"); }
      catch (e) { return; }
      if (merge(graph, false, cy.getElementById(id).position())) layout(false);
    }

    // ---- type chips
    async function loadTypes() {
      let types;
      try { types = await api("GET", "/api/types"); } catch (e) { return; }
      chips.textContent = "";
      for (const type of types.node_types) {
        const chip = el("button", "gv-chip gv-t-" + type, type);
        chip.type = "button";
        chip.setAttribute("aria-pressed", "true");
        chip.onclick = () => {
          if (hiddenTypes.has(type)) hiddenTypes.delete(type); else hiddenTypes.add(type);
          chip.setAttribute("aria-pressed", String(!hiddenTypes.has(type)));
          applyTypeFilter();
        };
        chips.append(chip);
      }
    }
    function applyTypeFilter() {
      cy.nodes().forEach((n) => { n.toggleClass("gv-hidden", hiddenTypes.has(n.data("type"))); });
    }

    // ---- search
    let searchTimer = null;
    search.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(runSearch, 200);
    });
    async function runSearch() {
      const q = search.value.trim();
      results.textContent = "";
      results.hidden = !q;
      if (!q) return;
      let found;
      try { found = await api("GET", "/api/search?limit=10&q=" + enc(q)); }
      catch (e) { results.append(el("li", "muted", "Search failed: " + e.message)); return; }
      if (!found.length) results.append(el("li", "muted", "No match"));
      for (const hit of found) {
        const li = el("li");
        const b = button(hit.name, "gv-hit", () => { results.hidden = true; focus(hit.id); });
        li.append(b, el("span", "muted mono", " " + hit.id));
        results.append(li);
      }
    }

    // ---- side panel
    function field(label, value) {
      const row = el("div", "gv-field");
      row.append(el("span", "lbl", label), el("span", "mono", value === undefined || value === null ? "" : String(value)));
      return row;
    }
    const sure = (c) => c >= 0.9 ? "Sure" : c >= 0.7 ? "Fairly sure" : "Not confirmed";
    const who = (s) => String(s).includes(":directory/") ? "From the " + String(s).split("/")[1] + " directory" : ({user: "A person said so", scanner: "Found in the code", model: "The agent worked it out"}[String(s).split(":")[0]] || s);
    const short = (id) => String(id).slice(String(id).lastIndexOf(":") + 1);
    function showDetails(element) {
      const d = element.data();
      side.textContent = "";
      side.hidden = false;
      const head = el("div", "gv-head");
      const title = element.isEdge() ? short(d.source) + " " + d.type.replace(/_/g, " ") + " " + short(d.target) : d.label;
      head.append(el("strong", "", title), button("Close", "", () => { side.hidden = true; cy.elements().unselect(); }));
      side.append(head, el("span", "muted mono", d.id));
      side.append(field("How sure", sure(Number(d.confidence))), field("How we know", who(d.provenance)),
                  field("Checked", d.last_verified_at ? String(d.last_verified_at).slice(0, 10) : "never"));
      if (d.locked) side.append(el("span", "badge", "locked by a person"));
      if (element.isEdge()) {
        side.append(connectionEditor(element));
      } else {
        for (const [k, v] of Object.entries(d.props || {})) {
          side.append(field(k.replace(/_/g, " "), typeof v === "object" ? (Array.isArray(v) ? v.join(", ") : JSON.stringify(v)) : v));
        }
        if (opts.editable) side.append(nodeEditor(element));
      }
    }

    function connectionEditor(edge) {
      const box = el("section", "gv-conn");
      box.append(el("h3", "", "Connection info"),
                 el("p", "muted", "How an agent reaches this: workspace, channel, space or page ids. Plain markdown."));
      const area = el("textarea", "field mono");
      area.rows = 7;
      area.value = edge.data("connection_info") || "";
      area.setAttribute("aria-label", "Connection info (markdown)");
      area.readOnly = !opts.editable;
      const status = el("span", "muted gv-status");
      status.setAttribute("role", "status");
      box.append(area);
      if (opts.editable) {
        const save = button("Save", "btn-primary", async () => {
          save.disabled = true;
          status.textContent = "Saving";
          try {
            const saved = await api("PATCH", "/api/edges/" + enc(edge.id()) + "/connection-info", {text: area.value});
            edge.data("connection_info", saved.connection_info);
            status.textContent = "Saved";
          } catch (e) { status.textContent = "Could not save (" + e.message + ")"; }
          save.disabled = false;
        });
        const row = el("div", "row gap-2");
        row.append(save, status);
        box.append(row);
      }
      return box;
    }

    function nodeEditor(node) {
      const box = el("section", "gv-edit");
      box.append(el("h3", "", "Edit"));
      const name = el("input", "field");
      name.value = node.data("label") || "";
      name.setAttribute("aria-label", "Name");
      const props = el("textarea", "field mono");
      props.rows = 5;
      props.value = JSON.stringify(node.data("props") || {}, null, 1);
      props.setAttribute("aria-label", "Properties (JSON)");
      const status = el("span", "muted gv-status");
      status.setAttribute("role", "status");
      const save = button("Save", "btn-primary", async () => {
        let parsed;
        try { parsed = JSON.parse(props.value || "{}"); }
        catch (e) { status.textContent = "Properties are not valid JSON."; return; }
        try {
          await api("PATCH", "/api/nodes/" + enc(node.id()), {name: name.value, props: parsed});
          status.textContent = "Saved";
          await refresh();
        } catch (e) { status.textContent = "Could not save (" + e.message + ")"; }
      });
      const remove = button("Delete", "btn-danger", async () => {
        if (!confirm("Delete " + node.id() + "?")) return;
        try { await api("DELETE", "/api/nodes/" + enc(node.id())); side.hidden = true; await refresh(); }
        catch (e) { status.textContent = "Could not delete (" + e.message + ")"; }
      });
      const row = el("div", "row gap-2");
      row.append(save, remove, status);
      box.append(el("span", "lbl", "Name"), name, el("span", "lbl", "Properties (JSON)"), props, row);
      return box;
    }

    // ---- interaction
    cy.on("tap", "node, edge", (evt) => {
      const target = evt.target;
      cy.elements().unselect();
      target.select();
      showDetails(target);
      emit("select", target.data());
      if (target.isNode()) expand(target.id());
    });
    cy.on("tap", (evt) => { if (evt.target === cy) side.hidden = true; });
    cy.on("mouseover select", "node, edge", (evt) => (evt.target.isNode() ? evt.target.connectedEdges() : evt.target).addClass("gv-named"));
    cy.on("mouseout unselect", "node, edge", (evt) => {
      const edges = evt.target.isNode() ? evt.target.connectedEdges() : evt.target;
      edges.filter((e) => !e.source().selected() && !e.target().selected()).removeClass("gv-named");
    });

    async function focus(id) {
      let node = cy.getElementById(id);
      if (node.empty()) {
        rootId = id;
        await load();
        node = cy.getElementById(id);
        if (node.empty()) { showState("Could not find " + id + " in the graph."); return; }
      }
      cy.elements().unselect();
      node.select();
      showDetails(node);
      cy.resize();  // the details panel narrows the canvas: centre in what is left
      cy.animate({center: {eles: node}, zoom: Math.max(cy.zoom(), 1)}, {duration: 150});
      emit("focus", id);
    }

    async function refresh() {
      const selected = cy.$(":selected").map((e) => e.id());
      await load();
      selected.forEach((id) => cy.getElementById(id).select());
    }

    window.addEventListener("resize", () => cy.resize());
    loadTypes();
    const ready = load();
    return {
      ready,
      focus: (id) => ready.then(() => focus(id)),
      refresh,
      on(name, cb) { (handlers[name] = handlers[name] || []).push(cb); return this; },
      destroy() { cy.destroy(); container.textContent = ""; },
      cy,
    };
  }

  window.GraphView = {mount};

  // The Graph page: <div id="graph-page" data-root data-focus data-depth> mounts an editable view.
  const page = document.getElementById("graph-page");
  if (page) {
    const view = mount(page, {rootId: page.dataset.root || null, depth: Number(page.dataset.depth) || 1, editable: true});
    if (page.dataset.focus) view.focus(page.dataset.focus);
  }
})();
