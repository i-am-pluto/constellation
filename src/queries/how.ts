/** How an app reaches a thing: the edges behind a role or a linked app, each with the skills to read first. */
import { KINDS } from '../constants.ts';
import type { Attachments, Connection, Entry, Workspace } from '../context/model.ts';
import { listKey } from '../context/parse-entry.ts';
import { tryReadWorkspace } from '../context/repos.ts';
import { connectionRoles } from '../context/roles.ts';
import { locateEntry, type LocatedEntry } from '../context/items.ts';
import type { ContextIndex } from '../store/context-index.ts';
import { readSnapshot } from '../store/database.ts';
import { collectLinks, linkNotes, type LinkRow } from './app-links.ts';
import { appNotFound, loadAppNames, type NotFound } from './app-names.ts';
import { getStoredApp } from './apps.ts';

const BROKEN_WORKSPACE_NOTE = 'workspace.yml cannot be read: what connectors and roles list is missing';

type Source = 'edge' | 'connector' | 'role';
export type HowEntry = LocatedEntry & { source: Source };
type HowLists = { skills: HowEntry[]; agents?: HowEntry[]; plugins?: HowEntry[] };
export type Match =
  | ({ edge: 'connection' } & Omit<Connection, keyof Attachments>
    & { role_description?: string; connector?: Record<string, unknown> } & HowLists)
  | ({ edge: 'link' } & Omit<LinkRow, keyof Attachments> & HowLists);
export type How =
  | { found: true; app: string; asked: string; matches: Match[]; notes: string[] }
  | { found: false; app: string; asked: string; roles: string[]; links: string[]; notes: string[] }
  | NotFound;

/** In the order given. A later, more general list does not repeat what is already listed for the same job. */
function resolveLists(contextDir: string, lists: [Source, Attachments | undefined][]): HowLists {
  const resolved: HowLists = { skills: [] };
  for (const kind of KINDS) {
    const key = listKey(kind);
    const listed = new Set<string>();
    const entries = lists.flatMap(([source, from]) => {
      const all: Entry[] = from?.[key] ?? [];
      const keys = all.map(entry => JSON.stringify([entry[kind], entry.do]));
      const fresh = all.filter((_, i) => !listed.has(keys[i]));
      for (const seen of keys) listed.add(seen);
      return fresh.map(entry => ({ ...locateEntry(contextDir, kind, entry), source }));
    });
    if (entries.length) resolved[key] = entries;
  }
  return resolved;
}

function toConnectionMatch(contextDir: string, connection: Connection, workspace: Workspace | null): Match {
  const connector = workspace?.connectors[connection.use];
  const { skills: _s, agents: _a, plugins: _p, legacy: _, ...details } = connector ?? { skills: [] };
  const role = workspace && connectionRoles(workspace).find(candidate => candidate.name === connection.role);
  const { skills, agents, plugins, ...connectionFields } = connection;
  return {
    edge: 'connection', ...connectionFields,
    ...(role?.description && { role_description: role.description }),
    ...(Object.keys(details).length && { connector: details }),
    ...resolveLists(contextDir,
      [['edge', { skills, agents, plugins }], ['connector', connector], ['role', role ?? undefined]]),
  };
}

export function how(index: ContextIndex, name: string, target: string): How {
  return readSnapshot(index.db, () => {
    const names = loadAppNames(index);
    const app = names.resolve(name);
    if (!app) return appNotFound(index, name, names);
    const { connections } = getStoredApp(index, app);
    const links = collectLinks(index, names, app, 'out');
    const role = target.toLowerCase();
    // A link may point at something that is not an app file, so the text itself is compared without case too.
    const linked = (names.resolve(target) ?? target).toLowerCase();
    const workspace = tryReadWorkspace(index.contextDir);
    const matches: Match[] = [
      ...connections.filter(c => c.role.toLowerCase() === role)
        .map(c => toConnectionMatch(index.contextDir, c, workspace)),
      ...links.filter(link => link.to.toLowerCase() === linked).map(({ skills, agents, plugins, ...link }): Match =>
        ({ edge: 'link', ...link, ...resolveLists(index.contextDir, [['edge', { skills, agents, plugins }]]) })),
    ];
    const notes = [...linkNotes(index, app), ...(workspace ? [] : [BROKEN_WORKSPACE_NOTE])];
    if (matches.length) return { found: true, app, asked: target, matches, notes };
    const roles = [...new Set(connections.map(c => c.role))];
    return { found: false, app, asked: target, roles, links: [...new Set(links.map(l => l.to))], notes };
  });
}
