import { mkdirSync } from 'node:fs';
import { dirname } from 'node:path';
import { DatabaseSync } from 'node:sqlite';

const SCHEMA_VERSION = '1';

const TABLES = {
  meta: 'CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)',
  apps: 'CREATE TABLE apps (slug TEXT PRIMARY KEY, repo TEXT, file TEXT, data TEXT)',
  aliases: 'CREATE TABLE aliases (alias TEXT, slug TEXT, PRIMARY KEY (alias, slug))',
  links: 'CREATE TABLE links (src TEXT, dst TEXT, type TEXT, via TEXT, data TEXT)',
  graph_links: 'CREATE TABLE graph_links (src TEXT, dst TEXT, type TEXT, via TEXT, evidence TEXT)',
  connections: 'CREATE TABLE connections (app TEXT, role TEXT, "use" TEXT, kind TEXT, data TEXT)',
  problems: 'CREATE TABLE problems (file TEXT, message TEXT)',
  docs_fts: "CREATE VIRTUAL TABLE docs_fts USING fts5(ref UNINDEXED, kind UNINDEXED, title, body, tokenize='trigram')",
};

export function transaction<T>(db: DatabaseSync, work: () => T): T {
  db.exec('BEGIN IMMEDIATE');
  try {
    const result = work();
    db.exec('COMMIT');
    return result;
  } catch (e) {
    if (db.isTransaction) db.exec('ROLLBACK');
    throw e;
  }
}

export function getMeta(db: DatabaseSync, key: string): string | undefined {
  return db.prepare('SELECT value FROM meta WHERE key = ?').get(key)?.value as string | undefined;
}

export function setMeta(db: DatabaseSync, key: string, value: string): void {
  db.prepare('INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)').run(key, value);
}

function isCurrent(db: DatabaseSync): boolean {
  return db.prepare("SELECT 1 FROM sqlite_master WHERE name = 'meta'").get() !== undefined
    && getMeta(db, 'schema_version') === SCHEMA_VERSION;
}

/** Opens the index, creating it, or rebuilding it when it was written by another schema version. */
export function openDb(file: string, busyTimeoutMs = 5000): DatabaseSync {
  mkdirSync(dirname(file), { recursive: true });
  const db = new DatabaseSync(file);
  db.exec(`PRAGMA busy_timeout = ${busyTimeoutMs}; PRAGMA journal_mode = WAL`);
  if (!isCurrent(db)) {
    transaction(db, () => {
      if (isCurrent(db)) return; // another process got here first
      for (const [name, create] of Object.entries(TABLES)) db.exec(`DROP TABLE IF EXISTS ${name}; ${create}`);
      setMeta(db, 'schema_version', SCHEMA_VERSION);
    });
  }
  return db;
}
