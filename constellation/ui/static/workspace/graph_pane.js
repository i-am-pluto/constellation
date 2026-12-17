// Reusable graph pane. window.GraphPane.mount(el, {appId, depth, threshold}) -> pane.
// Self-contained: needs cytoscape (and optionally the fcose layout) on the page, plus css/app.css and graph_pane.css.
(function () {
  "use strict";
  // Node colour by type (same palette the graph page uses; no token exists for these yet).
  const TYPE_COLORS = {application: "#4c78a8", repository: "#72b7b2", deployment: "#54a24b", connector: "#b279a2",
                       party: "#e45756", task: "#9d755d", document: "#bab0ac"};
  const CHIPS = {user: "chip-user", scanner: "chip-scanner", model: "chip-model"};
  let fcoseRegistered = false;

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function token(name, fallback) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
  }
  function isLow(data, threshold) {
    return !!data.low_confidence || (typeof data.confidence === "number" && data.confidence < threshold);
  }
  function cyStyle() {
    const warn = token("--warn", "#b45309"), text = token("--text", "#111827"), muted = token("--muted", "#6b7280"),
          border = token("--border", "#e5e7eb"), accent = token("--accent", "#4f46e5"), surface = token("--surface", "#ffffff");
    return [
      {selector: "node", style: {label: "data(label)", "background-color": (n) => TYPE_COLORS[n.data("type")] || "#888",
        "font-size": 11, color: text, "text-valign": "bottom", "text-margin-y": 5, width: 30, height: 30,
        "border-width": 0, "text-wrap": "ellipsis", "text-max-width": 90, "text-background-color": surface, "text-background-opacity": 0.85, "text-background-padding": 1}},
      {selector: "edge", style: {width: 1.5, "line-color": "#9ca3af", "target-arrow-color": "#9ca3af",
        "target-arrow-shape": "triangle", "curve-style": "bezier", label: "", "font-size": 10, color: muted,
        "text-background-color": surface, "text-background-opacity": 1, "text-background-padding": 2}},
      {selector: "edge.gp-hover, edge:selected", style: {label: "data(type)"}},
      {selector: "node.gp-locked", style: {"border-width": 3, "border-style": "solid", "border-color": text}},
      {selector: "node.gp-low", style: {"border-width": 3, "border-style": "solid", "border-color": warn}},
      {selector: "edge.gp-low", style: {"line-style": "dashed", "line-color": warn, "target-arrow-color": warn}},
      {selector: ".gp-tomb", style: {display: "none"}},
      {selector: "node:selected", style: {"overlay-color": accent, "overlay-opacity": 0.2, "overlay-padding": 6}},
    ];
  }

  function mount(host, opts) {
    opts = opts || {};
    const appId = opts.appId, depth = opts.depth === undefined ? 2 : opts.depth;
    let threshold = opts.threshold === undefined ? 0.7 : opts.threshold;
    let highlight = true, loaded = false, seq = 0, tipTimer = null;
    const selectCbs = [];

    if (!fcoseRegistered && window.cytoscape && window.cytoscapeFcose) {
      window.cytoscape.use(window.cytoscapeFcose);
      fcoseRegistered = true;
    }
    const layoutName = fcoseRegistered ? "fcose" : "cose";

    host.textContent = "";
    const root = el("div", "gp");
    const cyEl = el("div", "gp-cy");
    const overlay = el("div", "gp-overlay"); overlay.hidden = true;
    const tip = el("div", "card gp-tip"); tip.hidden = true;
    root.append(cyEl, overlay, tip);
    host.append(root);

    const cy = window.cytoscape({container: cyEl, style: cyStyle(), wheelSensitivity: 0.3, maxZoom: 2});

    function showOverlay(kind, title, hint, retry) {
      overlay.textContent = "";
      overlay.className = "gp-overlay";
      if (kind === "busy") overlay.classList.add("gp-busy");
      const box = el("div", "state state-" + kind);
      box.setAttribute("role", kind === "error" ? "alert" : "status");
      box.append(el("strong", "", title));
      if (hint) box.append(el("div", "", hint));
      if (retry) {
        const b = el("button", "btn btn-primary btn-sm", "Retry");
        b.type = "button";
        b.onclick = () => pane.refresh();
        box.append(b);
      }
      overlay.append(box);
      overlay.dataset.state = kind;
      overlay.hidden = false;
    }
    function hideOverlay() { overlay.hidden = true; delete overlay.dataset.state; }

    function classify(e) {
      const d = e.data();
      e.toggleClass("gp-locked", !!d.locked);
      e.toggleClass("gp-tomb", !!d.tombstoned);
      e.toggleClass("gp-low", highlight && isLow(d, threshold));
    }
    function classifyAll() { cy.elements().forEach(classify); }
    function visibleNodes() { return cy.nodes().filter((n) => !n.hasClass("gp-tomb")); }

    function normalize(g) {
      const list = Array.isArray(g) ? g : [...(g.nodes || []), ...(g.edges || [])];
      const nodes = [], edges = [];
      list.forEach((x) => {
        const d = Object.assign({}, x.data || x);
        if (d.source !== undefined && d.target !== undefined) edges.push(d);
        else { d.label = d.label || d.name || d.id; nodes.push(d); }
      });
      return {nodes, edges};
    }

    function applyDiff(g) {
      const {nodes, edges} = normalize(g);
      const keep = new Set([...nodes, ...edges].map((d) => d.id));
      cy.elements().filter((e) => !keep.has(e.id())).remove();
      const fresh = [];
      cy.batch(() => {
        nodes.forEach((d) => {
          const ex = cy.getElementById(d.id);
          if (ex.nonempty()) ex.data(d); else fresh.push(d);
        });
        edges.forEach((d) => {
          const ex = cy.getElementById(d.id);
          if (ex.nonempty()) ex.data(d);
        });
      });
      const first = !loaded;
      const added = [];
      fresh.forEach((d) => {
        const n = cy.add({group: "nodes", data: d});
        added.push(n);
      });
      const edgeAdds = edges.filter((d) => cy.getElementById(d.id).empty() &&
        cy.getElementById(d.source).nonempty() && cy.getElementById(d.target).nonempty());
      edgeAdds.forEach((d) => added.push(cy.add({group: "edges", data: d})));
      classifyAll();
      if (first) {
        cy.layout({name: layoutName, animate: false, randomize: true, fit: true, padding: 60, nodeRepulsion: 45000, idealEdgeLength: 140, nodeOverlap: 30, componentSpacing: 120}).run();
      } else {
        // Keep existing positions; drop each new node next to a neighbour that is already placed.
        added.filter((e) => e.isNode()).forEach((n, i) => {
          const nb = n.neighborhood("node").filter((m) => !added.includes(m));
          const base = nb.nonempty() ? nb[0].position() : {x: cy.width() / 2, y: cy.height() / 2};
          const ang = i * 2.4;
          n.position({x: base.x + 90 * Math.cos(ang), y: base.y + 90 * Math.sin(ang)});
          n.style("opacity", 0);
          n.animate({style: {opacity: 1}}, {duration: 300, complete: () => n.removeStyle("opacity")});
        });
        added.filter((e) => e.isEdge()).forEach((e) => {
          e.style("opacity", 0);
          e.animate({style: {opacity: 1}}, {duration: 300, complete: () => e.removeStyle("opacity")});
        });
      }
      loaded = true;
    }

    async function refresh() {
      const mine = ++seq;
      showOverlay("loading", "Loading graph", "", false);
      overlay.classList.add("gp-busy");
      try {
        const url = "/api/graph?root=" + encodeURIComponent(appId) + "&depth=" + encodeURIComponent(depth);
        const r = await fetch(url);
        if (!r.ok) throw new Error("HTTP " + r.status);
        const g = await r.json();
        if (mine !== seq) return pane;
        applyDiff(g);
        if (visibleNodes().empty()) {
          showOverlay("empty", "Nothing on the graph yet", "Run a scan or onboard this application to add facts.", false);
        } else hideOverlay();
      } catch (err) {
        if (mine !== seq) return pane;
        showOverlay("error", "Could not load the graph", "The request failed (" + err.message + "). Retry, or check the API is running.", true);
      }
      return pane;
    }

    cy.on("select", "node", (evt) => { const d = evt.target.data(); selectCbs.forEach((cb) => cb(d)); });
    cy.on("mouseover", "node", (evt) => {
      const d = evt.target.data(), p = evt.target.renderedPosition();
      tip.textContent = "";
      tip.append(el("div", "gp-name", d.label || d.id));
      const meta = el("div", "gp-meta");
      meta.append(el("span", "muted", d.type || ""));
      meta.append(el("span", isLow(d, threshold) ? "badge low" : "badge",
        (typeof d.confidence === "number" ? d.confidence.toFixed(2) : "?") + (isLow(d, threshold) ? " low" : "")));
      meta.append(el("span", CHIPS[d.provenance] || "badge", d.provenance || "unknown"));
      tip.append(meta);
      tip.hidden = false;
      const w = tip.offsetWidth, h = tip.offsetHeight;
      tip.style.left = Math.max(4, Math.min(p.x + 16, root.clientWidth - w - 4)) + "px";
      tip.style.top = Math.max(4, Math.min(p.y - h - 8 < 4 ? p.y + 20 : p.y - h - 8, root.clientHeight - h - 4)) + "px";
    });
    cy.on("mouseout", "node", () => { tip.hidden = true; });
    cy.on("mouseover", "node", (evt) => evt.target.connectedEdges().addClass("gp-hover"));
    cy.on("mouseout", "node", (evt) => evt.target.connectedEdges().removeClass("gp-hover"));
    cy.on("tap", (evt) => { if (evt.target === cy) cy.elements().unselect(); });
    cy.on("drag", () => { tip.hidden = true; });

    const pane = {
      cy,
      refresh,
      focus(nodeId) {
        const n = cy.getElementById(nodeId);
        if (n.empty() || n.hasClass("gp-tomb")) return false;
        cy.elements().unselect();
        n.select();
        cy.animate({center: {eles: n}, duration: 250});
        n.addClass("gp-pulse");
        n.animate({style: {"overlay-color": token("--accent", "#4f46e5"), "overlay-opacity": 0.45, "overlay-padding": 14}}, {duration: 250})
         .animate({style: {"overlay-opacity": 0.2, "overlay-padding": 6}}, {duration: 450, complete: () => n.removeClass("gp-pulse")});
        return true;
      },
      onSelect(cb) { selectCbs.push(cb); return pane; },
      // highlightLow(0.7) turns it on at that threshold, highlightLow(false) off, highlightLow() toggles.
      highlightLow(t) {
        if (t === undefined) highlight = !highlight;
        else if (t === false) highlight = false;
        else { highlight = true; threshold = t; }
        classifyAll();
        return pane;
      },
      destroy() { seq++; cy.destroy(); host.textContent = ""; },
      ready: null,
    };
    pane.ready = refresh();
    return pane;
  }

  window.GraphPane = {mount};
})();
