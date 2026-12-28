// Chat page DOM builders. Loaded first: it creates the namespace the chat page's files share.
(function () {
  "use strict";
  const chat = window.ChatPage = {};

  chat.$ = (id) => document.getElementById(id);

  chat.el = function (tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  };

  chat.btn = function (label, cls, fn) {
    const b = chat.el("button", "btn " + (cls || ""), label);
    b.type = "button";
    b.onclick = fn;
    return b;
  };

  chat.link = function (label, href, onClick) {
    const a = chat.el("a", "", label);
    a.href = href;
    if (onClick) a.onclick = (e) => { e.preventDefault(); onClick(); };
    return a;
  };
})();
