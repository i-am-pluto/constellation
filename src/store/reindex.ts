/** Copies the context repo's files into the index. */
import type { DatabaseSync } from 'node:sqlite';
import { contextFingerprint } from '../context/files.ts';
import { loadContext, type LoadedApp } from '../context/load.ts';
import type { App, Note, Problem } from '../context/model.ts';
import type { ContextIndex } from './context-index.ts';
import { getMeta, META_KEYS, setMeta, transaction } from './database.ts';

const FILE_TABLES = ['apps', 'aliases', 'links', 'problems', 'docs_fts'];
const INSERT_DOC = 'INSERT INTO docs_fts (ref, kind, title, body) VALUES (?, ?, ?, ?)';

/** Text of an app that search looks at. */
function searchableText(app: App): string {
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

function insertApps(db: DatabaseSync, apps: LoadedApp[]): void {
  const insertApp = db.prepare('INSERT INTO apps VALUES (?, ?, ?, ?)');
  const insertAlias = db.prepare('INSERT OR IGNORE INTO aliases VALUES (?, ?)');
  const insertLink = db.prepare('INSERT INTO links VALUES (?, ?, ?, ?, ?)');
  const insertDoc = db.prepare(INSERT_DOC);
  for (const { file, ...app } of apps) {
    insertApp.run(app.name, app.repo ?? null, file, JSON.stringify(app));
    for (const alias of app.aliases) insertAlias.run(alias.toLowerCase(), app.name);
    for (const link of app.links) {
      insertLink.run(app.name, link.to, link.type, link.via ?? '', JSON.stringify(link));
    }
    insertDoc.run(app.name, 'app', app.name, searchableText(app));
  }
}

function insertNotes(db: DatabaseSync, notes: Note[]): void {
  const insertDoc = db.prepare(INSERT_DOC);
  for (const note of notes) insertDoc.run(note.file, note.kind, note.title, note.body);
}

function insertProblems(db: DatabaseSync, problems: Problem[]): void {
  const insertProblem = db.prepare('INSERT INTO problems VALUES (?, ?)');
  for (const problem of problems) insertProblem.run(problem.file, problem.message);
}

export function reindex({ db, contextDir }: ContextIndex): { apps: number; links: number; problems: number } {
  return transaction(db, () => {
    // Taken before reading, so a file edited meanwhile is picked up next time.
    const fingerprint = contextFingerprint(contextDir);
    const { apps, notes, problems } = loadContext(contextDir);
    for (const table of FILE_TABLES) db.exec(`DELETE FROM ${table}`);
    insertApps(db, apps);
    insertNotes(db, notes);
    insertProblems(db, problems);
    setMeta(db, META_KEYS.fingerprint, fingerprint);
    const links = apps.reduce((total, app) => total + app.links.length, 0);
    return { apps: apps.length, links, problems: problems.length };
  });
}

export function reindexIfStale(index: ContextIndex): void {
  if (getMeta(index.db, META_KEYS.fingerprint) !== contextFingerprint(index.contextDir)) reindex(index);
}
