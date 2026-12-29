/** What calls an app and what it calls: the links written in files, merged with those found in code. */
import type { Direction } from '../constants.ts';
import type { EdgeSkill, Evidence, Link, Origin } from '../context/model.ts';
import type { ContextIndex } from '../store/context-index.ts';
import { readSnapshot } from '../store/database.ts';
import { readGraphLinks, type GraphLink } from '../store/graph-links.ts';
import { appNotFound, loadAppNames, type AppNames, type NotFound } from './app-names.ts';
import { indexNotes } from './index-notes.ts';

const SHARED_REPO_NOTE = 'calls between apps in the same repo are not detected in the code';

export interface LinkRow extends Origin {
  from: string; to: string; type: string; via?: string; origin: 'file' | 'graph'; skills: EdgeSkill[];
}
export type AppLinks = { found: true; app: string; links: LinkRow[]; notes: string[] } | NotFound;

type IsWanted = (from: string, to: string) => boolean;
/** A link may name its target by alias, so both ends are resolved before they are compared. */
type Canonical = (end: string) => string;

const linkKey = (from: string, to: string, type: string) => JSON.stringify([from, to, type]);
const sortKey = (row: LinkRow) => `${row.from}\0${row.to}\0${row.type}\0${row.via ?? ''}`;
const isSameEvidence = (a: Evidence, b: Evidence) => a.repo === b.repo && a.path === b.path && a.line === b.line;

function readFileLinks({ db }: ContextIndex, canonical: Canonical, isWanted: IsWanted): LinkRow[] {
  return db.prepare('SELECT src, dst, data FROM links').all().flatMap((row): LinkRow[] => {
    const from = row.src as string;
    const to = canonical(row.dst as string);
    if (!isWanted(from, to)) return [];
    const { to: _, ...link } = JSON.parse(row.data as string) as Link;
    return [{ from, to, origin: 'file', ...link }];
  });
}

function toGraphRow({ type, via, evidence }: GraphLink, from: string, to: string): LinkRow {
  return {
    from, to, type, ...(via && { via }),
    origin: 'graph', by: 'scanner', status: 'current', evidence, skills: [],
  };
}

function addEvidence(row: LinkRow, found: Evidence[]): void {
  for (const evidence of found) {
    if (!row.evidence.some(known => isSameEvidence(known, evidence))) row.evidence.push(evidence);
  }
}

/** A code link that a file already states adds its evidence to that row; any other becomes its own row. */
function mergeGraphLinks(
  fileRows: LinkRow[], graphLinks: GraphLink[], canonical: Canonical, isWanted: IsWanted,
): LinkRow[] {
  const fileRowsByKey = Map.groupBy(fileRows, row => linkKey(row.from, row.to, row.type));
  const rows = [...fileRows];
  for (const link of graphLinks) {
    const from = canonical(link.src);
    const to = canonical(link.dst);
    if (!isWanted(from, to)) continue;
    const stated = fileRowsByKey.get(linkKey(from, to, link.type));
    if (!stated) rows.push(toGraphRow(link, from, to));
    else addEvidence(stated.find(row => row.via === link.via) ?? stated[0], link.evidence);
  }
  return rows;
}

function sharesRepo({ db }: ContextIndex, slug: string): boolean {
  return db.prepare('SELECT 1 FROM apps a JOIN apps b ON a.repo = b.repo AND a.slug <> b.slug WHERE a.slug = ?')
    .get(slug) !== undefined;
}

/** What an answer about an app's links may be missing. */
export const linkNotes = (index: ContextIndex, app: string): string[] =>
  [...indexNotes(index), ...(sharesRepo(index, app) ? [SHARED_REPO_NOTE] : [])];

export function collectLinks(index: ContextIndex, names: AppNames, app: string, direction: Direction): LinkRow[] {
  const canonical: Canonical = end => names.resolve(end) ?? end;
  const isWanted: IsWanted = (from, to) =>
    (direction !== 'in' && from === app) || (direction !== 'out' && to === app);
  const fileRows = readFileLinks(index, canonical, isWanted);
  const rows = mergeGraphLinks(fileRows, readGraphLinks(index.db), canonical, isWanted);
  return rows.sort((a, b) => sortKey(a) < sortKey(b) ? -1 : 1);
}

export function appLinks(index: ContextIndex, name: string, direction: Direction): AppLinks {
  return readSnapshot(index.db, () => {
    const names = loadAppNames(index);
    const app = names.resolve(name);
    if (!app) return appNotFound(index, name, names);
    const links = collectLinks(index, names, app, direction);
    return { found: true, app, links, notes: linkNotes(index, app) };
  });
}
