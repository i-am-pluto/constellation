// Graph view type chips: show or hide node types.
(function (parts) {
  "use strict";
  const {el, api} = parts;

  parts.loadTypeChips = async function (view) {
    let types;
    try { types = await api.types(); } catch (e) { return; }
    view.chips.textContent = "";
    for (const type of types.node_types) view.chips.append(typeChip(view, type));
  };

  function typeChip(view, type) {
    const hidden = view.hiddenTypes;
    const chip = el("button", "gv-chip gv-t-" + type, type);
    chip.type = "button";
    chip.setAttribute("aria-pressed", "true");
    chip.onclick = () => {
      if (hidden.has(type)) hidden.delete(type); else hidden.add(type);
      chip.setAttribute("aria-pressed", String(!hidden.has(type)));
      parts.applyTypeFilter(view);
    };
    return chip;
  }

  parts.applyTypeFilter = function (view) {
    view.cy.nodes().forEach((n) => { n.toggleClass("gv-hidden", view.hiddenTypes.has(n.data("type"))); });
  };
})(window.GraphParts);
