/** The commands sent to codebase-memory-mcp and how its answers are read. */
import { redactText } from '../shared/redact.ts';
import { CBM_NAME, type Exec } from './cbm-process.ts';

const CROSS = 'CROSS_HTTP_CALLS|CROSS_ASYNC_CALLS|CROSS_GRPC_CALLS|CROSS_GRAPHQL_CALLS|CROSS_TRPC_CALLS|CROSS_CHANNEL';
const LOCAL = 'HTTP_CALLS|ASYNC_CALLS|GRPC_CALLS|GRAPHQL_CALLS|TRPC_CALLS|EMITS';
const CROSS_QUERY_COLUMNS = 9;
const MAX_QUERY_ROWS = '99998';

/**
 * Cross-repo relations of one project, from the caller's side only. The tool stores each one in both projects;
 * only the caller also has the local call edge to the same node. `a.start_line` is where the calling function
 * starts (the tool records no line for the call itself).
 */
export const CROSS_QUERY = `MATCH (a)-[l:${LOCAL}]->(b)<-[r:${CROSS}]-(a) MATCH (p:Project) `
  + 'RETURN DISTINCT type(r), p.name, a.file_path, a.start_line, r.target_project, r.target_file, '
  + 'r.transport, r.url_path, r.channel_name';

export interface RawLink {
  relation: string; fromProject: string; fromPath: string; fromLine?: number;
  toProject: string; toPath?: string; route: string;
}

function parseJsonObject(stdout: string, command: string): Record<string, unknown> {
  try {
    const value = JSON.parse(stdout);
    if (value && typeof value === 'object' && !Array.isArray(value)) return value;
  } catch {
    // reported below, without echoing the output
  }
  throw new Error(`unreadable output from ${CBM_NAME} ${command}`);
}

function toRawLink(row: unknown[]): RawLink {
  const [relation, fromProject, fromPath, line, toProject, toPath, transport, url, channel] =
    row.map(value => String(value ?? ''));
  const fromLine = Number(line);
  return {
    relation, fromProject, fromPath,
    ...(Number.isInteger(fromLine) && fromLine > 0 && { fromLine }),
    toProject,
    ...(toPath && { toPath }),
    route: redactText([transport, url || channel].filter(Boolean).join(' ')),
  };
}

/** Reads the output of `CROSS_QUERY` asked with `--format json`. */
export function parseCrossLinks(stdout: string): RawLink[] {
  const { rows, has_more, truncated } = parseJsonObject(stdout, 'query_graph');
  if (!Array.isArray(rows) || !rows.every(row => Array.isArray(row) && row.length === CROSS_QUERY_COLUMNS)) {
    throw new Error(`unreadable output from ${CBM_NAME} query_graph`);
  }
  if (has_more || truncated) throw new Error(`${CBM_NAME} returned only part of the cross-repo links`);
  return (rows as unknown[][]).map(toRawLink);
}

const indexRepository = (exec: Exec, dir: string, project: string, mode: string[]) =>
  exec(['cli', 'index_repository', '--repo-path', dir, '--name', project, ...mode]);

export async function indexProject(exec: Exec, dir: string, project: string): Promise<void> {
  const output = await indexRepository(exec, dir, project, ['--mode', 'fast']);
  const { status } = parseJsonObject(output, 'index_repository');
  if (status !== 'indexed') throw new Error(`${CBM_NAME} did not index the repo`);
}

export async function linkProject(exec: Exec, dir: string, project: string, targets: string[]): Promise<void> {
  const mode = ['--mode', 'cross-repo-intelligence', ...targets.flatMap(target => ['--target-projects', target])];
  const output = await indexRepository(exec, dir, project, mode);
  if (parseJsonObject(output, 'cross-repo pass').status !== 'success') {
    throw new Error('the cross-repo pass did not succeed');
  }
}

export async function queryCrossLinks(exec: Exec, project: string): Promise<RawLink[]> {
  const output = await exec(['cli', 'query_graph', '--project', project,
    '--query', CROSS_QUERY, '--format', 'json', '--max-rows', MAX_QUERY_ROWS]);
  return parseCrossLinks(output);
}
