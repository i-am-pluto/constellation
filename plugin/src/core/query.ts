import { createHash } from 'node:crypto';
import { realpathSync } from 'node:fs';
import type { DatabaseSync } from 'node:sqlite';
import { getMeta, openDb, setMeta, transaction } from './db.ts';
import { contextStats, loadContext } from './files.ts';
import { dbPath } from './paths.ts';
import type { App, EdgeSkill, Evidence, Link, Origin } from './schema.ts';

export interface Core { db: DatabaseSync; contextDir: string }
export interface GraphLink { src: string; dst: string; type: string; via: string; evidence: Evidence[] }
export interface LinkRow extends Origin {
  from: string; to: string; type: string; via?: string; origin: 'file' | 'graph'; skills: EdgeSkill[];
}
export type NotFound = { found: false; asked: string; suggestions: string[]; notes: string[] };
export interface Hit { kind: 'app' | 'decision' | 'task'; ref: string; title: string; snippet: string }

export function openCore(contextDir: string, env: NodeJS.ProcessEnv = process.env, busyTimeoutMs?: number): Core {
  const db = openDb(dbPath(contextDir, env), busyTimeoutMs);
  // `CSTL_DB` can be shared by several contexts; graph links belong to the one that indexed them.
  const context = realpathSync(contextDir);
  if (getMeta(db, 'context') !== context) {
    transaction(db, () => {
      db.exec("DELETE FROM graph_links; DELETE FROM meta WHERE key IN ('graph_indexed_at', 'fingerprint')");
      setMeta(db, 'context', context);
    });
  }
  return { db, contextDir };
}

/** Runs several reads against one state of the index, so a reindex in another process cannot split them. */
function snapshot<T>(core: Core, read: () => T): T {
  core.db.exec('BEGIN');
  try {
    return read();
  } finally {
    core.db.exec('COMMIT');
  }
}

function fingerprint(dir: string): string {
  return createHash('sha256').update(contextStats(dir).join('\n')).digest('hex');
}

/** Text of an app that search looks at. */
function appText(app: App): string {
  return [
    ...app.aliases, app.description, ...app.owners,
    ...app.facts.map(f => f.fact),
    ...app.links.map(l => `${l.type} ${l.to} ${l.via ?? ''}`),
    ...app.connections.map(c => `${c.role} ${c.use} ${c.info ? JSON.stringify(c.info) : ''}`),
    ...app.docs.map(d => `${d.title} ${d.url ?? d.path ?? ''}`),
    ...app.deployments.map(d => d.name),
    app.body,
  ].filter(Boolean).join('\n');
}

export function reindex(core: Core): { apps: number; links: number; problems: number } {
  const { db, contextDir } = core;
  return transaction(db, () => {
    // Taken before reading, so a file edited meanwhile is picked up next time.
    const stamp = fingerprint(contextDir);
    const { apps, notes, problems } = loadContext(contextDir);
    for (const table of ['apps', 'aliases', 'links', 'problems', 'docs_fts']) {
      db.exec(`DELETE FROM ${table}`);
    }
    const addApp = db.prepare('INSERT INTO apps VALUES (?, ?, ?, ?)');
    const addAlias = db.prepare('INSERT OR IGNORE INTO aliases VALUES (?, ?)');
    const addLink = db.prepare('INSERT INTO links VALUES (?, ?, ?, ?, ?)');
    const addProblem = db.prepare('INSERT INTO problems VALUES (?, ?)');
    const addDoc = db.prepare('INSERT INTO docs_fts (ref, kind, title, body) VALUES (?, ?, ?, ?)');
    let links = 0;
    for (const { file, ...app } of apps) {
      addApp.run(app.name, app.repo ?? null, file, JSON.stringify(app));
      for (const alias of app.aliases) addAlias.run(alias.toLowerCase(), app.name);
      for (const link of app.links) {
        addLink.run(app.name, link.to, link.type, link.via ?? '', JSON.stringify(link));
        links++;
      }
      addDoc.run(app.name, 'app', app.name, appText(app));
    }
    for (const note of notes) addDoc.run(note.file, note.kind, note.title, note.body);
    for (const p of problems) addProblem.run(p.file, p.message);
    setMeta(db, 'fingerprint', stamp);
    return { apps: apps.length, links, problems: problems.length };
  });
}

