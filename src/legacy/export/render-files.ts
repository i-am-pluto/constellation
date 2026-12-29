/** The export state as context repo files, keyed by relative path. */
import { APPS_DIR, DEFAULT_ROLES, MARKDOWN_EXT, TASKS_DIR, WORKSPACE_FILE } from '../../constants.ts';
import { renderApp } from '../../context/render-app.ts';
import { renderTaskFile } from '../../context/task.ts';
import { toYaml } from '../../context/yaml.ts';
import type { DumpEdge, DumpNode } from '../dump.ts';
import { redactId, type AppEntry, type ExportState, type Section, type TaskEntry } from './state.ts';
import { hasKeys } from './values.ts';
import { TASK_STATUS_BY_LEGACY } from './vocabulary.ts';

const UNMAPPED_FILE = 'unmapped.yml';

const bySlug = (sections: Map<string, Section>) =>
  Object.fromEntries([...sections.values()].map(section => [section.slug, section.entry]));

/** The defaults plus the roles only the old graph had, or undefined when the defaults cover it. */
function exportedRoles(apps: ExportState['apps']): string[] | undefined {
  const defaults = DEFAULT_ROLES.map(role => role.name);
  const extra = new Set([...apps.values()].flatMap(({ app }) => app.connections.map(c => c.role))
    .filter(role => !defaults.includes(role)));
  return extra.size ? [...defaults, ...extra] : undefined;
}

function renderWorkspace({ apps, repos, connectors, parties }: ExportState): string {
  const roles = exportedRoles(apps);
  return toYaml({
    ...(roles && { roles }), repos: bySlug(repos), connectors: bySlug(connectors), parties: bySlug(parties),
  });
}

function renderAppEntry({ app, leftovers }: AppEntry): string {
  if (!hasKeys(leftovers)) return renderApp(app);
  const body = `# ${app.name}\n\nFrom the previous graph:\n\n\`\`\`yaml\n${toYaml(leftovers)}\`\`\`\n`;
  return renderApp({ ...app, body });
}

function renderTask({ node, apps, legacy }: TaskEntry): string {
  const status = TASK_STATUS_BY_LEGACY[String(node.props?.status)];
  const frontmatter = {
    id: redactId(node.id), title: node.name, ...(status && { status }), apps, props: node.props,
    ...(legacy.length && { legacy }),
  };
  return renderTaskFile(frontmatter, '');
}

function renderUnmapped(state: ExportState, nodes: DumpNode[], edges: DumpEdge[]): string {
  const unmapped = <T extends DumpNode | DumpEdge>(records: T[]) =>
    records.filter(record => !state.written.has(record)).map(record => ({
      ...record,
      id: redactId(record.id),
      ...('src' in record && { src: redactId(record.src), dst: redactId(record.dst) }),
    }));
  return toYaml({ nodes: unmapped(nodes), edges: unmapped(edges) });
}

export function renderFiles(state: ExportState, nodes: DumpNode[], edges: DumpEdge[]): Map<string, string> {
  const files = new Map<string, string>();
  files.set(WORKSPACE_FILE, renderWorkspace(state));
  for (const entry of state.apps.values()) {
    files.set(`${APPS_DIR}/${entry.app.name}${MARKDOWN_EXT}`, renderAppEntry(entry));
  }
  for (const task of state.tasks.values()) {
    files.set(`${TASKS_DIR}/${task.slug}${MARKDOWN_EXT}`, renderTask(task));
  }
  files.set(UNMAPPED_FILE, renderUnmapped(state, nodes, edges));
  return files;
}
