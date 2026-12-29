/** Turns a dump of the previous graph into context repo files. Records keep their old ids under `legacy`. */
import type { Dump } from '../dump.ts';
import { importHosting } from './import-hosting.ts';
import { joinInterfaces } from './import-interfaces.ts';
import { importNodes } from './import-nodes.ts';
import { importRelations } from './import-relations.ts';
import { redactDump } from './redact-dump.ts';
import { renderFiles } from './render-files.ts';
import { createSlugger } from './slugs.ts';
import { createExportState } from './state.ts';

export interface ExportCounts { written: number; unmapped: number; tombstoned: number; redacted: number }

export function exportDump(dump: Dump): { files: Map<string, string>; counts: ExportCounts } {
  const { nodes, edges, redacted } = redactDump(dump);
  const categories = new Map(dump.edge_types.map(t => [t.name, t.category]));
  const state = createExportState(nodes);

  importNodes(state, nodes, createSlugger());
  importHosting(state, edges);
  joinInterfaces(state, importRelations(state, edges, categories));

  const files = renderFiles(state, nodes, edges);
  const live = nodes.length + edges.length;
  const counts = {
    written: state.written.size,
    unmapped: live - state.written.size,
    tombstoned: dump.nodes.length + dump.edges.length - live,
    redacted,
  };
  return { files, counts };
}
