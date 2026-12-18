/* The small markdown subset agent replies use, built as DOM nodes (never innerHTML, so model text cannot inject
   markup): paragraphs, headings, bullet and numbered lists (nested by indent), tables, fenced code, **bold**,
   *italic*, `code` and [links](http...). Anything else stays plain text.
     renderMarkdown(parent, source, textFn)  textFn(parent, s) appends plain text (chat.js links /jobs/<id>). */
(function () {
  "use strict";

  function el(tag, cls) { const e = document.createElement(tag); if (cls) e.className = cls; return e; }
  const plain = (parent, s) => parent.append(document.createTextNode(s));
  const INLINE = /(`[^`\n]+`|\*\*[^*\n]+\*\*|__[^_\n]+__|\*[^*\s][^*\n]*\*|\[[^\]\n]+\]\([^)\s]+\))/;

  function inline(parent, s, textFn) {
    s.split(INLINE).forEach((part, i) => {
      if (!part) return;
      if (i % 2 === 0) return textFn(parent, part);
      if (part[0] === "`") { const c = el("code"); c.textContent = part.slice(1, -1); parent.append(c); }
      else if (part.startsWith("**") || part.startsWith("__")) inline(parent.appendChild(el("strong")), part.slice(2, -2), textFn);
      else if (part[0] === "*") inline(parent.appendChild(el("em")), part.slice(1, -1), textFn);
      else {
        const [, label, href] = part.match(/^\[(.*)\]\((.*)\)$/);
        if (!/^(https?:\/\/|\/)/.test(href)) return textFn(parent, part);  // no javascript: or other schemes
        const a = el("a"); a.href = href;
        if (/^https?:/.test(href)) { a.target = "_blank"; a.rel = "noopener noreferrer"; }
        inline(a, label, textFn); parent.append(a);
      }
    });
  }

  const cells = (line) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
  const isRule = (line) => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(line);
  const ITEM = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;

  function renderMarkdown(parent, source, textFn) {
    const txt = textFn || plain;
    const lines = String(source || "").replace(/\r\n?/g, "\n").split("\n");
    let i = 0;
    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim()) { i++; continue; }
      if (/^\s*```/.test(line)) {  // fenced code: everything up to the closing fence, verbatim
        const body = [];
        for (i++; i < lines.length && !/^\s*```/.test(lines[i]); i++) body.push(lines[i]);
        i++;
        const pre = el("pre"), code = el("code"); code.textContent = body.join("\n"); pre.append(code); parent.append(pre);
        continue;
      }
      const h = line.match(/^(#{1,6})\s+(.*)$/);
      if (h) { const e = el(h[1].length <= 2 ? "h3" : "h4"); inline(e, h[2], txt); parent.append(e); i++; continue; }
      if (line.includes("|") && i + 1 < lines.length && isRule(lines[i + 1])) {
        const wrap = el("div", "md-table"), table = el("table", "tbl"), thead = el("thead"), tbody = el("tbody"), hr = el("tr");
        cells(line).forEach((c) => inline(hr.appendChild(el("th")), c, txt));
        thead.append(hr);
        for (i += 2; i < lines.length && lines[i].includes("|") && lines[i].trim(); i++) {
          const tr = el("tr"); cells(lines[i]).forEach((c) => inline(tr.appendChild(el("td")), c, txt)); tbody.append(tr);
        }
        table.append(thead, tbody); wrap.append(table); parent.append(wrap);
        continue;
      }
      if (ITEM.test(line)) {  // a list; deeper indent opens a nested list inside the previous item
        const stack = [];
        for (; i < lines.length && ITEM.test(lines[i]); i++) {
          const [, indent, mark, body] = lines[i].match(ITEM);
          const depth = indent.replace(/\t/g, "  ").length, tag = /\d/.test(mark) ? "ol" : "ul";
          while (stack.length && depth < stack[stack.length - 1].depth) stack.pop();
          let top = stack[stack.length - 1];
          if (!top || depth > top.depth) {
            const list = el(tag);
            (top && top.list.lastElementChild ? top.list.lastElementChild : parent).append(list);
            top = {depth, list}; stack.push(top);
          }
          inline(top.list.appendChild(el("li")), body, txt);
        }
        continue;
      }
      const p = el("p");  // a paragraph: consecutive plain lines, line breaks kept
      for (let first = true; i < lines.length && lines[i].trim() && !ITEM.test(lines[i]) && !/^(#{1,6}\s|\s*```)/.test(lines[i])
           && !(lines[i].includes("|") && i + 1 < lines.length && isRule(lines[i + 1])); i++, first = false) {
        if (!first) p.append(el("br"));
        inline(p, lines[i], txt);
      }
      parent.append(p);
    }
    return parent;
  }

  window.renderMarkdown = renderMarkdown;
})();
