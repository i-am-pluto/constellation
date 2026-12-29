/** The skills, agents and plugins a context repo stores. */
import { lstatSync, readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import {
  AGENTS_DIR, HARNESSES, KINDS, MARKDOWN_EXT, NAME_PATTERN, PLUGIN_MANIFEST, PLUGINS_DIR, PUBLISHED_PLUGIN_FILE,
  SKILL_FILE, SKILLS_DIR, WORKSPACE_FILE, type Harness, type Kind,
} from '../constants.ts';
import { errorCode, errorMessage, NOT_FOUND } from '../shared/errors.ts';
import { copyIfPresent, fail, isAbsent, readMap, readString, type Raw } from './fields.ts';
import { listMarkdownFiles } from './files.ts';
import type { Context } from './load.ts';
import type { Attachments, Entry, Problem } from './model.ts';
import { listKey } from './parse-entry.ts';
import { parseYaml, splitFrontmatter } from './yaml.ts';

/** `plugin@marketplace`; neither half can be read as a flag. */
const PLUGIN_SOURCE = /^[A-Za-z0-9][\w.-]*@[A-Za-z0-9][\w.-]*$/;
/** `name@latest` or `name@1.2.0` is an npm package to a harness, not a marketplace plugin. */
const NPM_VERSION = /@(?:latest|next|beta|alpha|canary|rc|dev|nightly|stable|v?\d[\w.-]*)$/i;
/** owner/repo, a URL, git SSH or a path. Nothing a shell reads specially: it is shown in a command to run. */
const MARKETPLACE_SOURCE = /^[\w.~/][\w.~/:@%+=#-]*$/;
const URL_CREDENTIALS = /:\/\/[^/]*@/;

export type AgentFile = { description: string; body: string } & { [H in Harness]?: Raw };
export interface PublishedPlugin { source: string; marketplace?: string }

/** `path` is the file that defines the item. */
export type Item =
  | { kind: 'skill'; path: string }
  | { kind: 'agent'; path: string }
  | { kind: 'plugin'; path: string; published: boolean };

/** Whether `parts` leads to something without crossing a link, which could point outside the context repo. */
function isStored(contextDir: string, parts: string[]): boolean {
  return parts.every((_, i) => {
    const stat = lstatSync(join(contextDir, ...parts.slice(0, i + 1)), { throwIfNoEntry: false });
    return stat !== undefined && !stat.isSymbolicLink();
  });
}

/** Null when there is none, it is reached through a link, or the name could leave its directory. */
export function findItem(contextDir: string, kind: Kind, name: string): Item | null {
  if (!NAME_PATTERN.test(name)) return null;
  const found = (...parts: string[]) => isStored(contextDir, parts) ? join(contextDir, ...parts) : null;
  if (kind !== 'plugin') {
    const path = kind === 'skill' ? found(SKILLS_DIR, name, SKILL_FILE) : found(AGENTS_DIR, name + MARKDOWN_EXT);
    return path ? { kind, path } : null;
  }
  const manifest = found(PLUGINS_DIR, name, PLUGIN_MANIFEST);
  const published = found(PLUGINS_DIR, name, PUBLISHED_PLUGIN_FILE);
  // Exactly one form: with both, which one to install would be a guess.
  if (manifest && !published) return { kind, path: manifest, published: false };
  if (published && !manifest) return { kind, path: published, published: true };
  return null;
}

export function parseAgent(name: string, text: string): AgentFile {
  const { data, body } = splitFrontmatter(text);
  if (data === undefined) fail('frontmatter', 'is required, between two --- lines');
  const raw = readMap(data, 'frontmatter');
  if (raw.name !== name) fail('name', `must equal the file name "${name}"`);
  const agent: AgentFile = { description: readString(raw.description, 'description'), body };
  for (const harness of HARNESSES) copyIfPresent(agent, raw, harness, '', readMap);
  return agent;
}

export function parsePublishedPlugin(text: string): PublishedPlugin {
  const raw = readMap(parseYaml(text, 'plugin'), 'plugin');
  const source = readString(raw.source, 'source');
  if (!PLUGIN_SOURCE.test(source) || NPM_VERSION.test(source)) {
    fail('source', 'must be <plugin>@<marketplace>, not a package version');
  }
  if (isAbsent(raw.marketplace)) return { source };
  const marketplace = readString(raw.marketplace, 'marketplace');
  if (!MARKETPLACE_SOURCE.test(marketplace) || URL_CREDENTIALS.test(marketplace)) {
    fail('marketplace', 'must be owner/repo, a URL without credentials, or a path');
  }
  return { source, marketplace };
}

export function parseManifest(name: string, text: string): { description?: string } {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    fail('plugin.json', 'invalid JSON');
  }
  const raw = readMap(data, 'plugin.json');
  // The harness loads it under the manifest's name.
  if (raw.name !== name) fail('plugin.json name', `must equal the folder name "${name}"`);
  return typeof raw.description === 'string' ? { description: raw.description } : {};
}

/** A skill needs no frontmatter, so one that cannot be read just has no description. */
function skillDescription(text: string): { description?: string } {
  try {
    const { description } = (splitFrontmatter(text).data ?? {}) as Raw;
    return typeof description === 'string' ? { description } : {};
  } catch {
    return {};
  }
}

/** What the file says about the item. Throws when an agent or plugin file is unusable. */
function describeItem(name: string, item: Item): { description?: string } & Partial<PublishedPlugin> {
  const text = readFileSync(item.path, 'utf8');
  if (item.kind === 'skill') return skillDescription(text);
  if (item.kind === 'agent') return { description: parseAgent(name, text).description };
  return item.published ? parsePublishedPlugin(text) : parseManifest(name, text);
}

/** Every visible name in a kind's directory, whether or not it is usable. */
function storedNames(contextDir: string, kind: Kind): string[] {
  if (kind === 'agent') {
    return listMarkdownFiles(join(contextDir, AGENTS_DIR))
      .filter(file => !file.startsWith('.')).map(file => file.slice(0, -MARKDOWN_EXT.length));
  }
  try {
    return readdirSync(join(contextDir, kind === 'skill' ? SKILLS_DIR : PLUGINS_DIR), { withFileTypes: true })
      .filter(entry => !entry.name.startsWith('.') && !entry.isFile()).map(entry => entry.name).sort();
  } catch (e) {
    if (errorCode(e) === NOT_FOUND) return [];
    throw e;
  }
}

const itemFile = (kind: Kind, name: string): string => ({
  skill: join(SKILLS_DIR, name, SKILL_FILE),
  agent: join(AGENTS_DIR, name + MARKDOWN_EXT),
  plugin: `one of ${join(PLUGINS_DIR, name, PLUGIN_MANIFEST)} or ${join(PLUGINS_DIR, name, PUBLISHED_PLUGIN_FILE)}`,
})[kind];

export type ListedItem = {
  name: string; path?: string; description?: string; source?: string; marketplace?: string; error?: string;
};

export function listItems(contextDir: string, kind: Kind): ListedItem[] {
  return storedNames(contextDir, kind).map(name => {
    const item = findItem(contextDir, kind, name);
    if (!item) {
      const reason = NAME_PATTERN.test(name) ? `needs ${itemFile(kind, name)}` : `name must match ${NAME_PATTERN.source}`;
      return { name, error: reason };
    }
    try {
      return { name, path: item.path, ...describeItem(name, item) };
    } catch (e) {
      return { name, path: item.path, error: errorMessage(e) };
    }
  });
}

export type LocatedEntry = Entry & ({ path: string } | { missing: true });

export function locateEntry(contextDir: string, kind: Kind, entry: Entry): LocatedEntry {
  const item = findItem(contextDir, kind, entry[kind]!);
  return { ...entry, ...(item ? { path: item.path } : { missing: true as const }) };
}

/** Listed items that have no file, once for each file that lists them, and stored items that are unusable. */
export function itemProblems(contextDir: string, { workspace, apps }: Context): Problem[] {
  const listed: [file: string, lists: Attachments[]][] = [
    [WORKSPACE_FILE, [...Object.values(workspace.connectors), ...workspace.roles ?? []]],
    ...apps.map((app): [string, Attachments[]] => [app.file, [...app.links, ...app.connections]]),
  ];
  return KINDS.flatMap(kind => {
    const missing = listed.flatMap(([file, lists]) =>
      [...new Set(lists.flatMap(x => x[listKey(kind)] ?? []).map(entry => entry[kind]!))]
        .filter(name => !findItem(contextDir, kind, name))
        .map(name => ({ file, message: `${kind} "${name}" has no ${itemFile(kind, name)}` })));
    // A folder under `skills/` without a SKILL.md is only a problem when something lists it.
    const broken = kind === 'skill' ? [] : listItems(contextDir, kind).flatMap(({ name, error }) =>
      error ? [{ file: kind === 'agent' ? itemFile(kind, name) : join(PLUGINS_DIR, name), message: error }] : []);
    return [...missing, ...broken];
  });
}
