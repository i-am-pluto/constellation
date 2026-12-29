/** Small transformations of the previous graph's free-form values. */
import type { Evidence } from '../../context/model.ts';

export type Props = Record<string, unknown>;

/** Strictly `path:line`: a URL or `path:line:column` must not turn into a citation. */
const PATH_AND_LINE = /^([^:\s]+):([1-9]\d*)$/;

export const nonEmptyString = (value: unknown): string | undefined =>
  typeof value === 'string' && value ? value : undefined;

export const without = (props: Props, ...keys: string[]): Props =>
  Object.fromEntries(Object.entries(props).filter(([key]) => !keys.includes(key)));

export const hasKeys = (props: Props): boolean => Object.keys(props).length > 0;

/** Edge details that the record it becomes has no field for. */
export function legacyDetails(info: string | undefined, props: Props): { legacy_info?: string; legacy_props?: Props } {
  return { ...(info && { legacy_info: info }), ...(hasKeys(props) && { legacy_props: props }) };
}

/** Keeps what the record's own `name` and `legacy` fields would overwrite. */
export function preserveReservedKeys(props: Props, name?: string): Props {
  return {
    ...without(props, 'name', 'legacy'),
    ...(props.name !== undefined && props.name !== name && { legacy_name: props.name }),
    ...(props.legacy !== undefined && { legacy_legacy: props.legacy }),
  };
}

/** Recorded `path:line` strings become evidence in `repo`; anything else is carried over as it was. */
export function splitEvidence(value: unknown, repo: string | undefined): { evidence: Evidence[]; rest: unknown[] } {
  const evidence: Evidence[] = [];
  const rest: unknown[] = [];
  for (const item of Array.isArray(value) ? value : value === undefined ? [] : [value]) {
    const match = typeof item === 'string' ? PATH_AND_LINE.exec(item) : null;
    if (match && repo) evidence.push({ repo, path: match[1], line: Number(match[2]) });
    else rest.push(item);
  }
  return { evidence, rest };
}

export function appendTo<T>(map: Map<string, T[]>, key: string, value: T): void {
  const list = map.get(key);
  if (list) list.push(value);
  else map.set(key, [value]);
}
