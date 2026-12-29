import { test, type TestContext } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { appendFileSync, cpSync, mkdirSync, mkdtempSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { fileURLToPath } from 'node:url';

const project = fileURLToPath(new URL('..', import.meta.url));
const cli = join(project, 'src/cli.ts');

/** A temporary root with a copy of the context, and an environment that stays inside it. */
function setup(t: TestContext) {
  const root = mkdtempSync(join(tmpdir(), 'cstl-cli-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const context = join(root, 'ctx');
  cpSync(join(project, 'test/fixtures/ctx'), context, { recursive: true });
  const env = { PATH: process.env.PATH, HOME: root, CSTL_DB: join(root, 'index.db'), CSTL_CONTEXT: context };
  const run = (...args: string[]) =>
    spawnSync(process.execPath, [cli, ...args], { cwd: root, env, encoding: 'utf8', timeout: 20_000 });
  return { root, context, env, run };
}

test('help succeeds and an unknown command fails with the same text', t => {
  const { run } = setup(t);
  for (const args of [[], ['help'], ['--help'], ['links', '-h']]) {
    const out = run(...args);
    assert.equal(out.status, 0, out.stderr);
    assert.match(out.stdout, /usage: cstl/);
  }
  assert.equal(run('help', 'graph', 'index').stdout.split('\n')[0], 'usage: cstl graph index [repo...]');
});

test('a usage mistake says what is wrong and prints nothing on stdout', t => {
  const { run } = setup(t);
  const mistakes: [string[], RegExp][] = [
    [['link', 'orders'], /unknown command "link".*links/],
    [['graph'], /unknown command "graph".*graph index/],
    [['app'], /usage: cstl app <name>/],
    [['apps', 'orders'], /usage: cstl apps/],
    [['apps', '--direction', 'in'], /does not take --direction/],
    [['links', 'orders', '--direction', 'up'], /in, out, both/],
    [['export-legacy'], /--out/],
  ];
  for (const [args, message] of mistakes) {
    const out = run(...args);
    assert.deepEqual([out.status, out.stdout], [1, ''], args.join(' '));
    assert.match(out.stderr, message);
  }
});

test('here names the app of the current directory, and null outside known repos', t => {
  const { root, context, env } = setup(t);
  for (const dir of ['orders/src', 'orders-old']) mkdirSync(join(root, dir), { recursive: true });
  writeFileSync(join(context, 'workspace.yml'), 'repos:\n  orders: { path: "~/orders" }\n');
  symlinkSync(join(root, 'orders/src'), join(root, 'link'));
  const here = (dir: string) => {
    const out = spawnSync(process.execPath, [cli, 'here'], { cwd: join(root, dir), env, encoding: 'utf8' });
    const { app, repo } = JSON.parse(out.stdout);
    return [app, repo];
  };
  assert.deepEqual(here('orders/src'), ['orders', 'orders']);
  assert.deepEqual(here('link'), ['orders', 'orders']);
  assert.deepEqual(here('orders-old'), [null, null]);
});

test('links cite evidence with the directory of its repo', t => {
  const { context, run } = setup(t);
  writeFileSync(join(context, 'workspace.yml'), 'repos:\n  orders: { path: code/orders }\n');
  writeFileSync(join(context, 'apps/cited.md'),
    '---\nname: cited\nlinks:\n  - { to: orders, evidence: [{ repo: orders, path: app.py, line: 1 }] }\n---\n');
  const out = run('links', 'cited');
  assert.equal(out.stdout.trim().split('\n').length, 1, 'compact');
  assert.deepEqual(JSON.parse(out.stdout).repos, { orders: join(context, 'code/orders') });
});

test('how prints the match, its skill paths and the repos it cites', t => {
  const { context, run } = setup(t);
  const out = run('how', 'orders', 'payments');
  assert.equal(out.status, 0, out.stderr);
  const answer = JSON.parse(out.stdout);
  assert.equal(answer.matches[0].skills[0].path, join(context, 'skills/charges-client/SKILL.md'));
  assert.deepEqual(Object.keys(answer.repos), ['orders']);
});

test('a traversal name is just an unknown app', t => {
  const { root, run } = setup(t);
  writeFileSync(join(root, 'secret.md'), '---\nname: secret\ndescription: outside-the-context\n---\n');
  for (const app of ['../secret', '../../secret', join(root, 'secret'), 'orders/../orders', '__proto__']) {
    for (const command of ['app', 'links']) {
      const out = run(command, app);
      assert.equal(out.status, 0, out.stderr);
      assert.equal(JSON.parse(out.stdout).found, false, app);
      assert.doesNotMatch(out.stdout, /outside-the-context/);
    }
  }
});

test('a corrupt index is named in the error', t => {
  const { env, run } = setup(t);
  writeFileSync(env.CSTL_DB, 'not a database'.repeat(100));
  const out = run('apps');
  assert.equal(out.status, 1);
  assert.ok(out.stderr.includes(env.CSTL_DB), out.stderr);
});

test('a writer holding the index only fails a question that needs a reindex', t => {
  const { context, env, run } = setup(t);
  assert.equal(run('apps').status, 0);
  const db = new DatabaseSync(env.CSTL_DB);
  t.after(() => db.close());
  db.exec('BEGIN IMMEDIATE');
  assert.equal(run('apps').status, 0, 'an up to date index still answers');
  writeFileSync(join(context, 'apps/new.md'), '---\nname: new\n---\n');
  const stale = run('apps');
  assert.equal(stale.status, 1);
  assert.ok(stale.stderr.includes(env.CSTL_DB), stale.stderr);
});

test('the built command is self-contained', t => {
  const { root, env } = setup(t);
  execFileSync(process.execPath, [join(project, 'build.mjs'), join(root, 'built')]);
  const out = execFileSync(join(root, 'built/cli.js'), ['apps'], { cwd: root, env, encoding: 'utf8' });
  assert.match(out, /web-checkout/);
});

test('check names listed skills that have no file', t => {
  const { context, run } = setup(t);
  appendFileSync(join(context, 'workspace.yml'),
    'connectors:\n  opensearch:\n    skills: [{ do: query, skill: opensearch-basics, when: any query }]\n');
  const names = ['charges-client', 'trace-checkout', 'opensearch-errors', 'opensearch-basics'];
  rmSync(join(context, 'skills'), { recursive: true });
  const before = run('check');
  assert.equal(before.status, 1);
  for (const name of names) assert.match(before.stdout, new RegExp(`skills/${name}/SKILL.md`));
  for (const name of names) {
    mkdirSync(join(context, 'skills', name), { recursive: true });
    writeFileSync(join(context, 'skills', name, 'SKILL.md'), '# skill\n');
  }
  const after = run('check');
  assert.equal(after.status, 0, after.stdout);
});