export function ensureFresh(core: Core): void {
  if (getMeta(core.db, 'fingerprint') !== fingerprint(core.contextDir)) reindex(core);
}

export function saveGraphLinks(core: Core, links: GraphLink[], indexedAt: string): void {
  const { db } = core;
  transaction(db, () => {
    db.exec('DELETE FROM graph_links');
    const add = db.prepare('INSERT INTO graph_links VALUES (?, ?, ?, ?, ?)');
    for (const l of links) add.run(l.src, l.dst, l.type, l.via, JSON.stringify(l.evidence));
    setMeta(db, 'graph_indexed_at', indexedAt);
  });
}

function notes(core: Core): string[] {
  const out: string[] = [];
  const bad = core.db.prepare('SELECT COUNT(DISTINCT file) AS n FROM problems').get()!.n as number;
  if (bad) out.push(`${bad} files have errors; run cstl check`);
  if (!getMeta(core.db, 'graph_indexed_at')) out.push('code graph never indexed; run cstl graph index');
  return out;
}

/** Every app slug with its lowercased names, and a case-insensitive lookup: slug first, then a unique alias. */
function names(core: Core) {
  const apps = new Map<string, string[]>(
    core.db.prepare('SELECT slug FROM apps ORDER BY slug').all().map(r => [r.slug as string, [r.slug as string]]),
  );
  const aliases = new Map<string, string[]>();
  for (const { alias, slug } of core.db.prepare('SELECT alias, slug FROM aliases').all() as
    { alias: string; slug: string }[]) {
    apps.get(slug)!.push(alias);
    aliases.set(alias, [...aliases.get(alias) ?? [], slug]);
  }
  const resolve = (name: string): string | undefined => {
    const key = name.trim().toLowerCase();
    if (apps.has(key)) return key;
    const owners = aliases.get(key);
    return owners?.length === 1 ? owners[0] : undefined;
  };
  return { apps, resolve };
}

const trigrams = (s: string) => new Set(Array.from({ length: Math.max(0, s.length - 2) }, (_, i) => s.slice(i, i + 3)));
const tokens = (s: string) => s.split(/[\s._-]+/).filter(Boolean);

/** How alike two names are; 0 when they share no substring of three characters and no token. */
function likeness(asked: string, name: string): number {
  if (asked.includes(name) || name.includes(asked)) return 100;
  const grams = trigrams(name);
  const words = new Set(tokens(name));
  return tokens(asked).filter(t => words.has(t)).length * 10 + [...trigrams(asked)].filter(g => grams.has(g)).length;
}

function notFound(core: Core, asked: string, apps: Map<string, string[]>): NotFound {
  const key = asked.trim().toLowerCase();
  const suggestions = key === '' ? [] : [...apps]
    .map(([slug, known]) => ({ slug, score: Math.max(...known.map(n => likeness(key, n))) }))
    .filter(s => s.score > 0)
    .sort((a, b) => b.score - a.score)
    .slice(0, 5)
    .map(s => s.slug);
  return { found: false, asked, suggestions, notes: notes(core) };
}

export function listApps(core: Core): {
  apps: { name: string; description?: string; owners: string[] }[]; notes: string[];
} {
  return snapshot(core, () => {
    const apps = core.db.prepare('SELECT data FROM apps ORDER BY slug').all().map(row => {
      const { name, description, owners } = JSON.parse(row.data as string) as App;
      return { name, ...(description && { description }), owners };
    });
    return { apps, notes: notes(core) };
  });
}

export function getApp(core: Core, name: string): { found: true; app: App; notes: string[] } | NotFound {
  return snapshot(core, () => {
    const { apps, resolve } = names(core);
    const slug = resolve(name);
    if (!slug) return notFound(core, name, apps);
    const row = core.db.prepare('SELECT data FROM apps WHERE slug = ?').get(slug)!;
    return { found: true, app: JSON.parse(row.data as string) as App, notes: notes(core) };
  });
}

type Links = { found: true; app: string; links: LinkRow[]; notes: string[] } | NotFound;

export function appLinks(core: Core, name: string, direction: 'in' | 'out' | 'both'): Links {
  return snapshot(core, () => readLinks(core, name, direction));
}

