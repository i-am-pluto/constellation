import { test, type TestContext } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { cpSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseApp } from '../src/context/parse-app.ts';
import { connectCbm, type Exec } from '../src/graph/cbm-process.ts';
import { parseCrossLinks, type RawLink } from '../src/graph/cbm-protocol.ts';
import { indexGraph } from '../src/graph/index-graph.ts';
import { projectName } from '../src/graph/project-names.ts';
import { toGraphLinks } from '../src/graph/to-graph-links.ts';
import { appLinks } from '../src/queries/app-links.ts';
import { openContextIndex } from '../src/store/context-index.ts';
import { reindexIfStale } from '../src/store/reindex.ts';

const fixtures = fileURLToPath(new URL('./fixtures', import.meta.url));
const recording = (name: string) => readFileSync(join(fixtures, 'cbm', name), 'utf8');

function setup(t: TestContext) {
  const root = mkdtempSync(join(tmpdir(), 'cstl-cbm-'));
  cpSync(join(fixtures, 'shop'), root, { recursive: true });
  const dir = join(root, 'ctx');
  const env = { PATH: process.env.PATH, HOME: root, CSTL_DB: join(root, 'db/index.db') };
  const core = openContextIndex(dir, env);
  t.after(() => {
    core.db.close();
    rmSync(root, { recursive: true, force: true });
  });
  reindexIfStale(core);
  return { root, dir, core, env };
}

/** Replays the recorded outputs under this context's project names. `broken` makes one repo's indexing fail. */
function replay(dir: string, broken?: string) {
  const calls: string[][] = [];
  const prefix = projectName(dir, '');
  const exec: Exec = async args => {
    calls.push(args);
    const flag = (name: string) => args[args.indexOf(name) + 1];
    const [kind, project] = args[1] === 'query_graph' ? ['query', flag('--project')]
      : [flag('--mode') === 'fast' ? 'index' : 'cross', flag('--name')];
    const repo = project.slice(prefix.length);
    if (repo === broken) throw new Error('codebase-memory-mcp failed (1): boom');
    return recording(`${kind}-${repo}.json`).replaceAll('cstl-rec00000-', prefix);
  };
  return { exec, calls };
}

const incoming = (core: Parameters<typeof appLinks>[0]) => {
  const answer = appLinks(core, 'orders', 'in');
  assert.ok(answer.found);
  return answer.links.map(l => [l.from, l.type, l.origin, l.evidence.map(e => `${e.repo}/${e.path}:${e.line}`)]);
};

test('parses recorded cross link', () => {
  const raw = ['orders', 'web-checkout'].flatMap(r => parseCrossLinks(recording(`query-${r}.json`)));
  assert.deepEqual(raw, [{
    relation: 'CROSS_HTTP_CALLS', fromProject: 'cstl-rec00000-web-checkout', fromPath: 'app.py', fromLine: 4,
    toProject: 'cstl-rec00000-orders', toPath: 'app.py', route: 'POST http://orders:8000/orders',
  }]);
});

test('unreadable or partial query output is an error, not an empty answer', () => {
  for (const out of ['', 'segfault', '{"error":"x"}', '{"rows":[["a"]]}', '{"rows":[],"has_more":true}']) {
    assert.throws(() => parseCrossLinks(out), /codebase-memory-mcp/, out);
  }
});

test('recorded index replays into a graph link', async t => {
  const { dir, core } = setup(t);
  const { exec, calls } = replay(dir);
  assert.deepEqual(await indexGraph(core, exec), { indexed: ['orders', 'web-checkout'], failed: [], links: 1 });
  assert.deepEqual(incoming(core), [['web-checkout', 'calls', 'graph', ['web-checkout/app.py:4']]]);
  assert.ok(calls.length > 0);
  assert.ok(!calls.some(args => args.includes('install')), 'never calls install');
  assert.ok(!calls.some(args => args.includes('*')), 'links only against this workspace');
});

