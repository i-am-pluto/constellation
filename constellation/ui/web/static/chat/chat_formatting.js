// Chat page text: ids shown as names, relative times, and replies rendered with /jobs/<id> links.
(function (chat) {
  "use strict";

  chat.text = function (parent, s) {  // plain text, with /jobs/<id> turned into a link
    String(s || "").split(/(\/jobs\/[\w-]+)/).forEach((part, i) => {
      if (i % 2) parent.append(chat.link(part, part));
      else if (part) parent.append(document.createTextNode(part));
    });
    return parent;
  };

  chat.markdown = function (parent, s) {  // an agent reply: markdown (markdown.js), with the same /jobs/<id> links
    return window.renderMarkdown ? window.renderMarkdown(parent, s, chat.text) : chat.text(parent, s);
  };

  chat.label = function (id) {  // "application:pay" -> "pay"; an edge "logs_in:application:a>connector:b" -> "a → b"
    const s = String(id || "");
    if (s.includes(">")) return s.split(">").map(chat.label).join(" → ");
    return s.slice(s.lastIndexOf(":") + 1) || s;
  };

  chat.words = (s) => String(s || "").replace(/_/g, " ");

  chat.ago = function (iso) {
    const s = (Date.now() - Date.parse(iso)) / 1000;
    if (!(s >= 0)) return "";
    if (s < 3600) return s < 90 ? "just now" : Math.floor(s / 60) + " min ago";
    if (s < 86400) return Math.floor(s / 3600) + " h ago";
    return Math.floor(s / 86400) + " d ago";
  };
})(window.ChatPage);
