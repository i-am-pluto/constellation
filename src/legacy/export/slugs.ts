/** File-safe names, unique within their group. */
const MAX_SLUG_LENGTH = 100;
const FALLBACK_SLUG = 'item';

export function createSlugger(): (group: string, name: string) => string {
  const taken = new Map<string, Set<string>>();
  return (group, name) => {
    const base = name.toLowerCase().replace(/[^a-z0-9._-]+/g, '-').replace(/^[._-]+/, '').slice(0, MAX_SLUG_LENGTH)
      || FALLBACK_SLUG;
    const used = taken.get(group) ?? new Set<string>();
    taken.set(group, used);
    let slug = base;
    for (let i = 2; used.has(slug); i++) slug = `${base}-${i}`;
    used.add(slug);
    return slug;
  };
}
