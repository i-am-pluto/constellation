/** The omp adapter: the same tools, each one a run of the bundled CLI. */
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import { TOOLS } from '../core/tool-specs.ts';

// The parts of omp's ExtensionAPI used here; the package itself is not a dependency.
interface Text { optional(): Text; describe(description: string): Text }
interface ExecResult { stdout: string; stderr: string; code: number; killed?: boolean }
interface Context { cwd: string }
export interface ExtensionAPI {
  zod: { object(shape: Record<string, Text>): unknown; string(): Text };
  exec(command: string, args: string[], options: { cwd: string; signal?: AbortSignal; timeout?: number }):
    Promise<ExecResult>;
  registerTool(tool: {
    name: string; label: string; description: string; parameters: unknown;
    approval: 'read'; loadMode: 'essential';
    execute(id: string, params: Record<string, string>, signal: AbortSignal | undefined, onUpdate: unknown,
      ctx: Context): Promise<{ content: { type: 'text'; text: string }[] }>;
  }): void;
  on(event: 'before_agent_start', handler: (event: { reason?: string }, ctx: Context) => Promise<
    { message: { customType: string; content: string; display: boolean; attribution: 'agent' } } | undefined>): void;
}

const HINT_TIMEOUT_MS = 1500;

export default function constellation(pi: ExtensionAPI): void {
  const cli = fileURLToPath(new URL('./cli.js', import.meta.url));

  for (const { name, description, params } of TOOLS) {
    pi.registerTool({
      name,
      label: name,
      description,
      parameters: pi.zod.object(Object.fromEntries(Object.entries(params).map(([key, p]) => {
        const text = pi.zod.string().describe(p.description);
        return [key, p.required ? text : text.optional()];
      }))),
      approval: 'read',
      loadMode: 'essential',
      async execute(_id, args, signal, _onUpdate, ctx) {
        const { stdout, stderr, code, killed } = await pi.exec('node',
          [cli, 'tool', name, '--args', JSON.stringify(args), '--cwd', ctx.cwd], { cwd: ctx.cwd, signal });
        if (code !== 0 || killed) throw new Error(stderr.trim() || `cstl tool ${name} failed (${code})`);
        return { content: [{ type: 'text', text: stdout }] };
      },
    });
  }

  let asked = false;
  pi.on('before_agent_start', async ({ reason }, ctx) => {
    if (asked || reason === 'revive') return;
    asked = true;
    const answered = new AbortController();
    try {
      const run = pi.exec('node', [cli, 'hint'], { cwd: ctx.cwd, timeout: HINT_TIMEOUT_MS });
      // The host waits for this handler, so it gives up even if the process cannot be stopped.
      const result = await Promise.race([run, delay(HINT_TIMEOUT_MS, undefined, { signal: answered.signal })]);
      const content = result && result.code === 0 && !result.killed ? result.stdout.trim() : '';
      if (content) return { message: { customType: 'constellation-hint', content, display: false, attribution: 'agent' } };
    } catch {
      // no node, or no CLI: say nothing
    } finally {
      answered.abort();
    }
  });
}
