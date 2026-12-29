/** One `{ do, skill, when }` entry, wherever it is listed. */
import { NAME_PATTERN } from '../constants.ts';
import { fail, readMap, readString } from './fields.ts';
import type { EdgeSkill } from './model.ts';

export function parseEdgeSkill(value: unknown, field: string): EdgeSkill {
  const raw = readMap(value, field);
  const skill = readString(raw.skill, `${field}.skill`);
  // It becomes a path segment under `skills/`.
  if (!NAME_PATTERN.test(skill)) fail(`${field}.skill`, `must match ${NAME_PATTERN.source}`);
  return { do: readString(raw.do, `${field}.do`), skill, when: readString(raw.when, `${field}.when`) };
}
