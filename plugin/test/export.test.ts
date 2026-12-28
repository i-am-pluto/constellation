import { test, type TestContext } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, posix } from 'node:path';
import { fileURLToPath } from 'node:url';
import { parse } from 'yaml';
import { loadContext } from '../src/core/files.ts';
import { parseDump, type Dump } from '../src/legacy/dump.ts';
import { exportDump, writeExport } from '../src/legacy/export.ts';

const file = fileURLToPath(new URL('./fixtures/legacy/dump.json', import.meta.url));
const dump = (): Dump => parseDump(readFileSync(file, 'utf8'));
const SECRETS = /ghp_|hunter22|s3cretpw|pa55word/;

function written(t: TestContext) {
  const out = mkdtempSync(join(tmpdir(), 'cstl-export-'));
  t.after(() => rmSync(out, { recursive: true, force: true }));
  const result = exportDump(dump());
  writeExport(out, result.files, false);
  return { out, ...result };
}

function app(out: string, name: string) {
  const found = loadContext(out).apps.find(a => a.name === name);
  assert.ok(found, `no app ${name}`);
  return found;
}

test('every record accounted', () => {
  const { files, counts } = exportDump(dump());
  const all = [...files.values()].join('\n');
  const live = [...dump().nodes, ...dump().edges].filter(r => !r.tombstoned);
  for (const record of live) assert.ok(all.includes(record.id), `${record.id} is nowhere`);
  const unmapped = parse(files.get('unmapped.yml')!);
  assert.deepEqual(unmapped.nodes.map((n: { id: string }) => n.id), ['mystery:1']);
  assert.deepEqual(unmapped.edges.map((e: { id: string }) => e.id), ['e14', 'e15']);
  assert.equal(counts.written + counts.unmapped, live.length);
  assert.equal(counts.tombstoned, 2);
  assert.ok(!all.includes('gone-app') && !all.includes('e16'), 'tombstoned records are absent');
});

test('apps carry what hung off their repo and deployment', t => {
  const { out } = written(t);
  const orders = app(out, 'orders');
  assert.equal(orders.repo, 'shop');
  assert.deepEqual(orders.aliases, ['order-service']);
  assert.deepEqual(orders.owners, ['checkout-team']);
  assert.deepEqual(orders.deployments.map(d => d.name), ['orders']);
  assert.deepEqual(orders.docs.map(d => [d.title, d.path]), [['Runbook', 'docs/runbook.md'], ['README', undefined]]);
  assert.deepEqual(orders.connections.map(c => [c.role, c.use, c.on, c.by]), [
    ['logs', 'loki', undefined, 'agent'], ['logs', 'loki', 'repository', 'scanner'],
    ['alerts', 'pager', 'deployment:orders', 'person'],
  ]);
  assert.equal(orders.connections[2].info, 'page the on-call');
  assert.match(orders.body, /language: python[\s\S]*How to restart/);
  assert.deepEqual(loadContext(out).workspace.repos.shop.path, '/src/shop');
  assert.deepEqual(orders.links.find(l => l.type === 'depends_on')!.evidence,
    [{ repo: 'shop', path: 'app.py', line: 11 }]);
});

test('called_by reverses', t => {
  const { out } = written(t);
  assert.deepEqual(app(out, 'x').links.map(l => [l.to, l.type]), [['orders', 'calls']]);
});

test('interface joins sender to receiver', t => {
  const { out } = written(t);
  const link = app(out, 'orders').links.find(l => l.type === 'sends')!;
  assert.deepEqual([link.to, link.via, link.by, link.confidence], ['payments', 'POST /v1/charges', 'agent', 0.7]);
  assert.deepEqual(link.evidence, [{ repo: 'shop', path: 'pay.py', line: 4 }]);
});

test('task node becomes a task file', t => {
  const { out, files } = written(t);
  assert.match(files.get('tasks/add-idempotency-keys.md')!, /id: task:T-1[\s\S]*- payments/);
  assert.equal(loadContext(out).notes[0].title, 'Add idempotency keys');
});

test('hostile name stays inside the output directory', () => {
  const hostile = dump();
  hostile.nodes.forEach((n, i) => { n.name = ['../x', '/etc/passwd', '..', 'a/../../b'][i % 4]; });
  for (const key of exportDump(hostile).files.keys()) {
    assert.equal(posix.normalize(key), key);
    assert.ok(!key.startsWith('/') && !key.split('/').includes('..'), key);
  }
});

test('slug collision', () => {
  const { files } = exportDump(dump());
  assert.ok(files.has('apps/web-app.md') && files.has('apps/web-app-2.md'));
});

test('secret redacted', () => {
  const { files, counts } = exportDump(dump());
  for (const [name, content] of files) assert.doesNotMatch(content, SECRETS, name);
  assert.ok(counts.redacted >= 5, String(counts.redacted));
  assert.match(files.get('apps/orders.md')!, /env:ORDERS_TOKEN/);
});

test('output loads clean, and a second export is identical', t => {
  const { out, files } = written(t);
  assert.deepEqual(loadContext(out).problems, []);
  const shuffled = dump();
  shuffled.nodes.reverse();
  shuffled.edges.reverse();
  assert.deepEqual([...exportDump(shuffled).files].sort(), [...files].sort());
});

test('refuses overwrite', t => {
  const { out, files } = written(t);
  writeFileSync(join(out, 'apps/orders.md'), 'mine');
  assert.throws(() => writeExport(out, files, false), /--force/);
  assert.equal(readFileSync(join(out, 'apps/orders.md'), 'utf8'), 'mine');
  writeExport(out, files, true);
  assert.notEqual(readFileSync(join(out, 'apps/orders.md'), 'utf8'), 'mine');
});

test('a broken dump is refused without quoting it', t => {
  const out = mkdtempSync(join(tmpdir(), 'cstl-export-'));
  t.after(() => rmSync(out, { recursive: true, force: true }));
  const input = join(out, 'dump.json');
  writeFileSync(input, '{"token": hunter22');
  const cli = fileURLToPath(new URL('../src/cli.ts', import.meta.url));
  const run = spawnSync(process.execPath, [cli, 'export-legacy', '--out', join(out, 'ctx'), '--input', input],
    { env: { PATH: process.env.PATH, HOME: out }, encoding: 'utf8' });
  assert.equal(run.status, 1);
  assert.doesNotMatch(run.stdout + run.stderr, /hunter22/);
  assert.ok(!existsSync(join(out, 'ctx')));
});
