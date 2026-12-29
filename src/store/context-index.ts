/** A context repo together with its open search index. */
import { realpathSync } from 'node:fs';
import type { DatabaseSync } from 'node:sqlite';
import { databasePath } from '../context/locations.ts';
import { deleteMeta, getMeta, META_KEYS, openDatabase, setMeta, transaction } from './database.ts';

export interface ContextIndex { db: DatabaseSync; contextDir: string }

/** `CSTL_DB` can be shared by several contexts; graph links belong to the one that indexed them. */
function claimDatabase(db: DatabaseSync, contextDir: string): void {
  const context = realpathSync(contextDir);
  if (getMeta(db, META_KEYS.context) === context) return;
  transaction(db, () => {
    db.exec('DELETE FROM graph_links');
    deleteMeta(db, META_KEYS.graphIndexedAt);
    deleteMeta(db, META_KEYS.fingerprint);
    setMeta(db, META_KEYS.context, context);
  });
}

export function openContextIndex(contextDir: string, env: NodeJS.ProcessEnv = process.env): ContextIndex {
  const db = openDatabase(databasePath(contextDir, env));
  claimDatabase(db, contextDir);
  return { db, contextDir };
}
