// A proposal card a person accepts, rejects or edits.
(function (chat) {
  "use strict";
  const {el, btn, state} = chat;
  const DECIDED = {applied: "Applied", rejected: "Rejected", accepted: "Accepted", failed: "Failed"};
  const EDITABLE = {graph_change: "spec", answer: "value", vendor_write: "args", loop: "spec"};  // a connection has nothing to edit

  chat.proposalCard = function (p) {
    const card = el("div", "card ch-proposal");
    const err = el("p", "ch-err"); err.hidden = true;
    const result = el("p", "ch-result"); result.hidden = true;
    const decide = (action, value) => sendDecision(card, err, p.id, value === undefined ? {action} : {action, value});
    const editor = valueEditor(p, decide, err);
    const buttons = decisionButtons(p, decide, editor.box);
    const actions = el("div", "row gap-2"); actions.append(...buttons);
    appendSummary(card, p);
    card.append(actions, editor.box, result, err);
    appendGraphLink(card, p);
    addCardControls(card, p, [...buttons, editor.area, editor.save], editor.box, result);
    card.dataset.proposal = p.id;
    return card;
  };

  async function sendDecision(card, err, proposalId, decision) {
    card.lock(); err.hidden = true;
    try {
      const done = await chat.api.decideProposal(state.chatId, proposalId, decision);
      card.decided(done.status, done.outcome);
    } catch (e) {
      if (e.code !== "proposal_closed") card.unlock();
      err.textContent = e.message; err.hidden = false;
    }
  }

  function valueEditor(p, decide, err) {
    const area = el("textarea", "field mono"); area.rows = 6;
    area.value = JSON.stringify((p.payload || {})[EDITABLE[p.kind]] || {}, null, 2);
    area.setAttribute("aria-label", "Edited value (JSON)");
    const box = el("div", "ch-edit"); box.hidden = true;
    const save = btn("Save and accept", "btn-primary btn-sm", () => {
      try { decide("edit", JSON.parse(area.value)); }
      catch (e) { err.textContent = "That is not valid JSON."; err.hidden = false; }
    });
    box.append(area, save);
    return {box, area, save};
  }

  function decisionButtons(p, decide, editBox) {
    const buttons = [btn("Accept", "btn-primary btn-sm", () => decide("accept")),
                     btn("Reject", "btn-sm", () => decide("reject"))];
    if (EDITABLE[p.kind]) buttons.push(btn("Edit details", "btn-sm", () => { editBox.hidden = !editBox.hidden; }));
    return buttons;
  }

  function appendSummary(card, p) {
    const what = chat.describeProposal(p);
    card.append(el("div", "ch-kind", chat.proposalHeading(p.kind)), el("p", "ch-what", what.title),
                details([...what.rows, ["Why", p.reason]]));
  }

  function details(pairs) {
    const dl = el("dl", "ch-prop");
    pairs.forEach(([k, v]) => {
      if (v === undefined || v === null || v === "") return;
      dl.append(el("dt", "", k), el("dd", "", typeof v === "object" ? JSON.stringify(v) : String(v)));
    });
    return dl;
  }

  function appendGraphLink(card, p) {
    const spec = (p.payload || {}).spec || {};
    const target = spec.id || (spec.src && spec.dst ? spec.src : null);
    if (!target) return;
    const a = chat.link("Show on graph", "#", () => chat.showGraph(target));
    a.className = "ch-note";
    card.append(a);
  }

  function addCardControls(card, p, inputs, editBox, result) {
    card.lock = () => { inputs.forEach((i) => { i.disabled = true; }); };
    card.unlock = () => { if (!card.dataset.status) inputs.forEach((i) => { i.disabled = false; }); };
    card.decided = (status, outcome) => {
      card.dataset.status = status; card.lock(); editBox.hidden = true;
      showResult(result, p, status, outcome);
      if (status === "applied" && state.pane && !state.replaying) state.pane.refresh();
    };
  }

  function showResult(result, p, status, outcome) {
    const why = outcome && outcome.error ? ": " + outcome.error : "";
    result.textContent = (DECIDED[status] || status) + why; result.hidden = false;
    result.className = "ch-result" + (status === "failed" ? " ch-err" : "");
    if (status !== "applied" || (p.kind !== "vendor" && p.kind !== "directory")) return;
    const text = outcome && outcome.status === "needs_login" ? "Log in to finish" : "Open";
    const href = "/vendors/" + encodeURIComponent((outcome || {}).vendor_id || "");
    result.append(document.createTextNode(" · "), chat.link(text, href));
  }
})(window.ChatPage);
