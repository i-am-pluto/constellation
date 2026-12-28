/** The tools both hosts register. Pure data: the omp extension bundles this file, so no node: imports. */
export interface ToolSpec {
  name: string; description: string;
  /** Every parameter is a string. */
  params: Record<string, { description: string; required?: boolean }>;
}

const app = { description: 'App name or alias', required: true };

export const TOOLS: ToolSpec[] = [
  { name: 'list_apps', description: "List the team's apps with owners.", params: {} },
  { name: 'get_app', description: 'Owners, docs, links, connections and facts of one app.', params: { app } },
  {
    name: 'app_links',
    description: 'What calls an app (`in`) and what it calls or depends on (`out`), with evidence. Use for "what calls X?".',
    params: { app, direction: { description: 'in, out or both (default both)' } },
  },
  {
    name: 'search_context', description: 'Search apps, decisions and tasks.',
    params: { query: { description: 'Words to search for', required: true } },
  },
];