function readLinks(core: Core, name: string, direction: 'in' | 'out' | 'both'): Links {
  const { apps, resolve } = names(core);
  const app = resolve(name);
  if (!app) return notFound(core, name, apps);
  // A link may name its target by alias, so both ends are resolved before they are compared.
  const canonical = (end: string) => resolve(end) ?? end;
  const wanted = (from: string, to: string) =>
    (direction !== 'in' && from === app) || (direction !== 'out' && to === app);

  const rows: LinkRow[] = [];
  const fromFiles = new Map<string, LinkRow[]>();
  for (const row of core.db.prepare('SELECT src, dst, data FROM links').all()) {
    const from = row.src as string;
    const to = canonical(row.dst as string);
    if (!wanted(from, to)) continue;
    const { to: _, ...link } = JSON.parse(row.data as string) as Link;
    const out: LinkRow = { from, to, origin: 'file', ...link };
    rows.push(out);
    const key = JSON.stringify([from, to, link.type]);
    fromFiles.set(key, [...fromFiles.get(key) ?? [], out]);
  }

  for (const row of core.db.prepare('SELECT src, dst, type, via, evidence FROM graph_links').all()) {
    const from = canonical(row.src as string);
    const to = canonical(row.dst as string);
    if (!wanted(from, to)) continue;
    const type = row.type as string;
    const via = row.via as string;
    const evidence = JSON.parse(row.evidence as string) as Evidence[];
    const same = fromFiles.get(JSON.stringify([from, to, type]));
    if (!same) {
      rows.push({ from, to, type, ...(via && { via }), origin: 'graph', by: 'scanner', status: 'current', evidence, skills: [] });
      continue;
    }
    const target = same.find(r => r.via === via) ?? same[0];
    for (const e of evidence) {
      if (!target.evidence.some(t => t.repo === e.repo && t.path === e.path && t.line === e.line)) target.evidence.push(e);
    }
  }

  const order = (r: LinkRow) => `${r.from}\0${r.to}\0${r.type}\0${r.via ?? ''}`;
  rows.sort((a, b) => order(a) < order(b) ? -1 : 1);
  const shared = core.db.prepare(
    'SELECT 1 FROM apps a JOIN apps b ON a.repo = b.repo AND a.slug <> b.slug WHERE a.slug = ?').get(app);
  return {
    found: true, app, links: rows,
    notes: [...notes(core), ...(shared ? ['calls between apps in the same repo are not detected in the code'] : [])],
  };
}

function snippet(body: string, words: string[]): string {
  const lower = body.toLowerCase();
  const at = words.map(w => lower.indexOf(w.toLowerCase())).find(i => i >= 0) ?? 0;
  const start = Math.max(0, at - 60);
  return body.slice(start, start + 160).replace(/\s+/g, ' ').trim();
}

export function search(core: Core, query: string): { hits: Hit[]; notes: string[] } {
  return snapshot(core, () => ({ hits: matches(core, query), notes: notes(core) }));
}

function matches(core: Core, query: string): Hit[] {
  const words = query.replaceAll('\0', ' ').split(/\s+/).filter(Boolean);
  if (words.length === 0) return [];
  const select = 'SELECT ref, kind, title, body FROM docs_fts WHERE';
  let rows;
  // The trigram index cannot MATCH anything shorter than three characters.
  if (words.every(w => [...w].length >= 3)) {
    const match = words.map(w => `"${w.replaceAll('"', '""')}"`).join(' ');
    rows = core.db.prepare(`${select} docs_fts MATCH ? ORDER BY bm25(docs_fts, 0, 0, 10, 1), ref LIMIT 20`).all(match);
  } else {
    const patterns = words.map(w => `%${w.replace(/[\\%_]/g, '\\$&')}%`);
    const where = words.map(() => "(title LIKE ? ESCAPE '\\' OR body LIKE ? ESCAPE '\\')").join(' AND ');
    rows = core.db.prepare(`${select} ${where} ORDER BY (title LIKE ? ESCAPE '\\') DESC, ref LIMIT 20`)
      .all(...patterns.flatMap(p => [p, p]), patterns[0]);
  }
  return rows.map(r => ({
    kind: r.kind as Hit['kind'], ref: r.ref as string, title: r.title as string,
    snippet: snippet(r.body as string, words),
  }));
}
