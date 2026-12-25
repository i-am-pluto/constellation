// A loop's page: render its reports as markdown and wire the run, pause, resume and delete buttons.
(function () {
  "use strict";
  document.querySelectorAll("pre.report").forEach((pre) => {
    const box = document.createElement("div");
    window.renderMarkdown(box, pre.textContent);
    pre.replaceWith(box);
  });
  const root = document.getElementById("loop");
  const url = "/api/loops/" + encodeURIComponent(root.dataset.loop);
  const json = (method, body) => ({method, headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const ACTIONS = {
    run: () => fetch(url + "/run", json("POST", {})),
    pause: () => fetch(url, json("PATCH", {enabled: false})),
    resume: () => fetch(url, json("PATCH", {enabled: true})),
    delete: () => (confirm("Delete this loop and its reports?") ? fetch(url, {method: "DELETE"}) : null),
  };
  root.querySelectorAll("[data-act]").forEach((button) => {
    button.onclick = async () => {
      const response = await ACTIONS[button.dataset.act]();
      if (!response) return;
      if (response.ok) { location.href = button.dataset.act === "delete" ? "/loops" : location.pathname; return; }
      const data = await response.json().catch(() => ({}));
      const error = document.getElementById("loop-error");
      error.textContent = data.detail || "Request failed (" + response.status + ").";
      error.hidden = false;
    };
  });
})();
