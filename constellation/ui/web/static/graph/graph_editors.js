// Graph view editors in the side panel: an edge's connection info, a node's name and properties.
(function (parts) {
  "use strict";
  const {el, button, api} = parts;

  function statusLine() {
    const status = el("span", "muted gv-status");
    status.setAttribute("role", "status");
    return status;
  }

  parts.connectionEditor = function (view, edge) {
    const box = el("section", "gv-conn");
    box.append(el("h3", "", "Connection info"),
               el("p", "muted", "How an agent reaches this: workspace, channel, space or page ids. Plain markdown."));
    const area = connectionText(edge, view.opts.editable);
    box.append(area);
    if (view.opts.editable) box.append(connectionActions(edge, area));
    return box;
  };

  function connectionText(edge, editable) {
    const area = el("textarea", "field mono");
    area.rows = 7;
    area.value = edge.data("connection_info") || "";
    area.setAttribute("aria-label", "Connection info (markdown)");
    area.readOnly = !editable;
    return area;
  }

  function connectionActions(edge, area) {
    const status = statusLine();
    const save = button("Save", "btn-primary", async () => {
      save.disabled = true;
      status.textContent = "Saving";
      try {
        const saved = await api.saveConnectionInfo(edge.id(), area.value);
        edge.data("connection_info", saved.connection_info);
        status.textContent = "Saved";
      } catch (e) { status.textContent = "Could not save (" + e.message + ")"; }
      save.disabled = false;
    });
    const row = el("div", "row gap-2");
    row.append(save, status);
    return row;
  }

  parts.nodeEditor = function (view, node) {
    const box = el("section", "gv-edit");
    box.append(el("h3", "", "Edit"));
    const name = nameInput(node);
    const props = propsInput(node);
    const row = nodeActions(view, node, name, props);
    box.append(el("span", "lbl", "Name"), name, el("span", "lbl", "Properties (JSON)"), props, row);
    return box;
  };

  function nameInput(node) {
    const name = el("input", "field");
    name.value = node.data("label") || "";
    name.setAttribute("aria-label", "Name");
    return name;
  }

  function propsInput(node) {
    const props = el("textarea", "field mono");
    props.rows = 5;
    props.value = JSON.stringify(node.data("props") || {}, null, 1);
    props.setAttribute("aria-label", "Properties (JSON)");
    return props;
  }

  function nodeActions(view, node, name, props) {
    const status = statusLine();
    const save = button("Save", "btn-primary", () => saveNode(view, node, name, props, status));
    const remove = button("Delete", "btn-danger", () => deleteNode(view, node, status));
    const row = el("div", "row gap-2");
    row.append(save, remove, status);
    return row;
  }

  async function saveNode(view, node, name, props, status) {
    let parsed;
    try { parsed = JSON.parse(props.value || "{}"); }
    catch (e) { status.textContent = "Properties are not valid JSON."; return; }
    try {
      await api.saveNode(node.id(), {name: name.value, props: parsed});
      status.textContent = "Saved";
      await parts.refresh(view);
    } catch (e) { status.textContent = "Could not save (" + e.message + ")"; }
  }

  async function deleteNode(view, node, status) {
    if (!confirm("Delete " + node.id() + "?")) return;
    try { await api.deleteNode(node.id()); view.side.hidden = true; await parts.refresh(view); }
    catch (e) { status.textContent = "Could not delete (" + e.message + ")"; }
  }
})(window.GraphParts);
