// Graph view pointer handling and focusing one node.
(function (parts) {
  "use strict";

  parts.bindCanvasEvents = function (view) {
    const cy = view.cy;
    cy.on("tap", "node, edge", (evt) => selectAndExpand(view, evt.target));
    cy.on("tap", (evt) => { if (evt.target === cy) view.side.hidden = true; });
    cy.on("mouseover select", "node, edge", (evt) => edgesAround(evt.target).addClass("gv-named"));
    cy.on("mouseout unselect", "node, edge", (evt) => unnameEdges(evt.target));
  };

  function select(view, element) {
    view.cy.elements().unselect();
    element.select();
    parts.showDetails(view, element);
  }

  function selectAndExpand(view, target) {
    select(view, target);
    view.emit("select", target.data());
    if (target.isNode()) parts.expand(view, target.id());
  }

  const edgesAround = (element) => element.isNode() ? element.connectedEdges() : element;

  function unnameEdges(element) {
    edgesAround(element).filter((e) => !e.source().selected() && !e.target().selected()).removeClass("gv-named");
  }

  parts.focus = async function (view, id) {
    const node = await findOrLoad(view, id);
    if (!node) return;
    select(view, node);
    view.cy.resize();  // the details panel narrows the canvas: centre in what is left
    view.cy.animate({center: {eles: node}, zoom: Math.max(view.cy.zoom(), 1)}, {duration: 150});
    view.emit("focus", id);
  };

  async function findOrLoad(view, id) {
    const node = view.cy.getElementById(id);
    if (!node.empty()) return node;
    view.rootId = id;
    await parts.load(view);
    const loaded = view.cy.getElementById(id);
    if (!loaded.empty()) return loaded;
    parts.showState(view, "Could not find " + id + " in the graph.");
    return null;
  }
})(window.GraphParts);
