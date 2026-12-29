/** One `apps/<name>.md` file into an `App`. */
import { basename } from 'node:path';
import { AUTHORS, CONNECTION_KINDS, DEFAULT_LINK_TYPE, MARKDOWN_EXT, STATUSES } from '../constants.ts';
import {
  copyIfPresent, fail, isAbsent, readInteger, readList, readMap, readNumber, readOneOf, readString, type Raw,
} from './fields.ts';
import type { App, Connection, Deployment, Doc, EdgeSkill, Evidence, Fact, Link, Origin } from './model.ts';
import { splitFrontmatter } from './yaml.ts';

const APP_NAME = /^[a-z0-9][a-z0-9._-]*$/;
const ENV_REFERENCE = /^env:[A-Z0-9_]+$/;

function parseEvidence(value: unknown, field: string): Evidence {
  const raw = readMap(value, field);
  const evidence: Evidence = {
    repo: readString(raw.repo, `${field}.repo`),
    path: readString(raw.path, `${field}.path`),
  };
  copyIfPresent(evidence, raw, 'line', `${field}.`, readInteger);
  copyIfPresent(evidence, raw, 'hash', `${field}.`, readString);
  return evidence;
}

function parseOrigin(raw: Raw, prefix: string): Origin {
  const origin: Origin = {
    by: isAbsent(raw.by) ? 'person' : readOneOf(raw.by, `${prefix}by`, AUTHORS),
    status: isAbsent(raw.status) ? 'current' : readOneOf(raw.status, `${prefix}status`, STATUSES),
    evidence: readList(raw.evidence, `${prefix}evidence`, parseEvidence),
  };
  copyIfPresent(origin, raw, 'confidence', prefix, readNumber);
  return origin;
}

function parseEdgeSkill(value: unknown, field: string): EdgeSkill {
  const raw = readMap(value, field);
  return {
    do: readString(raw.do, `${field}.do`),
    skill: readString(raw.skill, `${field}.skill`),
    when: readString(raw.when, `${field}.when`),
  };
}

function parseLink(value: unknown, field: string): Link {
  const raw = readMap(value, field);
  const link: Link = {
    to: readString(raw.to, `${field}.to`),
    type: isAbsent(raw.type) ? DEFAULT_LINK_TYPE : readString(raw.type, `${field}.type`),
    ...parseOrigin(raw, `${field}.`),
    skills: readList(raw.skills, `${field}.skills`, parseEdgeSkill),
  };
  copyIfPresent(link, raw, 'via', `${field}.`, readString);
  return link;
}

const parseConnectionInfo = (value: unknown, field: string) =>
  typeof value === 'string' ? value : readMap(value, field);

const parseAuth = (value: unknown, field: string): string =>
  typeof value === 'string' && ENV_REFERENCE.test(value)
    ? value
    : fail(field, 'must name an environment variable, as env:NAME');

function parseConnection(value: unknown, field: string): Connection {
  const raw = readMap(value, field);
  const prefix = `${field}.`;
  const connection: Connection = {
    role: readString(raw.role, `${field}.role`),
    use: readString(raw.use, `${field}.use`),
    ...parseOrigin(raw, prefix),
    read: readList(raw.read, `${field}.read`, readString),
    skills: readList(raw.skills, `${field}.skills`, parseEdgeSkill),
  };
  copyIfPresent(connection, raw, 'kind', prefix, (x, f) => readOneOf(x, f, CONNECTION_KINDS));
  copyIfPresent(connection, raw, 'info', prefix, parseConnectionInfo);
  copyIfPresent(connection, raw, 'auth', prefix, parseAuth);
  copyIfPresent(connection, raw, 'on', prefix, readString);
  return connection;
}

function parseFact(value: unknown, field: string): Fact {
  const raw = readMap(value, field);
  return { fact: readString(raw.fact, `${field}.fact`), ...parseOrigin(raw, `${field}.`) };
}

function parseDoc(value: unknown, field: string): Doc {
  const raw = readMap(value, field);
  const doc: Doc = { title: readString(raw.title, `${field}.title`) };
  copyIfPresent(doc, raw, 'url', `${field}.`, readString);
  copyIfPresent(doc, raw, 'path', `${field}.`, readString);
  return doc;
}

function parseDeployment(value: unknown, field: string): Deployment {
  const raw = readMap(value, field);
  return { ...raw, name: readString(raw.name, `${field}.name`) };
}

function parseName(value: unknown, file: string): string {
  const name = readString(value, 'name');
  if (!APP_NAME.test(name)) fail('name', 'must match ^[a-z0-9][a-z0-9._-]*$');
  const fileName = basename(file, MARKDOWN_EXT);
  if (name !== fileName) fail('name', `must equal the file name "${fileName}"`);
  return name;
}

export function parseApp(file: string, text: string): App {
  const { data, body } = splitFrontmatter(text);
  if (data === undefined) fail('frontmatter', 'is required, between two --- lines');
  const raw = readMap(data, 'frontmatter');
  const app: App = {
    name: parseName(raw.name, file),
    aliases: readList(raw.aliases, 'aliases', readString),
    owners: readList(raw.owners, 'owners', readString),
    docs: readList(raw.docs, 'docs', parseDoc),
    deployments: readList(raw.deployments, 'deployments', parseDeployment),
    links: readList(raw.links, 'links', parseLink),
    connections: readList(raw.connections, 'connections', parseConnection),
    facts: readList(raw.facts, 'facts', parseFact),
    body,
  };
  copyIfPresent(app, raw, 'repo', '', readString);
  copyIfPresent(app, raw, 'path', '', readString);
  copyIfPresent(app, raw, 'description', '', readString);
  return app;
}
