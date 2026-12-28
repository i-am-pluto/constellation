// Graph view cytoscape stylesheet, coloured from the page's CSS tokens.
(function (parts) {
  "use strict";
  const token = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

  parts.style = () => [...nodeStyles(), ...edgeStyles(), ...stateStyles()];

  function nodeStyles() {
    const typed = (type, style) => ({selector: "node[type = '" + type + "']", style});
    return [
      {selector: "node", style: {label: "data(label)", "font-size": 12, color: token("--text"), "text-valign": "bottom",
        "text-margin-y": 5, width: 30, height: 30, "text-wrap": "ellipsis", "text-max-width": 120,
        "background-color": token("--muted")}},
      typed("application", {"background-color": token("--accent"), shape: "round-rectangle"}),
      typed("repository", {"background-color": token("--info")}),
      typed("deployment", {"background-color": token("--ok")}),
      typed("connector", {"background-color": token("--chip-scanner"), shape: "diamond"}),
      typed("interface", {"background-color": token("--warn"), shape: "hexagon"}),
      typed("party", {"background-color": token("--danger"), shape: "ellipse"}),
    ];
  }

  function edgeStyles() {
    return [
      {selector: "edge", style: {width: 1.5, "line-color": token("--border"), "target-arrow-color": token("--border"),
        "target-arrow-shape": "triangle", "curve-style": "bezier", "font-size": 10, color: token("--muted"),
        "text-rotation": "autorotate", "text-background-color": token("--page"), "text-background-opacity": 1}},
      {selector: "edge[connection_info != '']", style: {width: 2.5}},
      // relationship names only where someone is looking: on every edge at once they bury the graph
      {selector: "edge.gv-named, edge:selected", style: {label: (e) => e.data("type").replace(/_/g, " ")}},
    ];
  }

  function stateStyles() {
    const warn = token("--warn");
    return [
      {selector: "[?low_confidence]", style: {"border-width": 3, "border-style": "dashed", "border-color": warn,
        "line-style": "dashed", "line-color": warn, "target-arrow-color": warn}},
      {selector: "[?locked]", style: {"border-width": 2, "border-color": token("--text")}},
      {selector: ".gv-hidden", style: {display: "none"}},
      {selector: ":selected", style: {"overlay-color": token("--accent"), "overlay-opacity": 0.2}},
    ];
  }
})(window.GraphParts);
