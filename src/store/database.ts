/** SQLite plumbing: schema, transactions and the key/value `meta` table. */
import { mkdirSync } from 'node:fs';
import { dirname } from 'node:path';
import { DatabaseSync } from 'node:sqlite';

const SCHEMA_VERSION = '1';
const BUSY_TIMEOUT_MS = 5000;

export const META_KEYS = {
  schemaVersion: 'schema_version',
  context: 'context',
  fingerprint: 'fingerprint',
  graphIndexedAt: 'graph_indexed_at',
} as const;

const TABLES = {
  meta: 'CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)',
  apps: 'CREATE TABLE apps (slug TEXT PRIMARY KEY, repo TEXT, file TEXT, data TEXT)',
  aliases: 'CREATE TABLE aliases (alias TEXT, slug TEXT, PRIMARY KEY (alias, slug))',
  links: 'CREATE TABLE links (src TEXT, dst TEXT, type TEXT, via TEXT, data TEXT)',
  graph_links: 'CREATE TABLE graph_links (src TEXT, dst TEXT, type TEXT, via TEXT, evidence TEXT)',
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

/** Runs several reads against one state of the database, so a write in another process cannot split them. */
export function readSnapshot<T>(db: DatabaseSync, read: () => T): T {
  db.exec('BEGIN');
  try {
    return read();
  } finally {
    db.exec('COMMIT');
  }
}

export function getMeta(db: DatabaseSync, key: string): string | undefined {
  return db.prepare('SELECT value FROM meta WHERE key = ?').get(key)?.value as string | undefined;
}

export function setMeta(db: DatabaseSync, key: string, value: string): void {
  db.prepare('INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)').run(key, value);
}

export function deleteMeta(db: DatabaseSync, key: string): void {
  db.prepare('DELETE FROM meta WHERE key = ?').run(key);
}

function hasCurrentSchema(db: DatabaseSync): boolean {
  return db.prepare("SELECT 1 FROM sqlite_master WHERE name = 'meta'").get() !== undefined
    && getMeta(db, META_KEYS.schemaVersion) === SCHEMA_VERSION;
}

function recreateSchema(db: DatabaseSync): void {
  for (const [name, create] of Object.entries(TABLES)) db.exec(`DROP TABLE IF EXISTS ${name}; ${create}`);
  setMeta(db, META_KEYS.schemaVersion, SCHEMA_VERSION);
}

/** Opens the database, creating it, or rebuilding it when it was written by another schema version. */
export function openDatabase(file: string): DatabaseSync {
  mkdirSync(dirname(file), { recursive: true });
  const db = new DatabaseSync(file);
  db.exec(`PRAGMA busy_timeout = ${BUSY_TIMEOUT_MS}; PRAGMA journal_mode = WAL`);
  if (!hasCurrentSchema(db)) {
    transaction(db, () => {
      if (!hasCurrentSchema(db)) recreateSchema(db); // unless another process got here first
    });
  }
  return db;
}
