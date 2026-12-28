/* Shared htmx behaviour: a failed request shows the error state in place of the content (never a spinner or an empty state). */
(function () {
  "use strict";
  function showError(target, path, verb) {
    const tpl = document.getElementById("tpl-state-error");
    if (!target || !target.isConnected || !tpl) return;
    target.innerHTML = tpl.innerHTML;
    const retry = target.querySelector("[data-retry]");
    if (retry) retry.onclick = () => {
      if (verb === "get" && path && window.htmx) {
        target.innerHTML = "";
        window.htmx.ajax("GET", path, {target: target, swap: "innerHTML"});
      } else location.reload();
    };
  }
  document.addEventListener("htmx:beforeSwap", (e) => {
    const x = e.detail.xhr;
    if (x && x.status >= 400 && /class="state state-error"/.test(x.responseText || "")) {
      e.detail.shouldSwap = true;  // the server sent its own error state: show it
      e.detail.isError = false;
    }
  });
  function onFail(e) {
    const d = e.detail || {};
    const p = d.pathInfo || {};
    showError(d.target || e.target, p.requestPath, (d.requestConfig && d.requestConfig.verb) || "");
  }
  document.addEventListener("htmx:responseError", onFail);
  document.addEventListener("htmx:sendError", onFail);
})();
