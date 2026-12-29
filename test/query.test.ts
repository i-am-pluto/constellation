import { test, type TestContext } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { appendFileSync, cpSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { appLinks } from '../src/queries/app-links.ts';
import { getApp, listApps } from '../src/queries/apps.ts';
import { search } from '../src/queries/search.ts';
import { how } from '../src/queries/how.ts';
import { openContextIndex, type ContextIndex } from '../src/store/context-index.ts';
import { saveGraphLinks, type GraphLink } from '../src/store/graph-links.ts';
import { reindex, reindexIfStale } from '../src/store/reindex.ts';

const fixture = fileURLToPath(new URL('./fixtures/ctx', import.meta.url));
const BAD = '1 files have errors; run cstl check';
const NO_GRAPH = 'code graph never indexed; run cstl graph index';
const NOW = '2026-12-29T00:00:00Z';

function setup(t: TestContext, prepare?: (dir: string) => void) {
  const root = mkdtempSync(join(tmpdir(), 'cstl-query-'));
  const dir = join(root, 'ctx');
  cpSync(fixture, dir, { recursive: true });
  prepare?.(dir);
  const env = { PATH: process.env.PATH, HOME: root, CSTL_DB: join(root, 'db/index.db') };
  const core = openContextIndex(dir, env);
  t.after(() => {
    core.db.close();
    rmSync(root, { recursive: true, force: true });
  });
  reindexIfStale(core);
  return { core, dir, env };
}

function links(core: ContextIndex, name: string, direction: 'in' | 'out' | 'both') {
  const answer = appLinks(core, name, direction);
  assert.ok(answer.found, `${name} not found`);
  return answer;
}

const graph = (src: string, dst: string, line: number, type = 'calls'): GraphLink =>
  ({ src, dst, type, via: 'POST /orders', evidence: [{ repo: src, path: 'app.py', line }] });

test('who calls orders', t => {
  const { core } = setup(t);
  const { links: rows } = links(core, 'orders', 'in');
  assert.deepEqual(rows.map(r => [r.from, r.to, r.type, r.origin]), [['web-checkout', 'orders', 'calls', 'file']]);
  assert.deepEqual(links(core, 'orders', 'out').links.map(r => r.to), ['payments']);
  assert.equal(links(core, 'orders', 'both').links.length, 2);
});

test('case and alias', t => {
  const { core } = setup(t);
  for (const name of ['Orders', 'order-service', 'ORDER-SERVICE']) {
    const answer = getApp(core, name);
    assert.ok(answer.found);
    assert.equal(answer.app.name, 'orders');
    assert.equal(links(core, name, 'in').app, 'orders');
  }
});

test('a link written with an alias or capitals still reaches the app', t => {
  const { core } = setup(t, dir => writeFileSync(join(dir, 'apps/mobile.md'),
    '---\nname: mobile\nlinks:\n  - to: Order-Service\n---\n'));
  assert.deepEqual(links(core, 'orders', 'in').links.map(r => r.from), ['mobile', 'web-checkout']);
});

test('unknown is not empty', t => {
  const { core } = setup(t);
  for (const answer of [appLinks(core, 'ordres', 'in'), getApp(core, 'ordres')]) {
    assert.ok(!answer.found);
    assert.equal(answer.asked, 'ordres');
    assert.ok(answer.suggestions.includes('orders'));
  }
});

test('edit is picked up', t => {
  const { core, dir } = setup(t);
  const file = join(dir, 'apps/payments.md');
  writeFileSync(file, readFileSync(file, 'utf8').replace('name: payments', 'name: payments\nlinks:\n  - to: orders'));
  reindexIfStale(core);
  assert.deepEqual(links(core, 'orders', 'in').links.map(r => r.from), ['payments', 'web-checkout']);
});

test('bad file', t => {
  const { core } = setup(t, dir => writeFileSync(join(dir, 'apps/broken.md'), '---\nname: [broken\n---\n'));
  const answer = links(core, 'orders', 'in');
  assert.equal(answer.links.length, 1);
  assert.ok(answer.notes.includes(BAD));
  assert.equal(listApps(core).apps.length, 3);
  assert.ok(listApps(core).notes.includes(BAD));
  const broken = appLinks(core, 'broken', 'in');
  assert.ok(!broken.found && broken.notes.includes(BAD));
});

test('graph never indexed', t => {
  const { core } = setup(t);
  assert.ok(links(core, 'orders', 'in').notes.includes(NO_GRAPH));
  saveGraphLinks(core.db, [], NOW);
  assert.deepEqual(links(core, 'orders', 'in').notes, []);
});

test('graph and file link merge', t => {
  const { core } = setup(t);
  saveGraphLinks(core.db, [graph('web-checkout', 'orders', 7), graph('payments', 'orders', 3)], NOW);
  appendFileSync(join(core.contextDir, 'apps/payments.md'), '\nedited\n');
  reindexIfStale(core);
  reindex(core);
  const rows = links(core, 'orders', 'in').links;
  assert.deepEqual(rows.map(r => [r.from, r.origin, r.by, r.evidence.map(e => e.line)]),
    [['payments', 'graph', 'scanner', [3]], ['web-checkout', 'file', 'person', [7]]]);
});

test('saving graph links replaces the earlier set', t => {
  const { core } = setup(t);
  saveGraphLinks(core.db, [graph('payments', 'orders', 3)], NOW);
  saveGraphLinks(core.db, [], NOW);
  assert.deepEqual(links(core, 'orders', 'in').links.map(r => r.from), ['web-checkout']);
});

test('hostile search', t => {
  const { core } = setup(t);
  for (const query of ['db', 'a-b', '"', 'OR', '%', '_', '\\', 'a"b"c', 'NEAR(', 'x\0yz', '', '   ']) {
    assert.doesNotThrow(() => search(core, query), JSON.stringify(query));
  }
  assert.deepEqual(search(core, '%').hits, []);
  assert.ok(search(core, 'pay').hits.some(h => h.kind === 'app' && h.ref === 'payments'));
  assert.ok(search(core, 'OR').hits.some(h => h.ref === 'orders'), 'short words still match');
});

test('CLI prints JSON from a fresh index', t => {
  const { dir, env } = setup(t);
  const cli = fileURLToPath(new URL('../src/cli.ts', import.meta.url));
  const run = (...args: string[]) =>
    spawnSync(process.execPath, [cli, ...args, '--context', dir], { env, encoding: 'utf8' });
  assert.equal(JSON.parse(run('links', 'orders', '--direction', 'in').stdout).links[0].from, 'web-checkout');
  assert.equal(JSON.parse(run('search', 'card', 'processor').stdout).hits[0].ref, 'payments');
  assert.equal(JSON.parse(run('app', 'ordres').stdout).found, false);
  assert.equal(JSON.parse(run('apps').stdout).apps.length, 3);
  assert.equal(JSON.parse(run('reindex').stdout).apps, 3);
  const bad = run('links', 'orders', '--direction', 'sideways');
  assert.equal(bad.status, 1);
  assert.match(bad.stderr, /in, out, both/);
});

test('a reindex in another process cannot split one answer', t => {
  const { core, dir, env } = setup(t);
  const other = openContextIndex(dir, env);
  t.after(() => other.db.close());
  const prepare = core.db.prepare.bind(core.db);
  core.db.prepare = sql => {
    // Between reading the apps and reading their aliases, an app with an alias appears.
    if (sql.includes('FROM aliases')) {
      writeFileSync(join(dir, 'apps/late.md'), '---\nname: late\naliases: [later]\n---\n');
      reindexIfStale(other);
    }
    return prepare(sql);
  };
  assert.deepEqual(links(core, 'orders', 'in').links.map(r => r.from), ['web-checkout']);
});

test('apps sharing a repo are told that calls inside it are not detected', t => {
  const { core } = setup(t, dir => writeFileSync(join(dir, 'apps/worker.md'), '---\nname: worker\nrepo: orders\n---\n'));
  saveGraphLinks(core.db, [], NOW);
  assert.match(links(core, 'orders', 'in').notes.join(), /same repo/);
  assert.deepEqual(links(core, 'payments', 'in').notes, []);
});

test('search says that a file was skipped', t => {
  const { core } = setup(t, dir => writeFileSync(join(dir, 'apps/broken.md'), '---\nname: [broken\n---\n'));
  const answer = search(core, 'nothing-has-this');
  assert.deepEqual(answer.hits, []);
  assert.ok(answer.notes.includes(BAD));
});

function found(core: ContextIndex, app: string, target: string) {
  const answer = how(core, app, target);
  assert.ok(answer.found, `${app} ${target} not found`);
  return answer;
}

test('how merges edge and connector skills, edge first and once', t => {
  const { core } = setup(t, dir => {
    appendFileSync(join(dir, 'workspace.yml'), 'connectors:\n  opensearch:\n    account: logs.example\n'
      + '    legacy: [x]\n    skills:\n      - { do: query, skill: opensearch-errors, when: generic }\n'
      + '      - { do: query, skill: opensearch-basics, when: any query }\n');
  });
  const [match] = found(core, 'orders', 'LOGS').matches;
  assert.ok(match.edge === 'connection');
  assert.deepEqual(match.connector, { account: 'logs.example' });
  assert.deepEqual(match.skills.map(s => [s.skill, s.source, s.when]), [
    ['opensearch-errors', 'edge', 'searching orders errors'],
    ['opensearch-basics', 'connector', 'any query'],
  ]);
  const [present, absent] = match.skills;
  assert.ok('path' in present && present.path.endsWith(join('skills', 'opensearch-errors', 'SKILL.md')));
  assert.ok('missing' in absent && absent.missing);
});

test('how returns every connection of a role', t => {
  const { core } = setup(t, dir => writeFileSync(join(dir, 'apps/two.md'),
    '---\nname: two\nconnections:\n  - { role: logs, use: a }\n  - { role: logs, use: b }\n---\n'));
  const { matches } = found(core, 'two', 'logs');
  assert.deepEqual(matches.map(m => m.edge === 'connection' && m.use), ['a', 'b']);
});

test('how crosses a link by the alias of its target', t => {
  const { core } = setup(t);
  const [match] = found(core, 'web-checkout', 'order-service').matches;
  assert.ok(match.edge === 'link' && match.to === 'orders');
  assert.equal(found(core, 'orders', 'payments').matches[0].skills.length, 2);
});

test('how returns a link found only in code, with no skills', t => {
  const { core } = setup(t);
  saveGraphLinks(core.db, [graph('payments', 'web-checkout', 3)], NOW);
  const [match] = found(core, 'payments', 'web-checkout').matches;
  assert.ok(match.edge === 'link' && match.origin === 'graph');
  assert.deepEqual(match.skills, []);
});

test('how warns that a missing link may only be undetectable or unreadable', t => {
  const { core } = setup(t, dir => {
    writeFileSync(join(dir, 'apps/worker.md'), '---\nname: worker\nrepo: orders\n---\n');
    appendFileSync(join(dir, 'workspace.yml'), 'connectors: { x: { skills: [{ do: q, skill: Bad, when: w }] } }\n');
  });
  const answer = how(core, 'worker', 'orders');
  assert.ok(!answer.found && 'notes' in answer);
  assert.match(answer.notes.join(), /same repo/);
  assert.match(answer.notes.join(), /workspace\.yml cannot be read/);
});

test('how matches a link to something that has no app file, whatever the case', t => {
  const { core } = setup(t, dir => writeFileSync(join(dir, 'apps/shop.md'),
    '---\nname: shop\nconnections:\n  - { role: Stripe, use: s }\nlinks:\n  - to: Stripe\n    skills:\n'
    + '      - { do: q, skill: s, when: first }\n      - { do: q, skill: s, when: second }\n---\n'));
  const { matches } = found(core, 'shop', 'stripe');
  assert.deepEqual(matches.map(m => m.edge), ['connection', 'link']);
  assert.deepEqual(matches[1].skills.map(s => s.when), ['first', 'second']);
});

test('how with no match says what the app does have', t => {
  const { core } = setup(t);
  assert.deepEqual(how(core, 'orders', 'metrics'),
    { found: false, app: 'orders', asked: 'metrics', roles: ['logs'], links: ['payments'], notes: [NO_GRAPH] });
  const unknown = how(core, 'ordres', 'logs');
  assert.ok(!unknown.found && 'suggestions' in unknown);
});
