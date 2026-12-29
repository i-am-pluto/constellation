/** Values shared across modules. */

export const CLI_NAME = 'cstl';

export const ENV = {
  context: 'CSTL_CONTEXT',
  database: 'CSTL_DB',
  graphBinary: 'CSTL_CBM_BIN',
  configHome: 'XDG_CONFIG_HOME',
  dataHome: 'XDG_DATA_HOME',
  home: 'HOME',
} as const;

export const WORKSPACE_FILE = 'workspace.yml';
export const EMPTY_WORKSPACE = 'repos: {}\n';
export const APPS_DIR = 'apps';
export const DECISIONS_DIR = 'decisions';
export const TASKS_DIR = 'tasks';
export const CONTEXT_SUBDIRS = [APPS_DIR, DECISIONS_DIR, TASKS_DIR] as const;
export const MARKDOWN_EXT = '.md';

export const DIRECTIONS = ['in', 'out', 'both'] as const;
export type Direction = (typeof DIRECTIONS)[number];
export const DEFAULT_DIRECTION: Direction = 'both';

export const AUTHORS = ['person', 'scanner', 'agent'] as const;
export const STATUSES = ['current', 'stale', 'disputed'] as const;
export const CONNECTION_KINDS = ['mcp', 'cli', 'http', 'files'] as const;
export const DEFAULT_LINK_TYPE = 'calls';

export const NO_CONTEXT_MESSAGE = `No context repo. Run: ${CLI_NAME} init <dir>`;

/** The board a workspace has until it defines its own `statuses`. A closed column is left out of `cstl tasks`. */
export const DEFAULT_STATUSES: readonly { name: string; closed: boolean }[] = [
  { name: 'todo', closed: false },
  { name: 'in_progress', closed: false },
  { name: 'review', closed: false },
  { name: 'done', closed: true },
  { name: 'rejected', closed: true },
];
export const ALL_STATUSES_FILTER = 'all';
