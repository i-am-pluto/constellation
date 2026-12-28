// Graph page: one editable GraphView; ?root= opens a node's neighbourhood and ?focus= selects a node in it.
(function () {
  const page = document.getElementById("graph-page");
  const view = GraphView.mount(page, {rootId: page.dataset.root || null, depth: Number(page.dataset.depth) || 1,
                                      editable: true});
  if (page.dataset.focus) view.focus(page.dataset.focus);
})();
