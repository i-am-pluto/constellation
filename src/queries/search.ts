/** Full text search over apps, decisions and tasks. */
import type { NoteKind } from '../context/model.ts';
import type { ContextIndex } from '../store/context-index.ts';
import { readSnapshot } from '../store/database.ts';
import { indexNotes } from './index-notes.ts';

const MAX_HITS = 20;
/** The trigram index cannot MATCH anything shorter. */
const MIN_MATCH_LENGTH = 3;
const SNIPPET_LEAD = 60;
const SNIPPET_LENGTH = 160;
const SELECT_DOCS = 'SELECT ref, kind, title, body FROM docs_fts WHERE';
const LIKE_ESCAPE = "ESCAPE '\\'";

export interface Hit { kind: 'app' | NoteKind; ref: string; title: string; snippet: string }

function snippet(body: string, words: string[]): string {
  const lower = body.toLowerCase();
  const firstMatch = words.map(word => lower.indexOf(word.toLowerCase())).find(i => i >= 0) ?? 0;
  const start = Math.max(0, firstMatch - SNIPPET_LEAD);
  return body.slice(start, start + SNIPPET_LENGTH).replace(/\s+/g, ' ').trim();
}

/** Ranked by relevance, with the title weighted over the body. */
function matchByTrigram({ db }: ContextIndex, words: string[]) {
  const match = words.map(word => `"${word.replaceAll('"', '""')}"`).join(' ');
  return db.prepare(`${SELECT_DOCS} docs_fts MATCH ? ORDER BY bm25(docs_fts, 0, 0, 10, 1), ref LIMIT ${MAX_HITS}`)
    .all(match);
}

/** For short words: every word in the title or body, title matches of the first word first. */
function matchBySubstring({ db }: ContextIndex, words: string[]) {
  const patterns = words.map(word => `%${word.replace(/[\\%_]/g, '\\$&')}%`);
  const where = words.map(() => `(title LIKE ? ${LIKE_ESCAPE} OR body LIKE ? ${LIKE_ESCAPE})`).join(' AND ');
  return db.prepare(`${SELECT_DOCS} ${where} ORDER BY (title LIKE ? ${LIKE_ESCAPE}) DESC, ref LIMIT ${MAX_HITS}`)
    .all(...patterns.flatMap(pattern => [pattern, pattern]), patterns[0]);
}

function findHits(index: ContextIndex, query: string): Hit[] {
  const words = query.replaceAll('\0', ' ').split(/\s+/).filter(Boolean);
  if (words.length === 0) return [];
  const canUseTrigrams = words.every(word => [...word].length >= MIN_MATCH_LENGTH);
  const rows = canUseTrigrams ? matchByTrigram(index, words) : matchBySubstring(index, words);
  return rows.map(row => ({
    kind: row.kind as Hit['kind'],
    ref: row.ref as string,
    title: row.title as string,
    snippet: snippet(row.body as string, words),
  }));
}

export function search(index: ContextIndex, query: string): { hits: Hit[]; notes: string[] } {
  return readSnapshot(index.db, () => ({ hits: findHits(index, query), notes: indexNotes(index) }));
}
