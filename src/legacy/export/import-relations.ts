/** Every other edge: tasks, calls, connections, owners and documents. */
import type { Connection } from '../../context/model.ts';
import type { DumpEdge, DumpNode } from '../dump.ts';
import { collectInterfaceEnd, type Interfaces } from './import-interfaces.ts';
import {
  addLeftover, addLink, findSubjects, originOf, recordProvenance, redactId, type ExportState,
} from './state.ts';
import { hasKeys, legacyDetails, nonEmptyString, splitEvidence, without, type Props } from './values.ts';
import { EDGE_TYPES, NODE_TYPES } from './vocabulary.ts';

interface Relations { state: ExportState; categories: Map<string, string | null> }

/** A task edge with details of its own cannot be written and stays unmapped. */
function importTaskEdge({ state }: Relations, edge: DumpEdge, taskIsSource: boolean): void {
  const task = state.tasks.get(taskIsSource ? edge.src : edge.dst)!;
  const app = state.apps.get(taskIsSource ? edge.dst : edge.src);
  if (!app || nonEmptyString(edge.connection_info) || hasKeys(edge.props ?? {})) return;
  if (!task.apps.includes(app.app.name)) task.apps.push(app.app.name);
  task.legacy.push(redactId(edge.id));
  state.written.add(edge);
}

function importDependency({ state }: Relations, edge: DumpEdge): void {
  const isCalledBy = edge.type === EDGE_TYPES.calledBy;
  const from = state.apps.get(isCalledBy ? edge.dst : edge.src)!;
  const to = state.apps.get(isCalledBy ? edge.src : edge.dst)!;
  const props = edge.props ?? {};
  // Whose code `called_by` evidence points into was never recorded, so it is carried over, not attributed.
  const { evidence, rest } = splitEvidence(props.evidence, isCalledBy ? undefined : from.app.repo);
  addLink(from, to, {
    type: isCalledBy ? 'calls' : 'depends_on',
    ...originOf(edge),
    evidence,
    ...(rest.length && { legacy_evidence: rest }),
    ...legacyDetails(nonEmptyString(edge.connection_info), without(props, 'evidence')),
    legacy: [redactId(edge.id)],
  });
  state.written.add(edge);
}

function toConnection(
  edge: DumpEdge, role: string, use: string, repo: string | undefined, on: string | undefined,
): Connection & Props {
  const props = edge.props ?? {};
  const { evidence, rest } = splitEvidence(props.evidence, repo);
  const other = without(props, 'evidence');
  const info = nonEmptyString(edge.connection_info) ?? nonEmptyString(other.connection_info);
  const unused = info === nonEmptyString(other.connection_info) ? without(other, 'connection_info') : other;
  return {
    role, use, ...originOf(edge), evidence, read: [], skills: [],
    ...(info ? { info } : hasKeys(other) && { info: other }),
    ...(on && { on }),
    ...(rest.length && { legacy_evidence: rest }),
    ...(info && hasKeys(unused) && { legacy_props: unused }),
    legacy: [redactId(edge.id)],
  };
}

function importConnection({ state, categories }: Relations, edge: DumpEdge): void {
  const connector = state.connectors.get(edge.dst)!;
  const role = categories.get(edge.type) || edge.type;
  for (const { entry, on } of findSubjects(state, edge.src)) {
    entry.app.connections.push(toConnection(edge, role, connector.slug, entry.app.repo, on));
    state.written.add(edge);
  }
}

function importOwnership({ state }: Relations, edge: DumpEdge): void {
  const party = state.parties.get(edge.dst)!.slug;
  const details = legacyDetails(nonEmptyString(edge.connection_info), edge.props ?? {});
  for (const { entry } of findSubjects(state, edge.src)) {
    if (!entry.app.owners.includes(party)) entry.app.owners.push(party);
    entry.app.legacy.push(redactId(edge.id));
    recordProvenance(entry, edge, details);
    state.written.add(edge);
  }
}

function importDocument({ state }: Relations, edge: DumpEdge, document: DumpNode): void {
  const props = document.props ?? {};
  const title = nonEmptyString(props.title) ?? (document.name || redactId(document.id));
  const url = nonEmptyString(props.url);
  const path = nonEmptyString(props.path);
  const unused = without(props, 'title', ...(url ? ['url'] : []), ...(path ? ['path'] : []));
  const edgeDetails = legacyDetails(nonEmptyString(edge.connection_info), edge.props ?? {});
  for (const { entry } of findSubjects(state, edge.src)) {
    const doc = {
      title, ...(url && { url }), ...(path && { path }), ...edgeDetails,
      legacy: [redactId(document.id), redactId(edge.id)],
    };
    entry.app.docs.push(doc);
    // Keyed by id: two documents of one app can have the same title.
    if (hasKeys(unused)) addLeftover(entry, 'documents', redactId(document.id), { title, ...unused });
    recordProvenance(entry, edge);
    state.written.add(document).add(edge);
  }
}

function importRelation(
  relations: Relations, interfaces: Interfaces, edge: DumpEdge, src: DumpNode, dst: DumpNode,
): void {
  const { apps, parties } = relations.state;
  const { sendsTo, receivesFrom, dependsOn, calledBy, ownedBy, documentedIn, contains } = EDGE_TYPES;
  const { type } = edge;
  if ((type === sendsTo || type === receivesFrom) && apps.has(edge.src) && dst.type === NODE_TYPES.interface) {
    collectInterfaceEnd(interfaces, edge);
  } else if (src.type === NODE_TYPES.task || dst.type === NODE_TYPES.task) {
    importTaskEdge(relations, edge, src.type === NODE_TYPES.task);
  } else if ((type === dependsOn || type === calledBy) && apps.has(edge.src) && apps.has(edge.dst)) {
    importDependency(relations, edge);
  } else if (dst.type === NODE_TYPES.connector) {
    importConnection(relations, edge);
  } else if (type === ownedBy && parties.has(edge.dst)) {
    importOwnership(relations, edge);
  } else if ((type === documentedIn || type === contains) && dst.type === NODE_TYPES.document) {
    importDocument(relations, edge, dst);
  }
}

/** Returns the interface ends it saw: a link needs both, so they are joined afterwards. */
export function importRelations(
  state: ExportState, edges: DumpEdge[], categories: Map<string, string | null>,
): Interfaces {
  const relations = { state, categories };
  const interfaces: Interfaces = new Map();
  for (const edge of edges) {
    if (state.written.has(edge) || edge.type === EDGE_TYPES.contains && state.apps.has(edge.dst)) continue;
    const src = state.nodesById.get(edge.src);
    const dst = state.nodesById.get(edge.dst);
    if (src && dst) importRelation(relations, interfaces, edge, src, dst);
  }
  return interfaces;
}
