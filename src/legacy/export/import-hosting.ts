/** Which apps a repository and a deployment stand for: known before anything hangs off them. */
import type { DumpEdge, DumpNode } from '../dump.ts';
import { addLeftover, recordProvenance, redactId, type AppEntry, type ExportState } from './state.ts';
import { appendTo, legacyDetails, nonEmptyString, preserveReservedKeys } from './values.ts';
import { EDGE_TYPES, NODE_TYPES } from './vocabulary.ts';

function importRepoMembership(state: ExportState, edge: DumpEdge, entry: AppEntry): void {
  // An app has one repo; a second `contains` stays unmapped.
  if (entry.app.repo !== undefined) return;
  entry.app.repo = state.repos.get(edge.src)!.slug;
  entry.app.legacy.push(redactId(edge.id));
  const details = legacyDetails(nonEmptyString(edge.connection_info), edge.props ?? {});
  addLeftover(entry, 'edges', redactId(edge.id), details);
  appendTo(state.appsOfRepo, edge.src, entry);
  state.written.add(edge);
}

function importDeployment(state: ExportState, edge: DumpEdge, entry: AppEntry, deployment: DumpNode): void {
  const name = deployment.name || redactId(deployment.id);
  entry.app.deployments.push({
    ...preserveReservedKeys(deployment.props ?? {}, name),
    name,
    ...legacyDetails(nonEmptyString(edge.connection_info), edge.props ?? {}),
    legacy: [redactId(deployment.id), redactId(edge.id)],
  });
  recordProvenance(entry, edge);
  appendTo(state.appsOfDeployment, edge.dst, { entry, name });
  state.written.add(deployment).add(edge);
}

export function importHosting(state: ExportState, edges: DumpEdge[]): void {
  for (const edge of edges) {
    const src = state.nodesById.get(edge.src);
    const dst = state.nodesById.get(edge.dst);
    if (edge.type === EDGE_TYPES.contains && state.repos.has(edge.src) && state.apps.has(edge.dst)) {
      importRepoMembership(state, edge, state.apps.get(edge.dst)!);
    } else if (edge.type === EDGE_TYPES.deployedAs && state.apps.has(edge.src)
      && dst?.type === NODE_TYPES.deployment && src) {
      importDeployment(state, edge, state.apps.get(edge.src)!, dst);
    }
  }
}
