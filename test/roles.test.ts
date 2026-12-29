import { test, type TestContext } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { cpSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const project = fileURLToPath(new URL('..', import.meta.url));
const cli = join(project, 'src/cli.ts');

function setup(t: TestContext) {
  const root = mkdtempSync(join(tmpdir(), 'cstl-roles-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const context = join(root, 'ctx');
  cpSync(join(project, 'test/fixtures/ctx'), context, { recursive: true });
  const env = { PATH: process.env.PATH, HOME: root, CSTL_DB: join(root, 'index.db'), CSTL_CONTEXT: context };
  const run = (...args: string[]) =>
    spawnSync(process.execPath, [cli, ...args], { cwd: root, env, encoding: 'utf8', timeout: 20_000 });
  const json = (...args: string[]) => {
    const out = run(...args);
    assert.equal(out.status, 0, out.stderr);
    return JSON.parse(out.stdout);
  };
  const role = (name: string) => json('roles').roles.find((r: { name: string }) => r.name === name);
  const read = (file: string) => readFileSync(join(context, file), 'utf8');
  return { context, run, json, role, read };
}

const APP = `---
name: billing
team_field: kept # and this comment
connections:
  # where to look first
  - role: logs
    use: opensearch
    extra: kept too
  - { role: database, use: postgres }
---
# Billing

role: logs
`;

test('roles are added, renamed and removed, and app files follow', t => {
  const { context, run, json, role, read } = setup(t);
  writeFileSync(join(context, 'apps/billing.md'), APP);
  assert.deepEqual(role('logs').used_by, ['billing', 'orders']);
  assert.equal(run('check').status, 0);

  json('role', 'add', 'feature-flags', '--description', 'where flags are flipped');
  assert.equal(role('feature-flags').description, 'where flags are flipped');

  assert.deepEqual(json('role', 'rename', 'logs', 'logging').moved, ['billing', 'orders']);
  assert.deepEqual(role('logging').used_by, ['billing', 'orders']);
  const file = read('apps/billing.md');
  assert.equal(file, APP.replace('- role: logs', '- role: logging'), 'only the role changes');
  assert.equal(json('app', 'billing').app.connections[0].role, 'logging');

  const inUse = run('role', 'remove', 'logging');
  assert.equal(inUse.status, 1);
  assert.match(inUse.stderr, /used by billing, orders; add --to/);
  json('role', 'remove', 'logging', '--to', 'metrics');
  assert.equal(role('logging'), undefined);
  assert.deepEqual(role('metrics').used_by, ['billing', 'orders']);
  json('role', 'remove', 'cost');
  assert.equal(run('check').status, 0);
});

test('a role nobody defined is reported, and bad input changes nothing', t => {
  const { context, run, json, read } = setup(t);
  writeFileSync(join(context, 'apps/billing.md'), APP.replace('- role: logs', '- role: log'));
  const checked = run('check');
  assert.equal(checked.status, 1);
  assert.match(checked.stdout, /apps\/billing\.md.*connections\[0\]\.role: not a role/);
  assert.equal(json('app', 'billing').app.connections.length, 2, 'the app still loads');

  const workspace = read('workspace.yml');
  for (const [args, message] of [
    [['role', 'add', 'Bad Name'], /must match/],
    [['role', 'add', 'logs'], /already exists/],
    [['role', 'rename', 'logs', 'database'], /already exists/],
    [['role', 'remove', 'nope'], /no role "nope"/],
    [['role', 'remove', 'logs', '--to', 'logs'], /no role "logs"/],
    [['role', 'edit', 'logs'], /needs --description/],
  ] as [string[], RegExp][]) {
    const out = run(...args);
    assert.equal(out.status, 1, args.join(' '));
    assert.match(out.stderr, message);
  }
  assert.equal(read('workspace.yml'), workspace);

  json('role', 'add', 'log');
  assert.equal(run('check').status, 0);
});

test('a role carries skills that how and roles point to', t => {
  const { context, run, json, role, read } = setup(t);
  writeFileSync(join(context, 'apps/billing.md'), APP);
  json('role', 'attach', 'logs', 'trace-checkout', '--do', 'query', '--when', 'searching logs');
  json('role', 'attach', 'logs', 'trace-checkout', '--do', 'query', '--when', 'reading logs');
  const path = join(context, 'skills/trace-checkout/SKILL.md');
  assert.deepEqual(role('logs').skills, [{ do: 'query', skill: 'trace-checkout', when: 'reading logs', path }]);

  json('role', 'edit', 'logs', '--description', 'log search');
  json('role', 'rename', 'logs', 'logging');
  const [match] = json('how', 'billing', 'logging').matches;
  assert.equal(match.role_description, 'log search');
  assert.deepEqual(match.skills, [{ do: 'query', skill: 'trace-checkout', when: 'reading logs', path, source: 'role' }]);

  const workspace = read('workspace.yml');
  for (const [args, message] of [
    [['role', 'attach', 'logging', 'nope', '--do', 'query', '--when', 'x'], /no skill "nope"/],
    [['role', 'attach', 'logging', '../../x', '--do', 'query', '--when', 'x'], /no skill/],
    [['role', 'attach', 'logging', 'trace-checkout'], /needs --do/],
    [['role', 'detach', 'logging', 'nope'], /has no skill/],
  ] as [string[], RegExp][]) {
    const out = run(...args);
    assert.equal(out.status, 1, args.join(' '));
    assert.match(out.stderr, message);
  }
  assert.equal(read('workspace.yml'), workspace);

  json('role', 'detach', 'logging', 'trace-checkout');
  assert.deepEqual(role('logging').skills, []);
  writeFileSync(join(context, 'workspace.yml'),
    'roles: [{ name: logs, skills: [{ do: query, skill: gone, when: x }] }, database]\n');
  assert.match(run('check').stdout, /skill \\"gone\\" has no/);
});
