/** How an app reaches a thing: the edges behind a role or a linked app, each with the skills to read first. */
import type { Connection, EdgeSkill, Workspace } from '../context/model.ts';
import { tryReadWorkspace } from '../context/repos.ts';
import { connectionRoles } from '../context/roles.ts';
import { locateSkill, type LocatedSkill } from '../context/skills.ts';
import type { ContextIndex } from '../store/context-index.ts';
import { readSnapshot } from '../store/database.ts';
import { collectLinks, linkNotes, type LinkRow } from './app-links.ts';
import { appNotFound, loadAppNames, type NotFound } from './app-names.ts';
import { getStoredApp } from './apps.ts';

const BROKEN_WORKSPACE_NOTE = 'workspace.yml cannot be read: connector and role skills are missing';

type Source = 'edge' | 'connector' | 'role';
export type HowSkill = LocatedSkill & { source: Source };
export type Match =
  | ({ edge: 'connection' } & Omit<Connection, 'skills'>
    & { role_description?: string; connector?: Record<string, unknown>; skills: HowSkill[] })
  | ({ edge: 'link' } & Omit<LinkRow, 'skills'> & { skills: HowSkill[] });
export type How =
  | { found: true; app: string; asked: string; matches: Match[]; notes: string[] }
  | { found: false; app: string; asked: string; roles: string[]; links: string[]; notes: string[] }
  | NotFound;

/** In the order given. A later, more general list does not repeat a skill already listed for the same job. */
function resolveSkills(contextDir: string, lists: [Source, EdgeSkill[]][]): HowSkill[] {
  const listed = new Set<string>();
  return lists.flatMap(([source, skills]) => {
    const keys = skills.map(({ skill, do: job }) => JSON.stringify([skill, job]));
    const fresh = skills.filter((_, i) => !listed.has(keys[i]));
    for (const key of keys) listed.add(key);
    return fresh.map(skill => ({ ...locateSkill(contextDir, skill), source }));
  });
}

function toConnectionMatch(contextDir: string, connection: Connection, workspace: Workspace | null): Match {
  const { skills: connectorSkills, legacy: _, ...details } = workspace?.connectors[connection.use] ?? { skills: [] };
  const role = workspace && connectionRoles(workspace).find(candidate => candidate.name === connection.role);
  const { skills, ...connectionFields } = connection;
  return {
    edge: 'connection', ...connectionFields,
    ...(role?.description && { role_description: role.description }),
    ...(Object.keys(details).length && { connector: details }),
    skills: resolveSkills(contextDir,
      [['edge', skills], ['connector', connectorSkills], ['role', role?.skills ?? []]]),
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
      ...links.filter(link => link.to.toLowerCase() === linked).map(({ skills, ...link }): Match =>
        ({ edge: 'link', ...link, skills: resolveSkills(index.contextDir, [['edge', skills]]) })),
    ];
    const notes = [...linkNotes(index, app), ...(workspace ? [] : [BROKEN_WORKSPACE_NOTE])];
    if (matches.length) return { found: true, app, asked: target, matches, notes };
    const roles = [...new Set(connections.map(c => c.role))];
    return { found: false, app, asked: target, roles, links: [...new Set(links.map(l => l.to))], notes };
  });
}
