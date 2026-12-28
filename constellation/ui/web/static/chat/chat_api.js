// Chat page API calls.
(function (chat) {
  "use strict";
  const ERRORS = {
    turn_in_progress: "The agent is still working on the last message. Wait for it to finish.",
    empty_message: "Type a message first.",
    chat_not_found: "That chat does not exist.",
    proposal_closed: "This proposal was already decided.",
  };
  const enc = encodeURIComponent;

  async function api(method, url, body) {
    const r = await fetch(url, {method, headers: body ? {"Content-Type": "application/json"} : {},
                                body: body ? JSON.stringify(body) : undefined});
    let data = null;
    try { data = await r.json(); } catch (e) { /* not json */ }
    if (!r.ok) throw failure(r.status, data);
    return data;
  }

  function failure(status, data) {
    const d = data && (data.error || data.detail);
    const code = d && typeof d === "object" ? d.code : null;
    const message = (code && ERRORS[code]) || (d && d.message) || (typeof d === "string" ? d : "Request failed (" + status + ").");
    const err = new Error(message);
    err.code = code;
    return err;
  }

  const chatUrl = (id) => "/api/chat/" + enc(id);

  chat.api = {
    listChats: () => api("GET", "/api/chat"),
    createChat: (applicationId) => api("POST", "/api/chat", applicationId ? {application_id: applicationId} : {}),
    getChat: (id) => api("GET", chatUrl(id)),
    sendMessage: (id, text) => api("POST", chatUrl(id) + "/messages", {text}),
    stopTurn: (id) => api("POST", chatUrl(id) + "/stop", {}),
    decideProposal: (id, proposalId, decision) => api("POST", chatUrl(id) + "/proposals/" + enc(proposalId), decision),
    suggestions: () => api("GET", "/api/chat/suggestions"),
    eventsUrl: (id, after) => "/api/sessions/" + enc(id) + "/events" + (after ? "?after=" + after : ""),
  };
})(window.ChatPage);
