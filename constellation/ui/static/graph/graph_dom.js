// Graph view DOM builders. Loaded first: it creates the namespace the graph view's files share.
(function () {
  "use strict";
  const parts = window.GraphParts = {};

  parts.el = function (tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };

  parts.button = function (label, cls, onClick) {
    const b = parts.el("button", "btn btn-sm " + (cls || ""), label);
    b.type = "button";
    b.onclick = onClick;
    return b;
  };
})();
