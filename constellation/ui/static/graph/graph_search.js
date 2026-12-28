// Graph view search box: matching nodes, one click focuses a hit.
(function (parts) {
  "use strict";
  const {el, button, api} = parts;

  parts.bindSearch = function (view) {
    let searchTimer = null;
    view.search.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => runSearch(view), 200);
    });
  };

  async function runSearch(view) {
    const q = view.search.value.trim();
    view.results.textContent = "";
    view.results.hidden = !q;
    if (!q) return;
    let found;
    try { found = await api.search(q); }
    catch (e) { view.results.append(el("li", "muted", "Search failed: " + e.message)); return; }
    if (!found.length) view.results.append(el("li", "muted", "No match"));
    for (const hit of found) view.results.append(searchHit(view, hit));
  }

  function searchHit(view, hit) {
    const li = el("li");
    const b = button(hit.name, "gv-hit", () => { view.results.hidden = true; parts.focus(view, hit.id); });
    li.append(b, el("span", "muted mono", " " + hit.id));
    return li;
  }
})(window.GraphParts);
