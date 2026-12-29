/** Turns what someone typed into an app slug, or into suggestions. */
import type { ContextIndex } from '../store/context-index.ts';
import { indexNotes } from './index-notes.ts';

const MAX_SUGGESTIONS = 5;
const SUBSTRING_SCORE = 100;
const SHARED_TOKEN_SCORE = 10;
const TOKEN_SEPARATOR = /[\s._-]+/;

export type NotFound = { found: false; asked: string; suggestions: string[]; notes: string[] };
export interface AppNames {
  /** Case-insensitive: slug first, then an alias only one app has. */
  resolve(name: string): string | undefined;
  /** The closest slugs to a name that did not resolve. */
  suggest(asked: string): string[];
}

const normalize = (name: string): string => name.trim().toLowerCase();
const trigrams = (text: string) =>
  new Set(Array.from({ length: Math.max(0, text.length - 2) }, (_, i) => text.slice(i, i + 3)));
const tokens = (text: string) => text.split(TOKEN_SEPARATOR).filter(Boolean);

/** How alike two names are; 0 when they share no substring of three characters and no token. */
function likeness(asked: string, name: string): number {
  if (asked.includes(name) || name.includes(asked)) return SUBSTRING_SCORE;
  const nameTrigrams = trigrams(name);
  const nameTokens = new Set(tokens(name));
  const sharedTokens = tokens(asked).filter(t => nameTokens.has(t)).length;
  const sharedTrigrams = [...trigrams(asked)].filter(g => nameTrigrams.has(g)).length;
  return sharedTokens * SHARED_TOKEN_SCORE + sharedTrigrams;
}

export function loadAppNames({ db }: ContextIndex): AppNames {
  /** Every slug with all the names it answers to. */
  const namesBySlug = new Map<string, string[]>(
    db.prepare('SELECT slug FROM apps ORDER BY slug').all().map(r => [r.slug as string, [r.slug as string]]),
  );
  const slugsByAlias = new Map<string, string[]>();
  for (const { alias, slug } of db.prepare('SELECT alias, slug FROM aliases').all() as
    { alias: string; slug: string }[]) {
    namesBySlug.get(slug)!.push(alias);
    slugsByAlias.set(alias, [...slugsByAlias.get(alias) ?? [], slug]);
  }

  return {
    resolve(name) {
      const key = normalize(name);
      if (namesBySlug.has(key)) return key;
      const slugs = slugsByAlias.get(key);
      return slugs?.length === 1 ? slugs[0] : undefined;
    },
    suggest(asked) {
      const key = normalize(asked);
      if (key === '') return [];
      return [...namesBySlug]
        .map(([slug, known]) => ({ slug, score: Math.max(...known.map(name => likeness(key, name))) }))
        .filter(candidate => candidate.score > 0)
        .sort((a, b) => b.score - a.score)
        .slice(0, MAX_SUGGESTIONS)
        .map(candidate => candidate.slug);
    },
  };
}

export function appNotFound(index: ContextIndex, asked: string, names: AppNames): NotFound {
  return { found: false, asked, suggestions: names.suggest(asked), notes: indexNotes(index) };
}
