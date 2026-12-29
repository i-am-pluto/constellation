/** What connections can be for, as `roles` in workspace.yml: a name, or `{ name, description, skills }`. */
import { DEFAULT_ROLES } from '../constants.ts';
import { copyIfPresent, readList, readString } from './fields.ts';
import type { Role, Workspace } from './model.ts';
import { parseEdgeSkill } from './parse-skill.ts';
import { assertEntryName, parseEntries, readWorkspace, writeWorkspaceList } from './workspace-list.ts';

const SECTION = 'roles';

/** Undefined when the workspace does not define its roles. */
export const parseRoles = (value: unknown): Role[] | undefined =>
  parseEntries(value, SECTION, (raw, name, field) => {
    assertEntryName(name, `${field}.name`);
    const role: Role = { name, skills: readList(raw.skills, `${field}.skills`, parseEdgeSkill) };
    copyIfPresent(role, raw, 'description', `${field}.`, readString);
    return role;
  });

export const connectionRoles = (workspace: Workspace): Role[] =>
  workspace.roles ?? DEFAULT_ROLES.map(role => ({ ...role, skills: [] }));

export const readRoles = (contextDir: string): Role[] => connectionRoles(readWorkspace(contextDir));

/** A role that says nothing beyond its name is written as the name. */
function toEntry({ name, description, skills }: Role): unknown {
  if (!description && !skills.length) return name;
  return { name, ...(description && { description }), ...(skills.length && { skills }) };
}

export const writeRoles = (contextDir: string, roles: Role[]): void =>
  writeWorkspaceList(contextDir, SECTION, roles.map(toEntry));
