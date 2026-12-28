import { test, type TestContext } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync, spawn, spawnSync } from 'node:child_process';
import { copyFileSync, cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createInterface } from 'node:readline';
import { DatabaseSync } from 'node:sqlite';
import { fileURLToPath } from 'node:url';

const plugin = fileURLToPath(new URL('..', import.meta.url));
const cli = join(plugin, 'dist/cli.js');
const ctx = join(plugin, 'test/fixtures/ctx');

/** A temporary root with copies of the context and its repos, and an environment that stays inside it. */
function setup(t: TestContext) {
  const root = mkdtempSync(join(tmpdir(), 'cstl-mcp-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const context = join(root, 'ctx');
  cpSync(ctx, context, { recursive: true });
  for (const dir of ['orders/src', 'orders-old', 'elsewhere']) mkdirSync(join(root, dir), { recursive: true });
  const env = { PATH: process.env.PATH, HOME: root, CSTL_DB: join(root, 'index.db') };
  const run = (args: string[], cwd: string, extra: NodeJS.ProcessEnv = { CSTL_CONTEXT: context }) =>
    spawnSync(process.execPath, [cli, ...args], { cwd, env: { ...env, ...extra }, encoding: 'utf8', timeout: 10_000 });
  return { root, context, env, run };
}

async function server(t: TestContext, env: NodeJS.ProcessEnv, cwd: string) {
  const child = spawn(process.execPath, [cli, 'mcp'], { cwd, env, stdio: ['pipe', 'pipe', 'inherit'] });
  t.after(() => child.kill());
  const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]();
  let id = 0;
  const send = (message: object) => child.stdin.write(`${JSON.stringify({ jsonrpc: '2.0', ...message })}\n`);
  const request = async (method: string, params: object = {}) => {
    send({ id: ++id, method, params });
    // Every line must be protocol.
    const { value } = await lines.next();
    const reply = JSON.parse(value!);
    assert.equal(reply.id, id);
    return reply.result;
  };
  await request('initialize', { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 't', version: '1' } });
  send({ method: 'notifications/initialized' });
  return request;
}

test('lists four tools', async t => {
  const { root, env, context } = setup(t);
  const request = await server(t, { ...env, CSTL_CONTEXT: context }, root);
  const { tools } = await request('tools/list');
  assert.deepEqual(tools.map((x: { name: string }) => x.name), ['list_apps', 'get_app', 'app_links', 'search_context']);
});

test('app_links in orders names the caller', async t => {
  const { root, env, context } = setup(t);
  const request = await server(t, { ...env, CSTL_CONTEXT: context }, root);
  const result = await request('tools/call', { name: 'app_links', arguments: { app: 'orders', direction: 'in' } });
  assert.match(result.content[0].text, /web-checkout/);
  const bad = await request('tools/call', { name: 'app_links', arguments: { app: 'orders', direction: 'up' } });
  assert.equal(bad.isError, true);
  assert.match(bad.content[0].text, /in, out, both/);
});

test('no context says how to make one and the server stays up', async t => {
  const { root, env } = setup(t);
  const request = await server(t, env, join(root, 'elsewhere'));
  const result = await request('tools/call', { name: 'list_apps', arguments: {} });
  assert.match(result.content[0].text, /cstl init/);
  assert.equal((await request('tools/list')).tools.length, 4);
});

test('hint silent without context', t => {
  const { root, run } = setup(t);
  const out = run(['hint'], join(root, 'elsewhere'), {});
  assert.deepEqual([out.status, out.stdout, out.stderr], [0, '', '']);
  assert.equal(existsSync(join(root, 'index.db')), false);
});

test('hint silent outside known repos', t => {
  const { root, run } = setup(t);
  for (const dir of ['elsewhere', 'orders-old']) {
    const out = run(['hint'], join(root, dir));
    assert.deepEqual([out.status, out.stdout, out.stderr], [0, '', '']);
  }
  assert.equal(existsSync(join(root, 'index.db')), false);
});

test('hint names the app of a known repo', t => {
  const { root, context, run } = setup(t);
  assert.equal(run(['hint'], join(root, 'orders/src')).stdout,
    'Constellation knows 3 apps (orders, payments, web-checkout). For who-calls-what, owners and logs use its tools.'
    + ' This directory is orders.\n');
  const inContext = run(['hint'], context).stdout;
  assert.match(inContext, /knows 3 apps/);
  assert.doesNotMatch(inContext, /This directory/);
});

test('hint returns in time whatever is broken', t => {
  const { root, context, env, run } = setup(t);
  const repo = join(root, 'orders');
  const timed = () => {
    const start = Date.now();
    const out = run(['hint'], repo);
    assert.ok(Date.now() - start < 2000);
    assert.equal(out.status, 0);
    return out.stdout;
  };
  writeFileSync(env.CSTL_DB, 'not a database'.repeat(100));
  assert.match(timed(), /This directory is orders/);

  rmSync(env.CSTL_DB);
  const db = new DatabaseSync(env.CSTL_DB);
  t.after(() => db.close());
  db.exec('BEGIN EXCLUSIVE');
  assert.match(timed(), /This directory is orders/);

  writeFileSync(join(context, 'workspace.yml'), 'repos: [\n');
  assert.equal(timed(), '');
});

test('a tool on a corrupt or locked index fails fast and names it', t => {
  const { root, env, run } = setup(t);
  const call = () => {
    const start = Date.now();
    const out = run(['tool', 'list_apps'], root);
    assert.ok(Date.now() - start < 2000);
    assert.equal(out.status, 1);
    assert.ok(out.stderr.includes(env.CSTL_DB), out.stderr);
  };
  writeFileSync(env.CSTL_DB, 'not a database'.repeat(100));
  call();
  rmSync(env.CSTL_DB);
  const db = new DatabaseSync(env.CSTL_DB);
  t.after(() => db.close());
  db.exec('BEGIN EXCLUSIVE');
  call();
});

