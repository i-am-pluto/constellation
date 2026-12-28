/** Reads the graph of the previous (Python) app, as one JSON object. */
import { execFile } from 'node:child_process';

export interface DumpNode {
  id: string; type: string; name: string; props: Record<string, unknown>;
  confidence: number; source: string; tombstoned: boolean;
}
export interface DumpEdge {
  id: string; type: string; src: string; dst: string; props: Record<string, unknown>;
  connection_info: string; confidence: number; source: string; tombstoned: boolean;
}
export interface Dump { nodes: DumpNode[]; edges: DumpEdge[]; edge_types: { name: string; category: string | null }[] }

const SQL = `SELECT json_build_object(
  'nodes', (SELECT coalesce(json_agg(n ORDER BY n.id), '[]') FROM nodes n),
  'edges', (SELECT coalesce(json_agg(e ORDER BY e.id), '[]') FROM edges e),
  'edge_types', (SELECT coalesce(json_agg(t ORDER BY t.name), '[]') FROM edge_types t))`;

/** Errors never quote the input: it may hold secrets. */
export function parseDump(text: string): Dump {
  let dump: Partial<Dump> | null = null;
  try {
    dump = JSON.parse(text);
  } catch {
    // reported below
  }
  if (!dump || ![dump.nodes, dump.edges, dump.edge_types].every(Array.isArray)) {
    throw new Error('not a graph dump: expected JSON with nodes, edges and edge_types');
  }
  return dump as Dump;
}

export async function readDump(container: string): Promise<Dump> {
  if (!/^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(container)) throw new Error('invalid container name');
  const { promise, resolve, reject } = Promise.withResolvers<string>();
  execFile('docker', ['exec', container, 'psql', '-U', 'constellation', '-d', 'constellation', '-At', '-c', SQL],
    { timeout: 60_000, maxBuffer: 256 * 1024 * 1024 }, (error, stdout, stderr) => {
      if (!error) return resolve(stdout);
      const why = stderr.trim().split('\n')[0] || (error.killed ? 'timed out' : String(error.code));
      reject(new Error(`cannot read the graph from container ${container}: ${why}`));
    });
  return parseDump(await promise);
}
