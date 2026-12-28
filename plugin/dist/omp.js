// src/omp/extension.ts
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";

// src/core/tool-specs.ts
var app = { description: "App name or alias", required: true };
var TOOLS = [
  { name: "list_apps", description: "List the team's apps with owners.", params: {} },
  { name: "get_app", description: "Owners, docs, links, connections and facts of one app.", params: { app } },
  {
    name: "app_links",
    description: 'What calls an app (`in`) and what it calls or depends on (`out`), with evidence. Use for "what calls X?".',
    params: { app, direction: { description: "in, out or both (default both)" } }
  },
  {
    name: "search_context",
    description: "Search apps, decisions and tasks.",
    params: { query: { description: "Words to search for", required: true } }
  }
];

// src/omp/extension.ts
var HINT_TIMEOUT_MS = 1500;
function constellation(pi) {
  const cli = fileURLToPath(new URL("./cli.js", import.meta.url));
  for (const { name, description, params } of TOOLS) {
    pi.registerTool({
      name,
      label: name,
      description,
      parameters: pi.zod.object(Object.fromEntries(Object.entries(params).map(([key, p]) => {
        const text = pi.zod.string().describe(p.description);
        return [key, p.required ? text : text.optional()];
      }))),
      approval: "read",
      loadMode: "essential",
      async execute(_id, args, signal, _onUpdate, ctx) {
        const { stdout, stderr, code, killed } = await pi.exec(
          "node",
          [cli, "tool", name, "--args", JSON.stringify(args), "--cwd", ctx.cwd],
          { cwd: ctx.cwd, signal }
        );
        if (code !== 0 || killed) throw new Error(stderr.trim() || `cstl tool ${name} failed (${code})`);
        return { content: [{ type: "text", text: stdout }] };
      }
    });
  }
  let asked = false;
  pi.on("before_agent_start", async ({ reason }, ctx) => {
    if (asked || reason === "revive") return;
    asked = true;
    const answered = new AbortController();
    try {
      const run = pi.exec("node", [cli, "hint"], { cwd: ctx.cwd, timeout: HINT_TIMEOUT_MS });
      const result = await Promise.race([run, delay(HINT_TIMEOUT_MS, void 0, { signal: answered.signal })]);
      const content = result && result.code === 0 && !result.killed ? result.stdout.trim() : "";
      if (content) return { message: { customType: "constellation-hint", content, display: false, attribution: "agent" } };
    } catch {
    } finally {
      answered.abort();
    }
  });
}
export {
  constellation as default
};
