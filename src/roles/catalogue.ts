/** Changing the roles. Connections using a renamed or removed role move with the change. */
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { isSeq, isMap } from 'yaml';
import { APPS_DIR, CLI_NAME, SKILL_FILE, SKILLS_DIR } from '../constants.ts';
import { listContextMarkdown } from '../context/files.ts';
import type { Role } from '../context/model.ts';
import { parseApp } from '../context/parse-app.ts';
import { readRoles, writeRoles } from '../context/roles.ts';
import { locateSkill, skillFile, type LocatedSkill } from '../context/skills.ts';
import { assertEntryName } from '../context/workspace-list.ts';
import { editFrontmatter } from '../context/yaml.ts';
import { writeFileAtomically } from '../shared/write-file.ts';
import type { ContextIndex } from '../store/context-index.ts';
import { transaction } from '../store/database.ts';

export interface RoleUse extends Omit<Role, 'skills'> { skills: LocatedSkill[]; used_by: string[] }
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

/** Every role, where its skills are and the apps that have a connection for it. */
export function listRoles({ contextDir }: ContextIndex): { roles: RoleUse[] } {
  const apps = readAppRoles(contextDir);
  return {
    roles: readRoles(contextDir).map(role => ({
      ...role, skills: role.skills.map(skill => locateSkill(contextDir, skill)),
      used_by: apps.filter(app => app.roles.includes(role.name)).map(app => app.app),
    })),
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

const withSkills = (roles: Role[], role: Role, skills: Role['skills']): RoleChange =>
  ({ roles: roles.map(r => r === role ? { ...role, skills } : r) });

/** Attaching the same skill for the same job again replaces its `when`. */
export function attachSkill(index: ContextIndex, name: string, skill: Role['skills'][number]): RoleChange {
  if (!skillFile(index.contextDir, skill.skill)) {
    throw new Error(`no skill "${skill.skill}"; write ${join(index.contextDir, SKILLS_DIR, skill.skill, SKILL_FILE)}`);
  }
  return editRoles(index, roles => {
    const role = requireRole(roles, name);
    const others = role.skills.filter(s => s.skill !== skill.skill || s.do !== skill.do);
    return withSkills(roles, role, [...others, skill]);
  });
}

/** Without `job`, every entry of the skill goes. */
export function detachSkill(index: ContextIndex, name: string, skill: string, job?: string): RoleChange {
  return editRoles(index, roles => {
    const role = requireRole(roles, name);
    const kept = role.skills.filter(s => s.skill !== skill || (job !== undefined && s.do !== job));
    if (kept.length === role.skills.length) throw new Error(`role ${name} has no skill "${skill}"`);
    return withSkills(roles, role, kept);
  });
}
