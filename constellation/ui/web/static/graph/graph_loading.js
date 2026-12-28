// Graph view data: loading the overview or a neighbourhood, merging it into the canvas and laying it out.
(function (parts) {
  "use strict";
  const {el, button, api} = parts;
  const OVERVIEW_LIMIT = 100;  // nodes in the overview; edges are capped the same, so at most 200 elements

  parts.showState = function (view, message, retry) {
    view.state.textContent = "";
    view.state.hidden = !message;
    if (!message) return;
    view.state.append(el("span", "", message));
    if (retry) view.state.append(button("Retry", "", retry));
  };

  function layout(cy, fitAfter) {
    const name = cytoscape("layout", "fcose") ? "fcose" : "cose";
    cy.scratch("gv-layout", name);
    cy.layout({name, animate: false, randomize: fitAfter, fit: fitAfter, padding: 40, nodeRepulsion: 9000,
               idealEdgeLength: 90, quality: "default"}).run();
    if (fitAfter && cy.zoom() > 1.4) { cy.zoom(1.4); cy.center(); }
  }

  // New nodes start scattered around `anchor`: fcose (randomize off) cannot separate nodes that share a point.
  function merge(view, graph, replace, anchor) {
    const cy = view.cy;
    const elements = [...graph.nodes, ...graph.edges];
    const wanted = new Set(elements.map((e) => e.data.id));
    const at = anchor || {x: 0, y: 0};
    let added = 0;
    cy.batch(() => {
      if (replace) cy.elements().filter((e) => !wanted.has(e.id())).remove();
      for (const element of elements) added += upsert(cy, element, at);
      parts.applyTypeFilter(view);
    });
    return added;
  }

  function upsert(cy, element, at) {  // returns how many elements were added: 0 or 1
    const current = cy.getElementById(element.data.id);
    if (current.nonempty()) { current.data(element.data); return 0; }
    const position = element.data.source ? undefined
      : {x: at.x + (Math.random() - 0.5) * 120, y: at.y + (Math.random() - 0.5) * 120};
    cy.add(Object.assign({}, element, {position}));
    return 1;
  }

  parts.load = async function (view) {
    parts.showState(view, "Loading the graph");
    let graph;
    try {
      graph = view.rootId ? await api.neighbourhood(view.rootId, view.opts.depth) : await api.overview(OVERVIEW_LIMIT);
    } catch (e) {
      parts.showState(view, "Could not load the graph (" + e.message + ").", () => parts.load(view));
      return false;
    }
    showGraph(view, graph);
    return true;
  };

  function showGraph(view, graph) {
    merge(view, graph, true);
    layout(view.cy, true);
    view.note.hidden = !!view.rootId || graph.nodes.length < OVERVIEW_LIMIT;
    view.note.textContent = "Showing the first " + OVERVIEW_LIMIT + " nodes. Search to open one node's neighbourhood.";
    parts.showState(view, graph.nodes.length ? "" : "Nothing here yet. Ask the chat to scan a repository.");
    view.cy.scratch("gv-loaded", true);
    view.emit("load", {root: view.rootId, nodes: graph.nodes.length});
  }

  parts.expand = async function (view, id) {
    let graph;
    try { graph = await api.neighbourhood(id, 1); }
    catch (e) { return; }
    if (merge(view, graph, false, view.cy.getElementById(id).position())) layout(view.cy, false);
  };

  parts.refresh = async function (view) {
    const selected = view.cy.$(":selected").map((e) => e.id());
    await parts.load(view);
    selected.forEach((id) => view.cy.getElementById(id).select());
  };
})(window.GraphParts);
