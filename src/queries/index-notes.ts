/** Caveats attached to every answer. */
import { CLI_NAME } from '../constants.ts';
import type { ContextIndex } from '../store/context-index.ts';
import { getMeta, META_KEYS } from '../store/database.ts';

export function indexNotes({ db }: ContextIndex): string[] {
  const notes: string[] = [];
  const badFiles = db.prepare('SELECT COUNT(DISTINCT file) AS n FROM problems').get()!.n as number;
  if (badFiles) notes.push(`${badFiles} files have errors; run ${CLI_NAME} check`);
  if (!getMeta(db, META_KEYS.graphIndexedAt)) {
    notes.push(`code graph never indexed; run ${CLI_NAME} graph index`);
  }
  return notes;
}
