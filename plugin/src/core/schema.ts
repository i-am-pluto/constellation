import { basename } from 'node:path';
import { parse, stringify } from 'yaml';

export type By = 'person' | 'scanner' | 'agent';
export type Status = 'current' | 'stale' | 'disputed';
export interface Evidence { repo: string; path: string; line?: number; hash?: string }
export interface Origin { by: By; status: Status; evidence: Evidence[]; confidence?: number }
export interface EdgeSkill { do: string; skill: string; when: string }
export interface Link extends Origin { to: string; type: string; via?: string; skills: EdgeSkill[] }
export interface Connection extends Origin {
  role: string; use: string; kind?: 'mcp' | 'cli' | 'http' | 'files';
  info?: string | Record<string, unknown>; auth?: string; read: string[]; skills: EdgeSkill[]; on?: string;
}
export interface Fact extends Origin { fact: string }
export interface App {
  name: string; aliases: string[]; repo?: string; path?: string; description?: string; owners: string[];
  docs: { title: string; url?: string; path?: string }[];
  deployments: ({ name: string } & Record<string, unknown>)[];
  links: Link[]; connections: Connection[]; facts: Fact[]; body: string;
}
export interface Workspace {
  team?: string; repos: Record<string, { path?: string; url?: string }>;
  connectors: Record<string, Record<string, unknown>>; parties: Record<string, Record<string, unknown>>;
}
export interface Problem { file: string; message: string }

const BY = ['person', 'scanner', 'agent'] as const;
const STATUS = ['current', 'stale', 'disputed'] as const;
const KINDS = ['mcp', 'cli', 'http', 'files'] as const;
const NAME = /^[a-z0-9][a-z0-9._-]*$/;
const AUTH = /^env:[A-Z0-9_]+$/;
const FRONTMATTER = /^---[ \t]*\r?\n([\s\S]*?\r?\n)??---[ \t]*(?:\r?\n|$)/;

type Raw = Record<string, unknown>;

// Messages name the field and never echo its value: a value may be a secret.
function fail(field: string, reason: string): never {
  throw new Error(`${field}: ${reason}`);
}

const absent = (v: unknown): v is null | undefined => v === undefined || v === null;

function map(v: unknown, field: string): Raw {
  if (typeof v !== 'object' || v === null || Array.isArray(v)) fail(field, 'must be a map');
  return v as Raw;
}

function list<T>(v: unknown, field: string, item: (v: unknown, field: string) => T): T[] {
  if (absent(v)) return [];
  if (!Array.isArray(v)) fail(field, 'must be a list');
  return v.map((x, i) => item(x, `${field}[${i}]`));
}

function str(v: unknown, field: string): string {
  if (typeof v !== 'string' || v === '') fail(field, absent(v) ? 'is required' : 'must be a non-empty string');
  return v;
}

function int(v: unknown, field: string): number {
  if (!Number.isInteger(v)) fail(field, 'must be a whole number');
  return v as number;
}

function num(v: unknown, field: string): number {
  if (typeof v !== 'number' || !Number.isFinite(v)) fail(field, 'must be a number');
  return v;
}

function oneOf<T extends string>(v: unknown, field: string, values: readonly T[]): T {
  if (!values.includes(v as T)) fail(field, `must be one of ${values.join(', ')}`);
  return v as T;
}

/** Sets `target[key]` only when the source has a value, so absent keys stay absent. */
function optional<T extends object, K extends keyof T & string>(
  target: T, source: Raw, key: K, prefix: string, read: (v: unknown, field: string) => T[K],
): void {
  if (!absent(source[key])) target[key] = read(source[key], prefix + key);
}

function origin(raw: Raw, prefix: string): Origin {
  const out: Origin = {
    by: absent(raw.by) ? 'person' : oneOf(raw.by, `${prefix}by`, BY),
    status: absent(raw.status) ? 'current' : oneOf(raw.status, `${prefix}status`, STATUS),
    evidence: list(raw.evidence, `${prefix}evidence`, evidence),
  };
  optional(out, raw, 'confidence', prefix, num);
  return out;
}

function evidence(v: unknown, field: string): Evidence {
  const raw = map(v, field);
  const out: Evidence = { repo: str(raw.repo, `${field}.repo`), path: str(raw.path, `${field}.path`) };
  optional(out, raw, 'line', `${field}.`, int);
  optional(out, raw, 'hash', `${field}.`, str);
  return out;
}

function edgeSkill(v: unknown, field: string): EdgeSkill {
  const raw = map(v, field);
  return { do: str(raw.do, `${field}.do`), skill: str(raw.skill, `${field}.skill`), when: str(raw.when, `${field}.when`) };
}

function link(v: unknown, field: string): Link {
  const raw = map(v, field);
  const out: Link = {
    to: str(raw.to, `${field}.to`),
    type: absent(raw.type) ? 'calls' : str(raw.type, `${field}.type`),
    ...origin(raw, `${field}.`),
    skills: list(raw.skills, `${field}.skills`, edgeSkill),
  };
  optional(out, raw, 'via', `${field}.`, str);
  return out;
}

