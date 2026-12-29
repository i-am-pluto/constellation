/** The skill folders of a context repo, `skills/<name>/SKILL.md`. */
import { existsSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { SKILL_FILE, SKILLS_DIR, WORKSPACE_FILE } from '../constants.ts';
import type { Context } from './load.ts';
import type { EdgeSkill, Problem } from './model.ts';

/** Absolute path of a skill's file, or null when there is none. */
export function skillFile(contextDir: string, name: string): string | null {
  const file = resolve(contextDir, SKILLS_DIR, name, SKILL_FILE);
  return existsSync(file) ? file : null;
}

export type LocatedSkill = EdgeSkill & ({ path: string } | { missing: true });

export function locateSkill(contextDir: string, skill: EdgeSkill): LocatedSkill {
  const path = skillFile(contextDir, skill.skill);
  return { ...skill, ...(path ? { path } : { missing: true as const }) };
}

/** Listed skills that have no file, once for each file that lists them. */
export function missingSkills(contextDir: string, { workspace, apps }: Context): Problem[] {
  const listed: [file: string, skills: EdgeSkill[]][] = [
    [WORKSPACE_FILE, [...Object.values(workspace.connectors), ...workspace.roles ?? []].flatMap(x => x.skills)],
    ...apps.map((app): [string, EdgeSkill[]] =>
      [app.file, [...app.links, ...app.connections].flatMap(edge => edge.skills)]),
  ];
  return listed.flatMap(([file, skills]) => [...new Set(skills.map(s => s.skill))]
    .filter(name => !skillFile(contextDir, name))
    .map(name => ({ file, message: `skill "${name}" has no ${join(SKILLS_DIR, name, SKILL_FILE)}` })));
}
