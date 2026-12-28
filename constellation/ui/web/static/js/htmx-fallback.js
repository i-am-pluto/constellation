/* Minimal stand-in used only if htmx.min.js fails to load. Pages work without it (links are plain). */
window.htmx = window.htmx || {version: "fallback", process: function () {}};
