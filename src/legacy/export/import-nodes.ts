/** Nodes that become a file or a workspace entry of their own. */
import type { DumpNode } from '../dump.ts';
import { redactId, type ExportState } from './state.ts';
import type { createSlugger } from './slugs.ts';
import { hasKeys, nonEmptyString, preserveReservedKeys, without } from './values.ts';
import { NODE_TYPES } from './vocabulary.ts';

type Slugger = ReturnType<typeof createSlugger>;

function importApplication(state: ExportState, node: DumpNode, slugFor: Slugger): void {
  const props = node.props ?? {};
  const name = slugFor('app', node.name);
  const aliases = Array.isArray(props.aliases)
    ? props.aliases.filter((alias): alias is string => !!nonEmptyString(alias))
    : [];
  if (name !== node.name && node.name && !aliases.includes(node.name)) aliases.push(node.name);
  const rest = without(props, 'aliases');
  state.apps.set(node.id, {
    app: {
      name, aliases, owners: [], docs: [], deployments: [], links: [], connections: [], facts: [], body: '',
      legacy: [redactId(node.id)],
    },
    leftovers: hasKeys(rest) ? { props: rest } : {},
  });
}

function importRepository(state: ExportState, node: DumpNode, slugFor: Slugger): void {
  const props = node.props ?? {};
  const path = nonEmptyString(props.path);
  const url = nonEmptyString(props.remote_url);
  state.repos.set(node.id, {
    slug: slugFor('repo', node.name),
    entry: {
      ...(path && { path }), ...(url && { url }),
      ...without(props, ...(path ? ['path'] : []), ...(url ? ['remote_url'] : [])),
      legacy: [redactId(node.id)],
    },
  });
}

/** Connectors and parties keep all their properties. */
function importNamedRecord(state: ExportState, node: DumpNode, group: 'connector' | 'party', slugFor: Slugger): void {
  const section = group === NODE_TYPES.connector ? state.connectors : state.parties;
  section.set(node.id, {
    slug: slugFor(group, node.name),
    entry: { ...preserveReservedKeys(node.props ?? {}, node.name), name: node.name, legacy: [redactId(node.id)] },
  });
}

/** False for node types that are only reached through an edge. */
function importNode(state: ExportState, node: DumpNode, slugFor: Slugger): boolean {
  switch (node.type) {
    case NODE_TYPES.application:
      importApplication(state, node, slugFor);
      return true;
    case NODE_TYPES.repository:
      importRepository(state, node, slugFor);
      return true;
    case NODE_TYPES.connector:
    case NODE_TYPES.party:
      importNamedRecord(state, node, node.type, slugFor);
      return true;
    case NODE_TYPES.task:
      state.tasks.set(node.id, { slug: slugFor('task', node.name), node, apps: [], legacy: [] });
      return true;
    default:
      return false;
  }
}

export function importNodes(state: ExportState, nodes: DumpNode[], slugFor: Slugger): void {
  for (const node of nodes) {
    if (importNode(state, node, slugFor)) state.written.add(node);
  }
}
