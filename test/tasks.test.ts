import { test, type TestContext } from 'node:test';
import assert from 'node:assert/strict';
import { execFile, spawnSync } from 'node:child_process';
import { cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

const project = fileURLToPath(new URL('..', import.meta.url));
const cli = join(project, 'src/cli.ts');

function setup(t: TestContext) {
  const root = mkdtempSync(join(tmpdir(), 'cstl-tasks-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const context = join(root, 'ctx');
  cpSync(join(project, 'test/fixtures/ctx'), context, { recursive: true });
  mkdirSync(join(context, 'tasks'), { recursive: true });
  const env = { PATH: process.env.PATH, HOME: root, CSTL_DB: join(root, 'index.db'), CSTL_CONTEXT: context };
  const run = (...args: string[]) =>
    spawnSync(process.execPath, [cli, ...args], { cwd: root, env, encoding: 'utf8', timeout: 20_000 });
  const json = (...args: string[]) => {
    const out = run(...args);
    assert.equal(out.status, 0, out.stderr);
    return JSON.parse(out.stdout);
  };
  const ids = (...args: string[]) => json('tasks', ...args).tasks.map((task: { id: string }) => task.id);
  return { context, env, run, json, ids };
}

test('a task is added, claimed, noted and closed', t => {
  const { context, run, json, ids } = setup(t);
  const added = json('task', 'add', 'Add', 'idempotency keys', '--app', 'Orders', '--body', 'Retries double charge').task;
  assert.deepEqual([added.id, added.title, added.status, added.apps], ['T-1', 'Add idempotency keys', 'todo', ['orders']]);
  assert.equal(json('task', 'add', 'Second').task.id, 'T-2');

  json('task', 'move', 'T-1', 'in_progress');
  const again = run('task', 'move', 'T-1', 'in_progress');
  assert.equal(again.status, 1);
  assert.match(again.stderr, /already in_progress/);
  assert.deepEqual(ids(), ['T-2', 'T-1'], 'listed in column order');
  assert.deepEqual(ids('--app', 'orders'), ['T-1']);

  json('task', 'move', 'T-1', 'done', '--note', 'PR 12');
  assert.equal(json('task', 'T-1').task.body, 'Retries double charge\n- PR 12\n');
  assert.deepEqual(ids(), ['T-2']);
  assert.deepEqual(ids('--status', 'done'), ['T-1']);
  assert.deepEqual(ids('--status', 'all'), ['T-2', 'T-1']);
  assert.match(json('search', 'idempotency').hits[0].ref, /tasks\/T-1\.md/);
  assert.match(readFileSync(join(context, 'tasks/T-1.md'), 'utf8'), /status: done/);
});

test('moving a hand-written task keeps what the CLI does not know about', t => {
  const { context, json } = setup(t);
  writeFileSync(join(context, 'tasks/rotate-keys.md'), '---\npriority: high\n---\n# Rotate keys\n');
  const moved = json('task', 'move', 'rotate-keys', 'review').task;
  assert.equal(moved.title, 'Rotate keys');
  const file = readFileSync(join(context, 'tasks/rotate-keys.md'), 'utf8');
  assert.match(file, /priority: high/);
  assert.match(file, /# Rotate keys/);
});

test('bad input changes nothing, and a broken task file is reported', t => {
  const { context, run, json } = setup(t);
  writeFileSync(join(context, 'secret.md'), '# outside tasks\n');
  for (const [args, message] of [
    [['task', '../secret'], /no task/],
    [['task', 'move', '../secret', 'done'], /no task/],
    [['task', 'move', 'T-9', 'done'], /no task/],
    [['task', 'add', 'x', '--app', 'ordres'], /Did you mean: orders/],
    [['task', 'add', ' '], /title/],
    [['tasks', '--status', 'open'], /status must be one of/],
  ] as [string[], RegExp][]) {
    const out = run(...args);
    assert.equal(out.status, 1, args.join(' '));
    assert.match(out.stderr, message);
  }
  assert.equal(existsSync(join(context, 'tasks/T-1.md')), false);

  writeFileSync(join(context, 'tasks/bad.md'), '---\nstatus: doing\n---\n');
  const board = json('tasks');
  assert.deepEqual(board.tasks.map((task: { id: string }) => task.id), ['bad']);
  assert.match(board.notes[0], /bad \(doing\)/);
  assert.match(run('check').stdout, /tasks\/bad\.md.*status: must be one of/);
});

test('the board is the user\x27s own, and tasks follow its changes', t => {
  const { context, run, json, ids } = setup(t);
  writeFileSync(join(context, 'workspace.yml'), '# team file\nrepos: {} # none yet\n');
  json('task', 'add', 'first');
  json('status', 'add', 'qa', '--before', 'done');
  json('task', 'move', 'T-1', 'qa');
  assert.deepEqual(json('status', 'rename', 'qa', 'testing').moved, ['T-1']);
  assert.equal(json('task', 'T-1').task.status, 'testing');

  const stuck = run('status', 'remove', 'testing');
  assert.equal(stuck.status, 1);
  assert.match(stuck.stderr, /T-1 is in testing; add --to/);
  assert.deepEqual(json('status', 'remove', 'testing', '--to', 'done').moved, ['T-1']);
  assert.deepEqual(ids(), []);
  json('status', 'edit', 'done', '--open', '--before', 'todo');
  assert.deepEqual(ids(), ['T-1']);
  assert.deepEqual(json('statuses').statuses.map((s: { name: string }) => s.name),
    ['done', 'todo', 'in_progress', 'review', 'rejected']);
  assert.equal(json('task', 'add', 'second').task.status, 'done', 'new tasks take the first column');

  const workspace = readFileSync(join(context, 'workspace.yml'), 'utf8');
  assert.match(workspace, /# team file\nrepos: \{\} # none yet/);
  for (const [args, message] of [
    [['status', 'add', 'All Done'], /must match/],
    [['status', 'add', 'all'], /must match/],
    [['status', 'add', 'todo'], /already exists/],
    [['status', 'edit', 'todo'], /needs --before/],
    [['status', 'remove', 'qa'], /status must be one of/],
  ] as [string[], RegExp][]) {
    const out = run(...args);
    assert.equal(out.status, 1, args.join(' '));
    assert.match(out.stderr, message);
  }
  assert.equal(readFileSync(join(context, 'workspace.yml'), 'utf8'), workspace);
});

test('a hand-written board works, and an empty workspace file can be extended', t => {
  const { context, run, json } = setup(t);
  writeFileSync(join(context, 'workspace.yml'), '');
  assert.deepEqual(json('status', 'add', 'blocked').statuses.at(-1), { name: 'blocked', closed: false });
  writeFileSync(join(context, 'workspace.yml'), 'statuses: [backlog, { name: shipped, closed: true }]\n');
  assert.equal(json('task', 'add', 'x').task.status, 'backlog');
  json('task', 'move', 'T-1', 'shipped');
  assert.deepEqual(json('tasks').tasks, []);
  writeFileSync(join(context, 'workspace.yml'), 'statuses: []\n');
  assert.match(run('tasks').stderr, /workspace\.yml: statuses: needs at least one/);
});

test('processes running at once get different ids and only one claims a task', async t => {
  const { context, env, json } = setup(t);
  const runAsync = (...args: string[]) => promisify(execFile)(process.execPath, [cli, ...args], { env })
    .then(() => true, () => false);
  json('task', 'add', 'first');
  const claims = await Promise.all(Array.from({ length: 5 }, () => runAsync('task', 'move', 'T-1', 'in_progress')));
  assert.equal(claims.filter(Boolean).length, 1);
  const adds = await Promise.all(Array.from({ length: 5 }, (_, i) => runAsync('task', 'add', `more ${i}`)));
  assert.equal(adds.filter(Boolean).length, 5);
  for (const n of [2, 3, 4, 5, 6]) assert.ok(existsSync(join(context, `tasks/T-${n}.md`)), `T-${n}`);
});
