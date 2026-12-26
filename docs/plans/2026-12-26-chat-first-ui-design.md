# Chat-first UI (approved 2026-12-26)

Why: the app stays agent-first (agents use the graph and vendors); people need to read it easily and do more in chat.

Approaches: restyle only (leaves chat cramped); **chat-first redesign on the current htmx/plain-JS code, plus a
restyle of every page (chosen)**; React rewrite (build step, rewrite of browser tests, nothing needs it).

- Chat: wide centre column; chats titled from the first message; graph pane only when there is something to show;
  tool calls folded into one line; a live "what it is doing" line; Stop; starter suggestions from real gaps;
  phone keeps the composer on screen and slides the chat list out.
- The agent can propose adding a **catalog** connection (proposal kind `vendor`); accepting adds it. Never an
  arbitrary source.
- Plain language: names over ids, confidence in words, relative dates, raw JSON behind a fold.
- Menu: Chat, Apps, Graph, Connections, Loops; Board and Jobs under More.
- Unchanged: graph, tool and vendor APIs; every change still needs Accept.
