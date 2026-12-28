// Vendors pages: the list (added vendors, catalog, add from a source) and one vendor's page (tools and their
// access, skills, login, a connection test). Everything goes through /api/vendors.
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const enc = encodeURIComponent;

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function button(label, cls, onClick) {
    const b = el("button", "btn btn-sm " + (cls || ""), label);
    b.type = "button";
    b.onclick = onClick;
    return b;
  }
  async function api(method, url, body) {
    const response = await fetch(url, {method, headers: body ? {"Content-Type": "application/json"} : {},
                                       body: body ? JSON.stringify(body) : undefined});
    if (response.status === 204) return null;
    let data = null;
    try { data = await response.json(); } catch (e) { /* not json */ }
    if (!response.ok) {
      const detail = data && (data.detail || data.error);
      const message = typeof detail === "string" ? detail
        : Array.isArray(detail) ? detail.map((d) => d.msg).join("; ") : (detail && detail.message) || "";
      throw new Error(message || "Request failed (HTTP " + response.status + ").");
    }
    return data;
  }
  const categoriesOf = (text) => text.split(",").map((c) => c.trim()).filter(Boolean);
  function statusBadge(status) {
    return el("span", "badge vd-status-" + status, String(status).replace(/_/g, " "));
  }

  // ---------------------------------------------------------------- list page
  async function listPage() {
    try {
      const vendors = await api("GET", "/api/vendors");
      $("vl-loading").hidden = true;
      $("vl-empty").hidden = vendors.length > 0;
      $("vl-table").hidden = vendors.length === 0;
      const body = $("vl-table").querySelector("tbody");
      body.textContent = "";
      for (const vendor of vendors) {
        const row = el("tr");
        const link = el("a", "", vendor.name);
        link.href = "/vendors/" + enc(vendor.id);
        const name = el("td");
        name.append(link, el("span", "muted mono", " " + vendor.id));
        const status = el("td");
        status.append(statusBadge(vendor.status));
        row.append(name, el("td", "", vendor.kind), el("td", "", vendor.categories.join(", ")), status,
                   el("td", "", String(vendor.tools.length)));
        body.append(row);
      }
    } catch (e) {
      $("vl-loading").hidden = true;
      $("vl-error").hidden = false;
    }
    try {
      const catalog = await api("GET", "/api/vendors/catalog");
      for (const entry of catalog.filter((c) => c.id !== "context-repo")) {  // a directory has its own form
        const card = el("div", "vd-entry");
        card.append(el("strong", "", entry.name), el("span", "muted", (entry.categories || []).join(", ")),
                    el("span", "muted", entry.description || (entry.ref ? "pinned at " + String(entry.ref).slice(0, 12) : "")));
        const status = el("span", "muted");
        const add = button("Add", "btn-primary", async () => {
          add.disabled = true;
          status.textContent = "Adding";
          try {
            const vendor = await api("POST", "/api/vendors", {catalog: entry.id});
            location.href = "/vendors/" + enc(vendor.id);
          } catch (e) { status.textContent = e.message; add.disabled = false; }
        });
        const row = el("div", "row gap-2");
        row.append(add, status);
        card.append(row);
        $("catalog").append(card);
      }
    } catch (e) { $("catalog").append(el("p", "muted", "The catalog could not be loaded.")); }

    $("directory-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const submit = event.submitter;
      if (submit) submit.disabled = true;
      $("directory-status").textContent = "Adding the directory";
      try {
        const made = await api("POST", "/api/directories",
                               {name: $("directory-name").value.trim(), location: $("directory-location").value.trim()});
        location.href = "/vendors/" + enc(made.vendor_id);
      } catch (e) {
        $("directory-status").textContent = e.message;
        if (submit) submit.disabled = false;
      }
    });

    $("add-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const submit = event.submitter;
      if (submit) submit.disabled = true;
      $("add-status").textContent = "Adding and inspecting";
      try {
        const vendor = await api("POST", "/api/vendors", {
          source: $("vendor-source").value.trim(), kind: $("vendor-kind").value,
          name: $("vendor-name").value.trim() || null, categories: categoriesOf($("vendor-categories").value)});
        location.href = "/vendors/" + enc(vendor.id);
      } catch (e) {
        $("add-status").textContent = e.message;
        if (submit) submit.disabled = false;
      }
    });
  }

  // ---------------------------------------------------------------- one vendor
  function vendorPage(vendorId) {
    const base = "/api/vendors/" + enc(vendorId);
    let vendor = null;

    function message(text, tone) {
      const box = $("vd-message");
      box.hidden = !text;
      box.textContent = text || "";
      box.className = "callout" + (tone ? " callout-" + tone : "");
    }
    async function act(label, method, url, body) {
      message(label + "...");
      try { render(await api(method, url, body)); message(label + ": done."); }
      catch (e) { message(label + " failed: " + e.message, "danger"); }
    }

    function render(v) {
      vendor = v;
      $("vd-loading").hidden = true;
      $("vd-body").hidden = false;
      $("vd-name").textContent = v.name;
      const badge = statusBadge(v.status);
      badge.id = "vd-status";
      $("vd-status").replaceWith(badge);
      $("vd-meta").textContent = [v.kind, v.source, v.ref ? "@" + v.ref : "", v.checked_at ? "checked " + v.checked_at : ""]
        .filter(Boolean).join("  ·  ");
      if (v.error) message(v.error, "warn");
      if (v.drift && v.drift.length) message("Changed at the last inspection: " + v.drift.join("; "), "warn");
      $("vd-categories").value = v.categories.join(", ");

      const tools = document.querySelector(".vd-tools tbody");
      tools.textContent = "";
      if (!v.tools.length) {
        const row = el("tr");
        const cell = el("td", "muted", "No tools found yet. Log in if the server needs it, then re-inspect.");
        cell.colSpan = 4;
        row.append(cell);
        tools.append(row);
      }
      for (const tool of v.tools) {
        const access = el("select", "field");
        access.setAttribute("aria-label", "Access for " + tool.name);
        for (const value of ["read", "write"]) {
          const option = el("option", "", value);
          option.value = value;
          option.selected = tool.access === value;
          access.append(option);
        }
        access.onchange = () => act("Saving tool access", "PATCH", base,
                                    {tool_access: {[tool.server + ":" + tool.name]: access.value}});
        const accessCell = el("td");
        accessCell.append(access);
        if (tool.access_overridden) accessCell.append(el("span", "muted", " set by a person"));
        const row = el("tr");
        row.append(el("td", "mono", tool.server), el("td", "mono", tool.name), el("td", "muted", tool.description), accessCell);
        tools.append(row);
      }

      const skills = document.querySelector(".vd-skills");
      skills.textContent = "";
      if (!v.skills.length) skills.append(el("li", "muted", "This vendor brings no skills."));
      for (const skill of v.skills) {
        const item = el("li");
        item.append(el("strong", "mono", skill.name), document.createTextNode(" " + (skill.description || "")));
        skills.append(item);
      }

      renderLogin(v);

      const reads = v.tools.filter((t) => t.access === "read");
      const select = $("test-tool");
      select.textContent = "";
      for (const tool of reads) {
        const option = el("option", "", tool.server + ": " + tool.name);
        option.value = tool.name;
        select.append(option);
      }
      $("test-run").disabled = reads.length === 0;
    }

    function renderLogin(v) {
      const box = $("vd-login");
      box.textContent = "";
      const servers = Object.entries(v.servers || {});
      if (!servers.length) { box.append(el("p", "muted", "This vendor has no servers to log in to.")); return; }
      for (const [server, config] of servers) {
        const section = el("div", "stack");
        section.append(el("strong", "mono", server + " (" + (config.type || "stdio") + ")"));
        const status = el("span", "muted");
        if (config.type === "http") {
          const oauth = button("Log in with OAuth", "btn-primary", async () => {
            status.textContent = "Starting login";
            try {
              const started = await api("POST", base + "/login", {server});
              if (started.authorize_url) location.href = started.authorize_url;
              else { status.textContent = "Already logged in."; render(await api("GET", base)); }
            } catch (e) { status.textContent = e.message; }
          });
          const row = el("div", "row gap-2");
          row.append(oauth, status);
          section.append(row);
        }
        const token = el("input", "field");
        token.type = "password";
        token.autocomplete = "off";
        token.placeholder = "API key or personal token (stored encrypted)";
        token.setAttribute("aria-label", "Token for " + server);
        const envVar = el("input", "field mono");
        envVar.placeholder = config.type === "http" ? "Header (default Authorization: Bearer)" : "Environment variable, e.g. NOTION_TOKEN";
        envVar.setAttribute("aria-label", config.type === "http" ? "Header name" : "Environment variable");
        const save = button("Save token", "", async () => {
          if (!token.value) { status.textContent = "Enter a token first."; return; }
          const body = {server, token: token.value};
          if (envVar.value.trim()) body[config.type === "http" ? "header" : "env_var"] = envVar.value.trim();
          token.value = "";
          await act("Saving the token", "POST", base + "/token", body);
        });
        const tokenRow = el("div", "row gap-2");
        tokenRow.append(token, envVar, save);
        section.append(tokenRow);
        box.append(section);
      }
    }

    $("vd-inspect").onclick = () => act("Re-inspecting", "POST", base + "/inspect");
    $("vd-update").onclick = () => act("Updating from source", "POST", base + "/update");
    $("vd-delete").onclick = async () => {
      if (!confirm("Remove " + vendorId + "? Edges that use it lose their vendor.")) return;
      try { await api("DELETE", base); location.href = "/vendors"; }
      catch (e) { message("Remove failed: " + e.message, "danger"); }
    };
    $("vd-categories-form").addEventListener("submit", (event) => {
      event.preventDefault();
      act("Saving categories", "PATCH", base, {categories: categoriesOf($("vd-categories").value)});
    });
    $("test-run").onclick = async () => {
      const result = $("test-result");
      let args;
      try { args = JSON.parse($("test-args").value || "{}"); }
      catch (e) { result.hidden = false; result.className = "vd-result mono err"; result.textContent = "Arguments are not valid JSON."; return; }
      result.hidden = false;
      result.className = "vd-result mono";
      result.textContent = "Calling " + $("test-tool").value + "...";
      try {
        const outcome = await api("POST", base + "/test", {tool: $("test-tool").value, args});
        result.className = "vd-result mono" + (outcome.ok ? "" : " err");
        result.textContent = outcome.ok ? outcome.content : "Failed: " + (outcome.error || outcome.content);
      } catch (e) { result.className = "vd-result mono err"; result.textContent = e.message; }
    };

    api("GET", base).then(render).catch(() => { $("vd-loading").hidden = true; $("vd-error").hidden = false; });
  }

  if ($("vendors")) listPage();
  const page = $("vendor");
  if (page) vendorPage(page.dataset.vendor);
})();
