// GraphView: the one graph widget, used by the Graph page and by the chat's side pane.
//
//   const view = GraphView.mount(el, {rootId, depth, editable});
//   view.focus(id); view.refresh(); view.on("select", (data) => ...);
//
// It never loads the whole graph: with a root it shows that node's neighbourhood, without one a capped overview,
// and clicking a node adds that node's neighbours. Layout is fcose (cytoscape-fcose, vendored).
// This file is the entry point; load the other graph_*.js files before it (_graph_scripts.html).
(function (parts) {
  "use strict";

  function mount(container, options) {
    const view = createView(container, options);
    parts.buildSkeleton(view);
    createCanvas(view);
    parts.bindSearch(view);
    parts.bindCanvasEvents(view);
    window.addEventListener("resize", () => view.cy.resize());
    parts.loadTypeChips(view);
    return publicHandle(view, parts.load(view));
  }

  function createView(container, options) {
    const opts = Object.assign({depth: 1, editable: false}, options || {});
    const handlers = {};
    const emit = (name, arg) => (handlers[name] || []).forEach((cb) => cb(arg));
    return {container, opts, handlers, emit, hiddenTypes: new Set(), rootId: opts.rootId || null};
  }

  function createCanvas(view) {
    view.cy = cytoscape({container: view.cyBox, style: parts.style(), wheelSensitivity: 0.3, minZoom: 0.15,
                         maxZoom: 2.5});
    window.cy = view.cy;  // for debugging in the console and for browser tests
  }

  function publicHandle(view, ready) {
    return {
      ready,
      focus: (id) => ready.then(() => parts.focus(view, id)),
      refresh: () => parts.refresh(view),
      on(name, cb) { (view.handlers[name] = view.handlers[name] || []).push(cb); return this; },
      destroy() { view.cy.destroy(); view.container.textContent = ""; },
      cy: view.cy,
    };
  }

  window.GraphView = {mount};
})(window.GraphParts);