test('monorepo mapping', t => {
  const { dir } = setup(t);
  const app = (name: string, path?: string) => parseApp(`${name}.md`,
    `---\nname: ${name}\nrepo: mono\n${path === undefined ? '' : `path: ${path}\n`}---\n`);
  const apps = [app('root', '.'), app('web', './services/web/'), app('admin', 'services/web/admin')];
  const project = projectName(dir, 'mono');
  const raw = (fromPath: string, toPath: string): RawLink =>
    ({ relation: 'CROSS_ASYNC_CALLS', fromProject: project, fromPath, toProject: project, toPath, route: 'q' });
  assert.deepEqual(
    toGraphLinks([
      raw('services/web/admin/a.py', 'services/web/b.py'),
      raw('services/webhooks/a.py', 'services/web/b.py'),
      raw('services/web/a.py', 'services/web/b.py'), // self link
      { ...raw('a.py', 'b.py'), fromProject: 'cstl-ffffffff-other' },
    ], dir, apps).map(l => [l.src, l.dst, l.type]),
    [['admin', 'web', 'async_calls'], ['root', 'web', 'async_calls']],
  );
  // No path matches and there are several apps: the repo key stands in.
  assert.equal(toGraphLinks([raw('x.py', 'services/web/b.py')], dir, apps.slice(1))[0].src, 'mono');
});

test('one repo fails', async t => {
  const { dir, core } = setup(t);
  await indexGraph(core, replay(dir).exec);
  const result = await indexGraph(core, replay(dir, 'orders').exec);
  assert.deepEqual(result.indexed, ['web-checkout']);
  assert.deepEqual(result.failed.map(f => f.repo), ['orders']);
  assert.equal(result.links, 1);
  assert.equal(incoming(core).length, 1);
});

test('a failed first run leaves the graph marked as never indexed', async t => {
  const { dir, core } = setup(t);
  assert.equal((await indexGraph(core, replay(dir, 'orders').exec)).links, 0);
  const answer = appLinks(core, 'orders', 'in');
  assert.ok(answer.found && answer.notes.includes('code graph never indexed; run cstl graph index'));
});

test('missing path', async t => {
  const { dir, core } = setup(t);
  writeFileSync(join(dir, 'workspace.yml'), 'repos:\n  orders: {}\n  web-checkout: { path: ../web-checkout }\n');
  const result = await indexGraph(core, replay(dir).exec);
  assert.deepEqual(result.failed, [{ repo: 'orders', error: 'no path for repo orders' }]);
  assert.deepEqual(result.indexed, ['web-checkout']);
});

test('a corrupt workspace.yml keeps the previous links', async t => {
  const { dir, core } = setup(t);
  await indexGraph(core, replay(dir).exec);
  writeFileSync(join(dir, 'workspace.yml'), 'repos: [\n');
  await assert.rejects(indexGraph(core, replay(dir).exec), /workspace\.yml/);
  assert.equal(incoming(core).length, 1);
});

test('binary problems are clear and redacted', async t => {
  const { root } = setup(t);
  let n = 0;
  const binary = (body: string) => {
    const file = join(root, `cbm-${n++}`);
    writeFileSync(file, `#!/bin/sh\n${body}\n`, { mode: 0o755 });
    return { PATH: process.env.PATH, CSTL_CBM_BIN: file };
  };
  const ok = 'if [ "$1" = --version ]; then echo "codebase-memory-mcp 0.13.0"; exit 0; fi\n';

  await assert.rejects(connectCbm({ PATH: root }), /CSTL_CBM_BIN/);
  await assert.rejects(connectCbm({ CSTL_CBM_BIN: join(root, 'absent') }), /CSTL_CBM_BIN/);
  await assert.rejects(connectCbm(binary('echo "codebase-memory-mcp 0.12.0"')), /0\.12\.0.*0\.13\.0/);
  await assert.rejects(connectCbm(binary('echo nonsense')), /0\.13\.0/);

  const crashing = await connectCbm(binary(`${ok}echo "password=hunter2 ghp_abcdefghijklmnopqrstuvwx" >&2; exit 3`));
  await assert.rejects(crashing(['cli']), (e: Error) =>
    /failed \(3\)/.test(e.message) && !/hunter2|ghp_/.test(e.message));
  const hung = await connectCbm(binary(`${ok}exec sleep 30`), 500);
  await assert.rejects(hung(['cli']), /did not finish/);
});

test('garbage from the binary keeps the previous links', async t => {
  const { dir, core } = setup(t);
  await indexGraph(core, replay(dir).exec);
  const result = await indexGraph(core, async () => 'not json');
  assert.equal(result.failed.length, 2);
  assert.equal(incoming(core).length, 1);
});

