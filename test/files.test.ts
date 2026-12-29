import { test, type TestContext } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseApp } from '../src/context/parse-app.ts';
import { parseWorkspace } from '../src/context/parse-workspace.ts';
import { renderApp } from '../src/context/render-app.ts';
import { loadContext } from '../src/context/load.ts';
import { resolveContextDir } from '../src/context/locations.ts';

const ctx = fileURLToPath(new URL('./fixtures/ctx', import.meta.url));
const app = (frontmatter: string, file = 'apps/orders.md') => parseApp(file, `---\n${frontmatter}\n---\n`);

function temp(t: TestContext): string {
  const dir = mkdtempSync(join(tmpdir(), 'cstl-files-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  return dir;
}

test('parses defaults', () => {
  assert.deepEqual(app('name: orders\nlinks:\n  - to: payments').links[0],
    { to: 'payments', type: 'calls', by: 'person', status: 'current', evidence: [], skills: [] });
});

test('round trip', () => {
  const first = parseApp('apps/orders.md', readFileSync(join(ctx, 'apps/orders.md'), 'utf8'));
  assert.equal(first.links[0].skills.length, 2);
  assert.equal(first.links[0].evidence[0].line, 11);
  assert.deepEqual(parseApp('apps/orders.md', renderApp(first)), first);
});

test('rejects literal secret', () => {
  assert.throws(() => app('name: orders\nconnections:\n  - { role: logs, use: opensearch, auth: sk-abc }'),
    (e: Error) => e.message.includes('connections[0].auth') && !e.message.includes('sk-abc'));
});

test('name must match file', () => {
  assert.throws(() => app('name: payments'), /^Error: name:/);
});

test('one bad file is a problem', t => {
  const dir = temp(t);
  cpSync(ctx, dir, { recursive: true });
  writeFileSync(join(dir, 'apps/broken.md'), '---\nname: [broken\n---\n');
  const { apps, problems, workspace } = loadContext(dir);
  assert.deepEqual(apps.map(a => a.name), ['orders', 'payments', 'web-checkout']);
  assert.deepEqual(problems.map(p => p.file), ['apps/broken.md']);
  assert.equal(workspace.team, 'acme');
});

test('notes take their title from frontmatter, then heading, then file name', t => {
  const dir = temp(t);
  cpSync(ctx, dir, { recursive: true });
  mkdirSync(join(dir, 'decisions'));
  mkdirSync(join(dir, 'tasks'));
  writeFileSync(join(dir, 'decisions/0007-keys.md'), '# Idempotency keys\n\nUse them.\n');
  writeFileSync(join(dir, 'tasks/t-1.md'), '---\ntitle: Ship it\n---\nbody\n');
  writeFileSync(join(dir, 'tasks/t-2.md'), 'no heading\n');
  assert.deepEqual(loadContext(dir).notes.map(n => [n.kind, n.title]),
    [['decision', 'Idempotency keys'], ['task', 'Ship it'], ['task', 't-2']]);
});

test('empty workspace file gets empty maps', () => {
  assert.deepEqual(parseWorkspace(''), { repos: {}, connectors: {}, parties: {} });
});

test('context resolution order', t => {
  const root = temp(t);
  const nested = join(root, 'tree/sub');
  mkdirSync(nested, { recursive: true });
  writeFileSync(join(root, 'tree/workspace.yml'), '');
  mkdirSync(join(root, 'config/cstl'), { recursive: true });
  writeFileSync(join(root, 'config/cstl/config.json'), JSON.stringify({ context: join(root, 'from-config') }));
  const env = { HOME: root, XDG_CONFIG_HOME: join(root, 'config') };
  const withEnv = { ...env, CSTL_CONTEXT: join(root, 'from-env') };

  assert.equal(resolveContextDir({ flag: join(root, 'from-flag'), cwd: nested, env: withEnv }), join(root, 'from-flag'));
  assert.equal(resolveContextDir({ cwd: nested, env: withEnv }), join(root, 'from-env'));
  assert.equal(resolveContextDir({ cwd: nested, env }), join(root, 'tree'));
  assert.equal(resolveContextDir({ cwd: root, env }), join(root, 'from-config'));
  assert.equal(resolveContextDir({ cwd: root, env: { HOME: root } }), null);
});

test('init keeps another pointer unless forced, and check reports problems', t => {
  const root = temp(t);
  const env = { PATH: process.env.PATH, HOME: root };
  const cli = fileURLToPath(new URL('../src/cli.ts', import.meta.url));
  const run = (...args: string[]) => spawnSync(process.execPath, [cli, ...args], { cwd: root, env, encoding: 'utf8' });
  const pointer = () => JSON.parse(readFileSync(join(root, '.config/cstl/config.json'), 'utf8')).context;

  assert.equal(run('init', 'one').status, 0);
  assert.equal(run('check').status, 0);

  const refused = run('init', 'two');
  assert.equal(refused.status, 1);
  assert.match(refused.stderr, /--force/);
  assert.equal(pointer(), join(root, 'one'));

  assert.equal(run('init', 'two', '--force').status, 0);
  assert.equal(pointer(), join(root, 'two'));

  writeFileSync(join(root, 'two/apps/bad.md'), 'no frontmatter\n');
  const bad = run('check');
  assert.equal(bad.status, 1);
  assert.match(JSON.stringify(JSON.parse(bad.stdout).problems), /apps\/bad\.md.*frontmatter/);
});

test('a YAML error never quotes the file', () => {
  assert.throws(() => app('name: orders\ndescription: *hunter22'),
    (e: Error) => /invalid YAML/.test(e.message) && !e.message.includes('hunter22'));
});

test('connectors carry skill lists', () => {
  assert.deepEqual(
    parseWorkspace('connectors:\n  d:\n    skills: [{ do: query, skill: docker-logs, when: logs }]\n').connectors.d.skills,
    [{ do: 'query', skill: 'docker-logs', when: 'logs' }]);
  assert.deepEqual(parseWorkspace('connectors: { d: {} }\n').connectors.d.skills, []);
});

test('a skill name cannot leave the skills directory', () => {
  const skills = '[{ do: q, skill: ../x, when: w }]';
  assert.throws(() => parseWorkspace(`connectors: { d: { skills: ${skills} } }\n`), /connectors\.d\.skills\[0\]\.skill/);
  assert.throws(() => app(`name: orders\nlinks:\n  - { to: payments, skills: ${skills} }`), /links\[0\]\.skills\[0\]\.skill/);
});
