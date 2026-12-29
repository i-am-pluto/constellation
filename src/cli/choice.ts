/** A value that must be one of a fixed few, as typed on the command line. */
export function parseChoice<T extends string>(value: string, what: string, allowed: readonly T[]): T {
  if (!allowed.includes(value as T)) throw new Error(`${what} must be one of ${allowed.join(', ')}`);
  return value as T;
}