test('CLI reports status without a binary', t => {
  const { dir, env } = setup(t);
  const cli = fileURLToPath(new URL('../src/cli.ts', import.meta.url));
  const run = (...args: string[]) => spawnSync(process.execPath, [cli, ...args, '--context', dir],
    { env: { ...env, CSTL_CBM_BIN: join(dir, 'absent') }, encoding: 'utf8' });
  const status = run('graph', 'status');
  assert.equal(status.status, 0);
  assert.deepEqual([JSON.parse(status.stdout).version, JSON.parse(status.stdout).links], [null, 0]);
  const index = run('graph', 'index');
  assert.equal(index.status, 1);
  assert.match(index.stderr, /CSTL_CBM_BIN/);
});

test('a crashing, hung or garbage-printing binary keeps the previous links', async t => {
  const { root, dir, core, env } = setup(t);
  await indexGraph(core, replay(dir).exec);
  const binary = (name: string, body: string) => {
    const file = join(root, name);
    writeFileSync(file, `#!/bin/sh\nif [ "$1" = --version ]; then echo "codebase-memory-mcp 0.13.0"; exit 0; fi\n${body}\n`,
      { mode: 0o755 });
    return file;
  };
  const crash = binary('crash', 'echo "token=hunter22abc" >&2; kill -SEGV $$');
  const garbage = binary('garbage', 'echo "<html>token=hunter22abc"');

  const hung = await indexGraph(core, await connectCbm({ PATH: process.env.PATH, CSTL_CBM_BIN: binary('hung', 'exec sleep 30') }, 300));
  assert.deepEqual([hung.failed.length, hung.links], [2, 1]);

  const cli = fileURLToPath(new URL('../src/cli.ts', import.meta.url));
  for (const bin of [crash, garbage]) {
    const run = (...args: string[]) => spawnSync(process.execPath, [cli, ...args, '--context', dir],
      { env: { ...env, CSTL_CBM_BIN: bin }, encoding: 'utf8' });
    const indexed = run('graph', 'index');
    assert.equal(indexed.status, 1);
    assert.equal(JSON.parse(indexed.stdout).failed.length, 2);
    assert.doesNotMatch(indexed.stdout + indexed.stderr, /hunter22/);
    const callers = JSON.parse(run('links', 'orders', '--direction', 'in').stdout).links;
    assert.deepEqual(callers.map((l: { from: string }) => l.from), ['web-checkout']);
  }
});

test('a repo key that is a path is refused before the binary sees it as a repo', async t => {
  const { dir, core } = setup(t);
  writeFileSync(join(dir, 'workspace.yml'),
    'repos:\n  ../../evil: { path: ../orders }\n  web-checkout: { path: ../web-checkout }\n');
  const { exec, calls } = replay(dir);
  const result = await indexGraph(core, exec);
  assert.equal(result.failed[0].repo, '../../evil');
  assert.ok(!calls.some(args => args.includes('--name') && args[args.indexOf('--name') + 1].includes('evil')));
  assert.equal(result.links, 0);
});

test('a broken app file keeps the previous links instead of storing them under the repo key', async t => {
  const { dir, core } = setup(t);
  await indexGraph(core, replay(dir).exec);
  writeFileSync(join(dir, 'apps/orders.md'), '---\nname: [broken\n---\n');
  await assert.rejects(indexGraph(core, replay(dir).exec), /apps\/orders\.md/);
  writeFileSync(join(dir, 'apps/orders.md'), '---\nname: orders\nrepo: orders\n---\n');
  reindexIfStale(core);
  assert.deepEqual(incoming(core).map(l => l[0]), ['web-checkout']);
});

test('a shared index does not answer one context with the graph of another', async t => {
  const { root, dir, core, env } = setup(t);
  await indexGraph(core, replay(dir).exec);
  cpSync(dir, join(root, 'other'), { recursive: true });
  const other = openContextIndex(join(root, 'other'), env);
  t.after(() => other.db.close());
  reindexIfStale(other);
  const answer = appLinks(other, 'orders', 'in');
  assert.ok(answer.found && answer.notes.includes('code graph never indexed; run cstl graph index'));
  assert.ok(answer.links.every(l => l.origin === 'file'));
});
