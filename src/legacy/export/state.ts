/** What the export has built so far, and the operations every step shares. */
import type { App, By, Link, Status } from '../../context/model.ts';
import { redactText } from '../../shared/redact.ts';
import type { DumpEdge, DumpNode } from '../dump.ts';
import { AUTHOR_BY_SOURCE } from './vocabulary.ts';
import { hasKeys, type Props } from './values.ts';

export interface AppEntry { app: App & { legacy: string[] }; leftovers: Record<string, Props> }
export interface Section { slug: string; entry: Props }
export interface TaskEntry { slug: string; node: DumpNode; apps: string[]; legacy: string[] }
/** An app an edge is about, and what the fact hangs on when that is not the app itself. */
export interface Subject { entry: AppEntry; on?: string }

export interface ExportState {
  nodesById: Map<string, DumpNode>;
  /** Records that made it into a file; the rest are listed in `unmapped.yml`. */
  written: Set<DumpNode | DumpEdge>;
  apps: Map<string, AppEntry>;
  repos: Map<string, Section>;
  connectors: Map<string, Section>;
  parties: Map<string, Section>;
  tasks: Map<string, TaskEntry>;
  appsOfRepo: Map<string, AppEntry[]>;
  appsOfDeployment: Map<string, { entry: AppEntry; name: string }[]>;
}

export function createExportState(nodes: DumpNode[]): ExportState {
  return {
    nodesById: new Map(nodes.map(n => [n.id, n])),
    written: new Set(),
    apps: new Map(),
    repos: new Map(),
    connectors: new Map(),
    parties: new Map(),
    tasks: new Map(),
    appsOfRepo: new Map(),
    appsOfDeployment: new Map(),
  };
}

export const redactId = (id: string): string => redactText(id);

export function originOf(edge: DumpEdge): { by: By; status: Status; confidence: number } {
  const by = AUTHOR_BY_SOURCE[edge.source.split(':', 1)[0]] ?? 'agent';
  return { by, status: 'current', confidence: edge.confidence };
}

/** Details with no field of their own; they end up in the app file's body. */
export function addLeftover(entry: AppEntry, group: string, key: string, details: Props): void {
  if (hasKeys(details)) (entry.leftovers[group] ??= {})[key] = details;
}

/** For relations whose record has nowhere to say who claimed them, and how sure. */
export function recordProvenance(entry: AppEntry, edge: DumpEdge, details: Props = {}): void {
  addLeftover(entry, 'edges', redactId(edge.id), { source: edge.source, confidence: edge.confidence, ...details });
}

export function findSubjects(state: ExportState, nodeId: string): Subject[] {
  const app = state.apps.get(nodeId);
  if (app) return [{ entry: app }];
  if (state.repos.has(nodeId)) {
    return (state.appsOfRepo.get(nodeId) ?? []).map(entry => ({ entry, on: 'repository' }));
  }
  return (state.appsOfDeployment.get(nodeId) ?? [])
    .map(({ entry, name }) => ({ entry, on: `deployment:${name}` }));
}

export function addLink(from: AppEntry, to: AppEntry, link: Omit<Link, 'to' | 'skills'> & Props): void {
  from.app.links.push({ to: to.app.name, skills: [], ...link });
}
