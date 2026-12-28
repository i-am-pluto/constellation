import { test, type TestContext } from 'node:test';
import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { cpSync, existsSync, mkdirSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import type { ExtensionAPI } from '../src/omp/extension.ts';

// The built file, loaded as omp loads it.
const { default: constellation } = await import(new URL('../dist/omp.js', import.meta.url).href) as
  { default: (pi: ExtensionAPI) => void };
const ctx = fileURLToPath(new URL('./fixtures/ctx', import.meta.url));

type Tool = Parameters<ExtensionAPI['registerTool']>[0];
type Hook = Parameters<ExtensionAPI['on']>[1];

/** A fake host whose `exec` really spawns, in a temporary HOME. */
function host(t: TestContext, extra: NodeJS.ProcessEnv = {}, exec?: ExtensionAPI['exec']) {
  const root = mkdtempSync(join(tmpdir(), 'cstl-omp-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const env = { PATH: process.env.PATH, HOME: root, CSTL_CONTEXT: ctx, CSTL_DB: join(root, 'index.db'), ...extra };
  const tools = new Map<string, Tool>();
  let hook!: Hook;
  const text = { optional: () => text, describe: () => text };
  constellation({
    zod: { object: shape => shape, string: () => text },
    exec: exec ?? ((command, args, { cwd, signal, timeout }) => new Promise(done => {
      execFile(command, args, { cwd, signal, timeout, env }, (error, stdout, stderr) => done({
        stdout, stderr, killed: error?.killed, code: !error ? 0 : typeof error.code === 'number' ? error.code : 1,
      }));
    })),
    registerTool: tool => void tools.set(tool.name, tool),
    on: (_event, handler) => void (hook = handler),
  });
  return { root, tools, start: (reason = 'prompt', cwd = ctx) => hook({ reason }, { cwd }) };
}

test('tool answers', async t => {
  const { tools } = host(t);
  const result = await tools.get('app_links')!.execute('1', { app: 'orders', direction: 'in' }, undefined, undefined,
    { cwd: ctx });
  assert.match(result.content[0].text, /web-checkout/);
});

test('a failing tool throws what the CLI said', async t => {
  const { tools } = host(t);
  await assert.rejects(tools.get('app_links')!.execute('1', { app: 'orders', direction: 'up' }, undefined, undefined,
    { cwd: ctx }), /in, out, both/);
});

test('hint injected once, and never on revive', async t => {
  const { start } = host(t);
  assert.equal(await start('revive'), undefined);
  assert.match((await start())!.message.content, /knows 3 apps/);
  assert.equal(await start(), undefined);
});

test('missing node does not throw from before_agent_start', async t => {
  assert.equal(await host(t, { PATH: '/nonexistent' }).start(), undefined);
  assert.equal(await host(t, {}, () => Promise.reject(new Error('spawn node ENOENT'))).start(), undefined);
});

test('a hung core does not hold up the host', async t => {
  const start = Date.now();
  assert.equal(await host(t, {}, () => new Promise(() => {})).start(), undefined);
  assert.ok(Date.now() - start < 2000);
});

test('nothing is injected outside the workspace, and no index is made', async t => {
  const copy = mkdtempSync(join(tmpdir(), 'cstl-omp-ctx-'));
  t.after(() => rmSync(copy, { recursive: true, force: true }));
  const context = join(copy, 'ctx');
  cpSync(ctx, context, { recursive: true });
  mkdirSync(`${context}-old`);
  for (const cwd of [copy, `${context}-old`]) {
    const { root, start } = host(t, { CSTL_CONTEXT: context });
    assert.equal(await start('prompt', cwd), undefined, cwd);
    assert.equal(existsSync(join(root, 'index.db')), false);
  }
});
