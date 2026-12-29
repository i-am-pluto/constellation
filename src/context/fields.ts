/** Readers for untrusted YAML values. Messages name the field and never echo its value: it may be a secret. */

export type Raw = Record<string, unknown>;
type Reader<T> = (value: unknown, field: string) => T;

export function fail(field: string, reason: string): never {
  throw new Error(`${field}: ${reason}`);
}

export const isAbsent = (value: unknown): value is null | undefined => value === undefined || value === null;

export function readMap(value: unknown, field: string): Raw {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) fail(field, 'must be a map');
  return value as Raw;
}

export function readList<T>(value: unknown, field: string, readItem: Reader<T>): T[] {
  if (isAbsent(value)) return [];
  if (!Array.isArray(value)) fail(field, 'must be a list');
  return value.map((item, i) => readItem(item, `${field}[${i}]`));
}

export function readString(value: unknown, field: string): string {
  if (typeof value !== 'string' || value === '') {
    fail(field, isAbsent(value) ? 'is required' : 'must be a non-empty string');
  }
  return value;
}

export function readInteger(value: unknown, field: string): number {
  if (!Number.isInteger(value)) fail(field, 'must be a whole number');
  return value as number;
}

export function readNumber(value: unknown, field: string): number {
  if (typeof value !== 'number' || !Number.isFinite(value)) fail(field, 'must be a number');
  return value;
}

export function readOneOf<T extends string>(value: unknown, field: string, allowed: readonly T[]): T {
  if (!allowed.includes(value as T)) fail(field, `must be one of ${allowed.join(', ')}`);
  return value as T;
}

/** Sets `target[key]` only when the source has a value, so absent keys stay absent. */
export function copyIfPresent<T extends object, K extends keyof T & string>(
  target: T, source: Raw, key: K, prefix: string, read: Reader<T[K]>,
): void {
  if (!isAbsent(source[key])) target[key] = read(source[key], prefix + key);
}
