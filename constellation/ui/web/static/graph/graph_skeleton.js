// Graph view markup: the toolbar, search results, canvas and side panel inside the container.
(function (parts) {
  "use strict";
  const {el, button} = parts;

  parts.buildSkeleton = function (view) {
    view.container.textContent = "";
    view.container.classList.add("gv");
    const bar = buildToolbar(view);
    view.results = el("ul", "gv-results");
    view.results.hidden = true;
    view.note = el("p", "gv-note muted");
    view.note.hidden = true;
    view.container.append(bar, view.results, view.note, buildBody(view));
  };

  function buildToolbar(view) {
    const bar = el("div", "gv-bar");
    view.search = el("input", "field gv-search");
    Object.assign(view.search, {type: "search", placeholder: "Search nodes by name or id"});
    view.search.setAttribute("aria-label", "Search nodes");
    view.chips = el("div", "gv-chips");
    view.chips.setAttribute("aria-label", "Show or hide node types");
    const fit = button("Fit", "", () => view.cy.fit(undefined, 40));
    bar.append(view.search, view.chips, fit);
    return bar;
  }

  function buildBody(view) {
    const canvas = el("div", "gv-canvas");
    view.cyBox = el("div", "gv-cy");
    view.state = el("div", "gv-state");
    view.state.setAttribute("role", "status");
    canvas.append(view.cyBox, view.state);
    view.side = el("aside", "gv-side");
    view.side.hidden = true;
    const body = el("div", "gv-body");
    body.append(canvas, view.side);
    return body;
  }
})(window.GraphParts);
