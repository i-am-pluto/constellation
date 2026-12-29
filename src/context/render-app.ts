import type { App } from './model.ts';
import { toYaml } from './yaml.ts';

const dropEmptyLists = <T extends object>(item: T) =>
  Object.fromEntries(Object.entries(item).filter(([, value]) => !(Array.isArray(value) && value.length === 0)));

/** The inverse of `parseApp`. */
export function renderApp(app: App): string {
  const { body, links, connections, facts, ...rest } = app;
  const frontmatter = dropEmptyLists({
    ...rest,
    links: links.map(dropEmptyLists),
    connections: connections.map(dropEmptyLists),
    facts: facts.map(dropEmptyLists),
  });
  return `---\n${toYaml(frontmatter)}---\n${body}`;
}