function connection(v: unknown, field: string): Connection {
  const raw = map(v, field);
  const out: Connection = {
    role: str(raw.role, `${field}.role`),
    use: str(raw.use, `${field}.use`),
    ...origin(raw, `${field}.`),
    read: list(raw.read, `${field}.read`, str),
    skills: list(raw.skills, `${field}.skills`, edgeSkill),
  };
  const prefix = `${field}.`;
  optional(out, raw, 'kind', prefix, (x, f) => oneOf(x, f, KINDS));
  optional(out, raw, 'info', prefix, (x, f) => typeof x === 'string' ? x : map(x, f));
  optional(out, raw, 'auth', prefix, (x, f) =>
    typeof x === 'string' && AUTH.test(x) ? x : fail(f, 'must name an environment variable, as env:NAME'));
  optional(out, raw, 'on', prefix, str);
  return out;
}

function fact(v: unknown, field: string): Fact {
  const raw = map(v, field);
  return { fact: str(raw.fact, `${field}.fact`), ...origin(raw, `${field}.`) };
}

function doc(v: unknown, field: string): App['docs'][number] {
  const raw = map(v, field);
  const out: App['docs'][number] = { title: str(raw.title, `${field}.title`) };
  optional(out, raw, 'url', `${field}.`, str);
  optional(out, raw, 'path', `${field}.`, str);
  return out;
}

function deployment(v: unknown, field: string): App['deployments'][number] {
  const raw = map(v, field);
  return { ...raw, name: str(raw.name, `${field}.name`) };
}

function yaml(text: string, field: string): unknown {
  try {
    return parse(text, { prettyErrors: false });
  } catch (e) {
    // The library's messages can quote the file, so only its error code and line are passed on.
    const { code, pos } = e as { code?: string; pos?: [number, number] };
    const line = pos && text.slice(0, pos[0]).split('\n').length;
    fail(field, `invalid YAML: ${code && line ? `${code} at line ${line}` : 'unresolved or excessive alias'}`);
  }
}

/** Splits markdown into its YAML frontmatter (undefined when there is none) and body. */
export function splitFrontmatter(text: string): { data: unknown; body: string } {
  const clean = text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
  const match = FRONTMATTER.exec(clean);
  if (!match) return { data: undefined, body: clean };
  return { data: yaml(match[1] ?? '', 'frontmatter'), body: clean.slice(match[0].length) };
}

export function parseApp(file: string, text: string): App {
  const { data, body } = splitFrontmatter(text);
  if (data === undefined) fail('frontmatter', 'is required, between two --- lines');
  const raw = map(data, 'frontmatter');
  const name = str(raw.name, 'name');
  if (!NAME.test(name)) fail('name', 'must match ^[a-z0-9][a-z0-9._-]*$');
  if (name !== basename(file, '.md')) fail('name', `must equal the file name "${basename(file, '.md')}"`);
  const out: App = {
    name,
    aliases: list(raw.aliases, 'aliases', str),
    owners: list(raw.owners, 'owners', str),
    docs: list(raw.docs, 'docs', doc),
    deployments: list(raw.deployments, 'deployments', deployment),
    links: list(raw.links, 'links', link),
    connections: list(raw.connections, 'connections', connection),
    facts: list(raw.facts, 'facts', fact),
    body,
  };
  optional(out, raw, 'repo', '', str);
  optional(out, raw, 'path', '', str);
  optional(out, raw, 'description', '', str);
  return out;
}

export function parseWorkspace(text: string): Workspace {
  const data = yaml(text, 'workspace');
  const raw = absent(data) ? {} : map(data, 'workspace');
  const records = <T>(field: 'repos' | 'connectors' | 'parties', read: (v: Raw, field: string) => T) =>
    Object.fromEntries(Object.entries(absent(raw[field]) ? {} : map(raw[field], field))
      .map(([key, v]) => [key, read(absent(v) ? {} : map(v, `${field}.${key}`), `${field}.${key}`)]));
  const out: Workspace = {
    repos: records('repos', (r, field) => {
      const repo: Workspace['repos'][string] = {};
      optional(repo, r, 'path', `${field}.`, str);
      optional(repo, r, 'url', `${field}.`, str);
      return repo;
    }),
    connectors: records('connectors', r => r),
    parties: records('parties', r => r),
  };
  optional(out, raw, 'team', '', str);
  return out;
}

const trim = <T extends object>(item: T) =>
  Object.fromEntries(Object.entries(item).filter(([, v]) => !(Array.isArray(v) && v.length === 0)));

export function renderApp(app: App): string {
  const { body, links, connections, facts, ...rest } = app;
  const front = trim({ ...rest, links: links.map(trim), connections: connections.map(trim), facts: facts.map(trim) });
  return `---\n${stringify(front, { lineWidth: 0, aliasDuplicateObjects: false })}---\n${body}`;
}
