// Graph view side panel: what is known about the selected node or edge.
(function (parts) {
  "use strict";
  const {el, button} = parts;
  const SOURCES = {user: "A person said so", scanner: "Found in the code", model: "The agent worked it out"};

  const sure = (c) => c >= 0.9 ? "Sure" : c >= 0.7 ? "Fairly sure" : "Not confirmed";
  const who = (s) => String(s).includes(":directory/")
    ? "From the " + String(s).split("/")[1] + " directory"
    : (SOURCES[String(s).split(":")[0]] || s);
  const short = (id) => String(id).slice(String(id).lastIndexOf(":") + 1);

  function field(label, value) {
    const row = el("div", "gv-field");
    row.append(el("span", "lbl", label), el("span", "mono", value === undefined || value === null ? "" : String(value)));
    return row;
  }

  parts.showDetails = function (view, element) {
    const d = element.data();
    view.side.textContent = "";
    view.side.hidden = false;
    view.side.append(detailsHead(view, element), el("span", "muted mono", d.id));
    appendProvenance(view.side, d);
    if (element.isEdge()) {
      view.side.append(parts.connectionEditor(view, element));
      return;
    }
    appendProps(view.side, d.props);
    if (view.opts.editable) view.side.append(parts.nodeEditor(view, element));
  };

  function detailsHead(view, element) {
    const d = element.data();
    const head = el("div", "gv-head");
    const title = element.isEdge() ? short(d.source) + " " + d.type.replace(/_/g, " ") + " " + short(d.target) : d.label;
    const close = button("Close", "", () => { view.side.hidden = true; view.cy.elements().unselect(); });
    head.append(el("strong", "", title), close);
    return head;
  }

  function appendProvenance(side, d) {
    side.append(field("How sure", sure(Number(d.confidence))), field("How we know", who(d.provenance)),
                field("Checked", d.last_verified_at ? String(d.last_verified_at).slice(0, 10) : "never"));
    if (d.locked) side.append(el("span", "badge", "locked by a person"));
  }

  function appendProps(side, props) {
    for (const [k, v] of Object.entries(props || {})) {
      const shown = typeof v === "object" ? (Array.isArray(v) ? v.join(", ") : JSON.stringify(v)) : v;
      side.append(field(k.replace(/_/g, " "), shown));
    }
  }
})(window.GraphParts);
