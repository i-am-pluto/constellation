// What a proposal would do, in a sentence (title), then the few details that matter (rows).
(function (chat) {
  "use strict";
  const {label, words} = chat;
  const LINK_VERBS = {http: "calls", library: "uses", table: "writes to", queue: "sends to", topic: "publishes to",
                      event: "sends events to"};
  const HEADINGS = {vendor_write: "Suggested action", answer: "Suggested answer", loop: "Suggested plan",
                    vendor: "Suggested connection", link: "Suggested link between apps",
                    directory: "Suggested directory", graph_change: "Suggested change"};
  const appNames = (ids) => (ids || []).map(label).join(", ");

  function describeLoop(payload, spec) {
    const verb = spec.delete ? "Delete the loop " : spec.loop_id ? "Change the loop " : "New loop: ";
    return {title: verb + (spec.name || payload.name || ""),
            rows: [["Does", spec.instruction], ["Apps", appNames(spec.application_ids)],
                   ["Runs", payload.when],
                   ["Spend limit", spec.max_budget_usd ? "$" + spec.max_budget_usd + " per app and run" : ""]]};
  }

  function describeLink(payload, spec) {
    return {title: label(spec.from_app) + " " + (LINK_VERBS[spec.kind] || "talks to") + " " + label(spec.to_app),
            rows: [["Over", spec.name + " (" + spec.kind + ")"], ["How", spec.how],
                   ["Seen at", [...(spec.evidence_from || []), ...(spec.evidence_to || [])].join(", ")]]};
  }

  function describeDirectory(payload, spec) {
    return {title: (spec.location ? "Add the directory " : "Update the directory ") + spec.name,
            rows: [["From", spec.location], ["For", appNames(spec.app_ids) || (spec.location ? "every app" : "")],
                   ["How to read it", spec.guide]]};
  }

  function describeVendor(payload) {
    return {title: "Add " + payload.name, rows: [["Gives agents", (payload.categories || []).join(", ")]]};
  }

  function describeVendorWrite(payload) {
    return {title: "Run " + words(payload.tool) + " on " + payload.vendor_id, rows: Object.entries(payload.args || {})};
  }

  function describeAnswer(payload) {
    return {title: words(payload.action) === "reject" ? "Reject the suggested answer" : "Answer an open question",
            rows: [["Value", payload.value]]};
  }

  function describeGraphChange(payload, spec) {
    const rows = Object.entries(spec.props || {}).map(([k, v]) => [words(k), v]);
    if (spec.src && spec.dst) return {title: label(spec.src) + " " + words(spec.type) + " " + label(spec.dst), rows};
    return {title: "Add " + (spec.type || "node") + " " + (spec.name || label(spec.id)), rows};
  }

  const DESCRIBERS = {loop: describeLoop, link: describeLink, directory: describeDirectory, vendor: describeVendor,
                      vendor_write: describeVendorWrite, answer: describeAnswer};

  chat.describeProposal = function (p) {
    const payload = p.payload || {}, spec = payload.spec || payload;
    const describe = DESCRIBERS[p.kind] || describeGraphChange;
    return describe(payload, spec);
  };

  chat.proposalHeading = (kind) => HEADINGS[kind] || "Suggestion";
})(window.ChatPage);
