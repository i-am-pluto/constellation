// Graph view API calls.
(function (parts) {
  "use strict";
  const enc = encodeURIComponent;  // ids contain ':' and '>'

  async function api(method, url, body) {
    const response = await fetch(url, {method, headers: body ? {"Content-Type": "application/json"} : {},
                                       body: body ? JSON.stringify(body) : undefined});
    let data = null;
    try { data = await response.json(); } catch (e) { /* not json */ }
    if (!response.ok) throw failure(response.status, data);
    return data;
  }

  function failure(status, data) {
    const detail = data && (data.detail || data.error);
    const message = typeof detail === "string" ? detail : (detail && detail.message) || "";
    return new Error("HTTP " + status + (message ? ": " + message : ""));
  }

  parts.api = {
    overview: (limit) => api("GET", "/api/graph?limit=" + limit),
    neighbourhood: (rootId, depth) => api("GET", "/api/graph?root=" + enc(rootId) + "&depth=" + depth),
    types: () => api("GET", "/api/types"),
    search: (query) => api("GET", "/api/search?limit=10&q=" + enc(query)),
    saveConnectionInfo: (edgeId, text) => api("PATCH", "/api/edges/" + enc(edgeId) + "/connection-info", {text}),
    saveNode: (nodeId, changes) => api("PATCH", "/api/nodes/" + enc(nodeId), changes),
    deleteNode: (nodeId) => api("DELETE", "/api/nodes/" + enc(nodeId)),
  };
})(window.GraphParts);
