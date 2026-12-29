import { test, type TestContext } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, posix } from 'node:path';
import { fileURLToPath } from 'node:url';
import { parse } from 'yaml';
import { redactText } from '../src/shared/redact.ts';
import { loadContext } from '../src/context/load.ts';
import { parseDump, type Dump } from '../src/legacy/dump.ts';
import { exportDump } from '../src/legacy/export/export-dump.ts';
import { writeExport } from '../src/legacy/write-export.ts';

const file = fileURLToPath(new URL('./fixtures/legacy/dump.json', import.meta.url));
const dump = (): Dump => parseDump(readFileSync(file, 'utf8'));
const SECRETS = /ghp_|hunter22|s3cretpw|pa55word/;

function written(t: TestContext) {
  const out = mkdtempSync(join(tmpdir(), 'cstl-export-'));
  t.after(() => rmSync(out, { recursive: true, force: true }));
  const result = exportDump(dump());
  writeExport(out, result.files, { overwrite: false });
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
  assert.throws(() => writeExport(out, files, { overwrite: false }), /--force/);
  assert.equal(readFileSync(join(out, 'apps/orders.md'), 'utf8'), 'mine');
  writeExport(out, files, { overwrite: true });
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

test('a secret planted in any field reaches no file, file name, output or index', t => {
  const out = mkdtempSync(join(tmpdir(), 'cstl-export-'));
  t.after(() => rmSync(out, { recursive: true, force: true }));
  const planted = dump();
  const secret = 'ghp_PLANTED0123456789abcdefghij';
  const gone = 'tombstoned-marker-value';
  for (const record of [...planted.nodes, ...planted.edges] as unknown as Record<string, unknown>[]) {
    if (record.tombstoned) {
      record.props = { note: gone };
      continue;
    }
    record.props = {
      ...record.props as object, note: `see ${secret}`, nested: [{ client_secret: 'pa55word-plain' }],
      url: 'postgres://svc:pa55word@db.example.com/x', [secret.toLowerCase()]: 'key only lowercased',
    };
    delete (record.props as Record<string, unknown>)[secret.toLowerCase()];
    record.source = `${record.source} ${secret}`;
    if ('name' in record) record.name = `${record.name} ${secret}`;
    if ('connection_info' in record) record.connection_info = `API_KEY=pa55word ${secret}`;
  }
  const input = join(out, 'dump.json');
  writeFileSync(input, JSON.stringify(planted));
  const cli = fileURLToPath(new URL('../src/cli.ts', import.meta.url));
  const env = { PATH: process.env.PATH, HOME: out, CSTL_DB: join(out, 'index.db') };
  const run = (...args: string[]) => {
    const result = spawnSync(process.execPath, [cli, ...args], { env, encoding: 'utf8' });
    assert.equal(result.status, 0, result.stderr);
    return result.stdout + result.stderr;
  };
  const exported = (name: string) => {
    const target = join(out, name);
    const printed = run('export-legacy', '--out', target, '--input', input);
    const files = readdirSync(target, { recursive: true, withFileTypes: true }).filter(f => f.isFile())
      .map(f => join(f.parentPath, f.name)).sort();
    return { target, printed, files: files.map(f => [f.slice(target.length), readFileSync(f, 'utf8')]) };
  };
  const first = exported('one');
  const printed = first.printed + run('apps', '--context', first.target);
  const index = ['', '-wal'].filter(s => existsSync(env.CSTL_DB + s))
    .map(s => readFileSync(env.CSTL_DB + s, 'latin1')).join('');
  const everything = [printed, index, ...first.files.flat()].join('\n');
  assert.doesNotMatch(everything, /ghp_PLANTED|pa55word/i);
  assert.ok(!everything.includes(gone));
  assert.deepEqual(exported('two').files, first.files, 'byte-identical');
});

test('a tombstoned repo, connector, party or document is absent even when live edges point at it', () => {
  const stale = dump();
  const dead = ['repository:shop', 'connector:loki', 'party:team', 'document:runbook'];
  for (const n of stale.nodes) if (dead.includes(n.id)) n.tombstoned = true;
  const { files, counts } = exportDump(stale);
  const all = [...files.values()].join('\n');
  assert.doesNotMatch(all, /\/src\/shop|Loki|Checkout Team|checkout-team|How to restart/);
  assert.equal(counts.tombstoned, 6);
});

test('redaction takes the whole secret, in every common form', () => {
  const found = [
    ['password="correct horse battery"', 'horse|battery'],
    ["password: 'correct horse'", 'horse'],
    ['password="unterminated9xx', 'unterminated'],
    ['password=ab;Zq9xx', 'Zq9xx'],
    ['password=ab&Zq9xx', 'Zq9xx'],
    ['password=ab,Zq9xx', 'Zq9xx'],
    ['postgres://svc:ab#Zq9xx@db/x', 'Zq9xx'],
    ['postgres://svc:ab/Zq9xx@db/x', 'Zq9xx'],
    ['redis://:ab?Zq9xx@cache:6379', 'Zq9xx'],
    ['Authorization: Basic dXNlcjpwYXNz', 'dXNlcjpwYXNz'],
    ['{"passwd": "Zq9xx"}', 'Zq9xx'],
    ['{"credential": "Zq9xx"}', 'Zq9xx'],
    ['{"access_key": "Zq9xx"}', 'Zq9xx'],
    ['{"private_key": "Zq9xx"}', 'Zq9xx'],
    ['mysqldump --password Zq9xx-hunter', 'Zq9xx'],
    ['eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.c2lnbmF0dXJl', 'eyJ'],
    ['token glpat-abcdefghij0123456789', 'glpat-'],
  ];
  for (const [text, secret] of found) assert.doesNotMatch(redactText(text), new RegExp(secret), text);
  for (const text of [
    'http://orders:8000/users/@me', 'see basic authentication', 'API_TOKEN=env:ORDERS_TOKEN',
    'Authorization: Bearer env:TOKEN', 'git@github.com:team/shop.git',
  ]) assert.equal(redactText(text), text);
});

test('a value named secret by its sibling is redacted', () => {
  const planted = dump();
  planted.nodes.find(n => n.id === 'application:orders')!.props!.env = [{ name: 'DB_PASSWORD', value: 'Zq9xx' }];
  assert.ok(![...exportDump(planted).files.values()].join('\n').includes('Zq9xx'));
});

test('without --force nothing already there is overwritten, the init scaffold aside', t => {
  const out = mkdtempSync(join(tmpdir(), 'cstl-export-'));
  t.after(() => rmSync(out, { recursive: true, force: true }));
  const { files } = exportDump(dump());
  for (const [i, name] of ['workspace.yml', 'unmapped.yml', 'tasks/add-idempotency-keys.md'].entries()) {
    const dir = join(out, String(i));
    mkdirSync(dirname(join(dir, name)), { recursive: true });
    writeFileSync(join(dir, name), 'mine');
    assert.throws(() => writeExport(dir, files, { overwrite: false }), /--force/, name);
    assert.equal(readFileSync(join(dir, name), 'utf8'), 'mine');
    assert.ok(!existsSync(join(dir, 'apps')), name);
  }
  writeFileSync(join(out, 'workspace.yml'), 'repos: {}\n');
  writeExport(out, files, { overwrite: false });
  assert.match(readFileSync(join(out, 'workspace.yml'), 'utf8'), /shop/);
});

test('a re-export with --force names, and keeps, the files it no longer writes', t => {
  const { out } = written(t);
  const later = dump();
  later.nodes.find(n => n.id === 'application:payments')!.tombstoned = true;
  assert.deepEqual(writeExport(out, exportDump(later).files, { overwrite: true }), ['apps/payments.md']);
  assert.ok(existsSync(join(out, 'apps/payments.md')));
});

test('documents with one title, and both ends of an interface, keep their own details', () => {
  const twins = dump();
  twins.nodes.find(n => n.id === 'document:runbook')!.props = { title: 'README', kind: 'runbook-kind' };
  twins.nodes.find(n => n.id === 'document:readme')!.props = { kind: 'readme-kind' };
  twins.edges.find(e => e.id === 'e11')!.props!.note = 'sender-note';
  twins.edges.find(e => e.id === 'e12')!.props = { note: 'receiver-note' };
  twins.nodes.find(n => n.id === 'connector:loki')!.props!.name = 'other-name';
  const { files } = exportDump(twins);
  const orders = files.get('apps/orders.md')!;
  for (const kept of ['runbook-kind', 'readme-kind', 'sender-note', 'receiver-note']) assert.ok(orders.includes(kept), kept);
  assert.match(files.get('workspace.yml')!, /legacy_name: other-name/);
});

test('only path:line becomes evidence', t => {
  const out = mkdtempSync(join(tmpdir(), 'cstl-export-'));
  t.after(() => rmSync(out, { recursive: true, force: true }));
  const odd = dump();
  const strings = ['http://orders:8000', 'app.py:11:5', 'see app.py:3', 'app.py:0'];
  odd.edges.find(e => e.id === 'e09')!.props!.evidence = strings;
  writeExport(out, exportDump(odd).files, { overwrite: false });
  const link = app(out, 'orders').links.find(l => l.type === 'depends_on')!;
  assert.deepEqual(link.evidence, []);
  for (const text of strings) assert.ok(readFileSync(join(out, 'apps/orders.md'), 'utf8').includes(text), text);
});

test('ownership keeps who said it and how sure', () => {
  const guessed = dump();
  Object.assign(guessed.edges.find(e => e.id === 'e03')!, { source: 'scanner:docs', confidence: 0.4 });
  const orders = exportDump(guessed).files.get('apps/orders.md')!;
  assert.match(orders, /e03:\s*\n\s*source: scanner:docs\s*\n\s*confidence: 0\.4/);
});