test('dist matches source', t => {
  const { root } = setup(t);
  execFileSync(process.execPath, [join(plugin, 'build.mjs'), join(root, 'built')]);
  for (const file of readdirSync(join(root, 'built'))) {
    assert.ok(readFileSync(join(root, 'built', file)).equals(readFileSync(join(plugin, 'dist', file))),
      `dist/${file} is stale: run npm run build`);
  }
});

test('bundle is self-contained', t => {
  const { root, env, context } = setup(t);
  copyFileSync(cli, join(root, 'elsewhere/cli.js'));
  const out = execFileSync(process.execPath, [join(root, 'elsewhere/cli.js'), 'tool', 'list_apps'],
    { cwd: root, env: { ...env, CSTL_CONTEXT: context }, encoding: 'utf8' });
  assert.match(out, /web-checkout/);
});

test('a writer holding the index does not hang a tool, and only a stale index fails', t => {
  const { root, context, env, run } = setup(t);
  const call = () => {
    const start = Date.now();
    const out = run(['tool', 'list_apps'], root);
    assert.ok(Date.now() - start < 2000);
    return out;
  };
  assert.equal(call().status, 0);
  const db = new DatabaseSync(env.CSTL_DB);
  t.after(() => db.close());
  db.exec('BEGIN IMMEDIATE');
  assert.equal(call().status, 0, 'an up to date index still answers');
  writeFileSync(join(context, 'apps/new.md'), '---\nname: new\n---\n');
  const stale = call();
  assert.equal(stale.status, 1);
  assert.ok(stale.stderr.includes(env.CSTL_DB), stale.stderr);
});

test('the server survives a corrupt index and answers despite a bad workspace.yml', async t => {
  const { root, env, context } = setup(t);
  const request = await server(t, { ...env, CSTL_CONTEXT: context }, root);
  writeFileSync(env.CSTL_DB, 'not a database'.repeat(100));
  const corrupt = await request('tools/call', { name: 'list_apps', arguments: {} });
  assert.equal(corrupt.isError, true);
  assert.ok(corrupt.content[0].text.includes(env.CSTL_DB));

  rmSync(env.CSTL_DB);
  writeFileSync(join(context, 'workspace.yml'), 'repos: [\n');
  const answer = JSON.parse((await request('tools/call', { name: 'list_apps', arguments: {} })).content[0].text);
  assert.equal(answer.apps.length, 3);
  assert.ok(answer.notes.includes('1 files have errors; run cstl check'));
});

test('a traversal name is just an unknown app', t => {
  const { root, run } = setup(t);
  writeFileSync(join(root, 'secret.md'), '---\nname: secret\ndescription: outside-the-context\n---\n');
  for (const app of ['../secret', '../../secret', join(root, 'secret'), 'orders/../orders', '__proto__']) {
    for (const tool of ['get_app', 'app_links']) {
      const out = run(['tool', tool, '--args', JSON.stringify({ app })], root);
      assert.equal(out.status, 0, out.stderr);
      assert.equal(JSON.parse(out.stdout).found, false, app);
      assert.doesNotMatch(out.stdout, /outside-the-context/);
    }
  }
});

test('the SessionStart hook command stays quiet outside the workspace and never fails', t => {
  const { root, context, env } = setup(t);
  const { hooks } = JSON.parse(readFileSync(join(plugin, 'hooks/hooks.json'), 'utf8'));
  const [{ command, timeout }] = hooks.SessionStart[0].hooks;
  // A plugin root with a space, as a user's directory may have.
  const installed = join(root, 'plug in');
  mkdirSync(join(installed, 'dist'), { recursive: true });
  copyFileSync(cli, join(installed, 'dist/cli.js'));
  const run = (cwd: string, extra: NodeJS.ProcessEnv = { CSTL_CONTEXT: context }) => {
    const start = Date.now();
    const out = spawnSync('sh', ['-c', command],
      { cwd, env: { ...env, CLAUDE_PLUGIN_ROOT: installed, ...extra }, encoding: 'utf8', input: '{}' });
    assert.ok(Date.now() - start < timeout * 1000);
    assert.equal(out.status, 0, out.stderr);
    return out.stdout + out.stderr;
  };
  mkdirSync(join(root, 'ctx-old'));
  for (const dir of ['elsewhere', 'orders-old', 'ctx-old']) assert.equal(run(join(root, dir)), '', dir);
  mkdirSync(join(root, '.config/cstl'), { recursive: true });
  writeFileSync(join(root, '.config/cstl/config.json'), '{ broken');
  assert.equal(run(join(root, 'elsewhere'), {}), '');
  assert.equal(existsSync(join(root, 'index.db')), false);
  assert.match(run(join(root, 'orders')), /This directory is orders/);
});

test('hint follows real paths, and ~ in a repo path', t => {
  const { root, context, run } = setup(t);
  writeFileSync(join(context, 'workspace.yml'), 'repos:\n  orders: { path: "~/orders" }\n');
  symlinkSync(join(root, 'elsewhere'), join(root, 'orders/out'));
  symlinkSync(join(root, 'orders/src'), join(root, 'in'));
  assert.equal(run(['hint'], join(root, 'orders/out')).stdout, '');
  assert.match(run(['hint'], join(root, 'in')).stdout, /This directory is orders/);
});
