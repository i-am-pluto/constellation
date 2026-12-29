/** Changing the roles. Connections using a renamed or removed role move with the change. */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { isSeq, isMap } from 'yaml';
import {
  AGENTS_DIR, APPS_DIR, CLI_NAME, KINDS, MARKDOWN_EXT, PLUGINS_DIR, SKILL_FILE, SKILLS_DIR, type Kind,
} from '../constants.ts';
import { listContextMarkdown } from '../context/files.ts';
import type { Entry, Role } from '../context/model.ts';
import { parseApp } from '../context/parse-app.ts';
import { readRoles, writeRoles } from '../context/roles.ts';
import { findItem, locateEntry, type LocatedEntry } from '../context/items.ts';
import { listKey } from '../context/parse-entry.ts';
import { assertEntryName } from '../context/workspace-list.ts';
import { editFrontmatter } from '../context/yaml.ts';
import { writeFileAtomically } from '../shared/write-file.ts';
import type { ContextIndex } from '../store/context-index.ts';
import { transaction } from '../store/database.ts';

export interface RoleUse extends Pick<Role, 'name' | 'description'> {
  skills: LocatedEntry[]; agents?: LocatedEntry[]; plugins?: LocatedEntry[]; used_by: string[];
}
export interface RoleChange { roles: Role[]; moved?: string[] }

interface AppRoles { file: string; app: string; roles: string[] }

/** Unreadable app files are left alone; `cstl check` reports them. */
function readAppRoles(contextDir: string): AppRoles[] {
  return listContextMarkdown(contextDir, APPS_DIR).flatMap(file => {
    try {
      const { name, connections } = parseApp(file, readFileSync(join(contextDir, file), 'utf8'));
      return [{ file, app: name, roles: connections.map(connection => connection.role) }];
    } catch {
      return [];
    }
  });
}

const appsUsing = (contextDir: string, role: string): AppRoles[] =>
  readAppRoles(contextDir).filter(app => app.roles.includes(role));

function replaceRole(contextDir: string, apps: AppRoles[], from: string, to: string): void {
  for (const { file } of apps) {
    const path = join(contextDir, file);
    writeFileAtomically(path, editFrontmatter(readFileSync(path, 'utf8'), document => {
      const connections = document.get('connections');
      if (!isSeq(connections)) return;
      for (const connection of connections.items) {
        if (isMap(connection) && connection.get('role') === from) connection.set('role', to);
      }
    }));
  }
}

function requireRole(roles: Role[], name: string): Role {
  const role = roles.find(candidate => candidate.name === name);
  if (!role) throw new Error(`no role "${name}". Run: ${CLI_NAME} roles`);
  return role;
}

function assertNewName(roles: Role[], name: string): void {
  assertEntryName(name, 'role name');
  if (roles.some(role => role.name === name)) throw new Error(`role "${name}" already exists`);
}

/** Reads the roles, lets `change` edit them and writes them back, one writer at a time. */
function editRoles(index: ContextIndex, change: (roles: Role[]) => RoleChange): RoleChange {
  return transaction(index.db, () => {
    const result = change(readRoles(index.contextDir));
    writeRoles(index.contextDir, result.roles);
    return result;
  });
}

/** Every role, where what it lists is, and the apps that have a connection for it. */
export function listRoles({ contextDir }: ContextIndex): { roles: RoleUse[] } {
  const apps = readAppRoles(contextDir);
  return {
    roles: readRoles(contextDir).map(role => {
      const found: RoleUse = {
        name: role.name, ...(role.description && { description: role.description }), skills: [],
        used_by: apps.filter(app => app.roles.includes(role.name)).map(app => app.app),
      };
      for (const kind of KINDS) {
        const entries = role[listKey(kind)];
        if (entries) found[listKey(kind)] = entries.map(entry => locateEntry(contextDir, kind, entry));
      }
      return found;
    }),
  };
}

export function addRole(index: ContextIndex, name: string, description?: string): RoleChange {
  return editRoles(index, roles => {
    assertNewName(roles, name);
    return { roles: [...roles, { name, ...(description && { description }), skills: [] }] };
  });
}

/** An empty description removes it. */
export function describeRole(index: ContextIndex, name: string, description: string): RoleChange {
  return editRoles(index, roles => {
    const current = requireRole(roles, name);
    const { description: _, ...rest } = current;
    return { roles: roles.map(role => role === current ? { ...rest, ...(description && { description }) } : role) };
  });
}

export function renameRole(index: ContextIndex, from: string, to: string): RoleChange {
  return editRoles(index, roles => {
    const current = requireRole(roles, from);
    assertNewName(roles, to);
    const apps = appsUsing(index.contextDir, from);
    replaceRole(index.contextDir, apps, from, to);
    return { roles: roles.map(r => r === current ? { ...r, name: to } : r), moved: apps.map(app => app.app) };
  });
}

/** A role that apps still use needs `to`, the role their connections take. */
export function removeRole(index: ContextIndex, name: string, to?: string): RoleChange {
  return editRoles(index, roles => {
    const current = requireRole(roles, name);
    const remaining = roles.filter(role => role !== current);
    const apps = appsUsing(index.contextDir, name);
    const moved = apps.map(app => app.app);
    if (to !== undefined) {
      requireRole(remaining, to);
      replaceRole(index.contextDir, apps, name, to);
    } else if (moved.length) {
      throw new Error(`role ${name} is used by ${moved.join(', ')}; add --to <role>`);
    }
    return { roles: remaining, moved };
  });
}

function withEntries(roles: Role[], role: Role, kind: Kind, entries: Entry[]): RoleChange {
  const changed: Role = { ...role, [listKey(kind)]: entries };
  // Only `skills` is kept when empty.
  if (!entries.length && kind !== 'skill') delete changed[listKey(kind)];
  return { roles: roles.map(r => r === role ? changed : r) };
}

const expectedFile = (kind: Kind, name: string): string => ({
  skill: join(SKILLS_DIR, name, SKILL_FILE),
  agent: join(AGENTS_DIR, name + MARKDOWN_EXT),
  plugin: join(PLUGINS_DIR, name),
})[kind];

/** Attaching the same item for the same job again replaces its `when`. */
export function attach(index: ContextIndex, name: string, kind: Kind, entry: Entry): RoleChange {
  const item = entry[kind]!;
  if (!findItem(index.contextDir, kind, item)) {
    throw new Error(`no ${kind} "${item}"; write ${join(index.contextDir, expectedFile(kind, item))}`);
  }
  return editRoles(index, roles => {
    const role = requireRole(roles, name);
    const others = (role[listKey(kind)] ?? []).filter(e => e[kind] !== item || e.do !== entry.do);
    return withEntries(roles, role, kind, [...others, entry]);
  });
}

/** Without `job`, every entry of the item goes. */
export function detach(index: ContextIndex, name: string, kind: Kind, item: string, job?: string): RoleChange {
  return editRoles(index, roles => {
    const role = requireRole(roles, name);
    const entries = role[listKey(kind)] ?? [];
    const kept = entries.filter(e => e[kind] !== item || (job !== undefined && e.do !== job));
    if (kept.length === entries.length) throw new Error(`role ${name} has no ${kind} "${item}"`);
    return withEntries(roles, role, kind, kept);
  });
}
