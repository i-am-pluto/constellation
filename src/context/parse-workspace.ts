/** `workspace.yml` into a `Workspace`. */
import { copyIfPresent, isAbsent, readMap, readString, type Raw } from './fields.ts';
import type { Connector, Workspace } from './model.ts';
import { readAttachments } from './parse-entry.ts';
import { parseRoles } from './roles.ts';
import { parseStatuses } from './statuses.ts';
import { parseYaml } from './yaml.ts';

type Section = 'repos' | 'connectors' | 'parties';
type Repo = Workspace['repos'][string];

function parseSection<T>(raw: Raw, section: Section, readEntry: (entry: Raw, field: string) => T): Record<string, T> {
  const entries = isAbsent(raw[section]) ? {} : readMap(raw[section], section);
  return Object.fromEntries(Object.entries(entries).map(([key, value]) => {
    const field = `${section}.${key}`;
    return [key, readEntry(isAbsent(value) ? {} : readMap(value, field), field)];
  }));
}

function parseRepo(raw: Raw, field: string): Repo {
  const repo: Repo = {};
  copyIfPresent(repo, raw, 'path', `${field}.`, readString);
  copyIfPresent(repo, raw, 'url', `${field}.`, readString);
  return repo;
}

function parseConnector(raw: Raw, field: string): Connector {
  const { skills: _, agents: _a, plugins: _p, ...details } = raw;
  return { ...details, ...readAttachments(raw, field) };
}

export function parseWorkspace(text: string): Workspace {
  const data = parseYaml(text, 'workspace');
  const raw = isAbsent(data) ? {} : readMap(data, 'workspace');
  const workspace: Workspace = {
    repos: parseSection(raw, 'repos', parseRepo),
    connectors: parseSection(raw, 'connectors', parseConnector),
    parties: parseSection(raw, 'parties', entry => entry),
  };
  copyIfPresent(workspace, raw, 'team', '', readString);
  const statuses = parseStatuses(raw.statuses);
  if (statuses) workspace.statuses = statuses;
  const roles = parseRoles(raw.roles);
  if (roles) workspace.roles = roles;
  return workspace;
}
