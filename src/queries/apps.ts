import type { App } from '../context/model.ts';
import type { ContextIndex } from '../store/context-index.ts';
import { readSnapshot } from '../store/database.ts';
import { appNotFound, loadAppNames, type NotFound } from './app-names.ts';
import { indexNotes } from './index-notes.ts';

type AppSummary = { name: string; description?: string; owners: string[] };

const parseStoredApp = (row: Record<string, unknown>): App => JSON.parse(row.data as string) as App;

/** `slug` must be one that `loadAppNames` resolved. */
export const getStoredApp = ({ db }: ContextIndex, slug: string): App =>
  parseStoredApp(db.prepare('SELECT data FROM apps WHERE slug = ?').get(slug)!);

export function listApps(index: ContextIndex): { apps: AppSummary[]; notes: string[] } {
  return readSnapshot(index.db, () => {
    const apps = index.db.prepare('SELECT data FROM apps ORDER BY slug').all().map(row => {
      const { name, description, owners } = parseStoredApp(row);
      return { name, ...(description && { description }), owners };
    });
    return { apps, notes: indexNotes(index) };
  });
}

export function getApp(index: ContextIndex, name: string): { found: true; app: App; notes: string[] } | NotFound {
  return readSnapshot(index.db, () => {
    const names = loadAppNames(index);
    const slug = names.resolve(name);
    if (!slug) return appNotFound(index, name, names);
    return { found: true, app: getStoredApp(index, slug), notes: indexNotes(index) };
  });
}
