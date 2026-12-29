/** Values shared across modules. */

export const CLI_NAME = 'cstl';

export const ENV = {
  context: 'CSTL_CONTEXT',
  database: 'CSTL_DB',
  graphBinary: 'CSTL_CBM_BIN',
  configHome: 'XDG_CONFIG_HOME',
  dataHome: 'XDG_DATA_HOME',
  home: 'HOME',
  claudeConfig: 'CLAUDE_CONFIG_DIR',
  ompAgentDir: 'PI_CODING_AGENT_DIR',
} as const;

export const WORKSPACE_FILE = 'workspace.yml';
export const EMPTY_WORKSPACE = 'repos: {}\n';
export const APPS_DIR = 'apps';
export const DECISIONS_DIR = 'decisions';
export const TASKS_DIR = 'tasks';
export const CONTEXT_SUBDIRS = [APPS_DIR, DECISIONS_DIR, TASKS_DIR] as const;
export const MARKDOWN_EXT = '.md';
export const SKILLS_DIR = 'skills';
export const SKILL_FILE = 'SKILL.md';
export const AGENTS_DIR = 'agents';
export const PLUGINS_DIR = 'plugins';
/** Makes a folder under `plugins/` a plugin stored here; `plugin.yml` makes it one published elsewhere. */
export const PLUGIN_MANIFEST = '.claude-plugin/plugin.json';
export const PUBLISHED_PLUGIN_FILE = 'plugin.yml';

/** What a context repo can hand to an agent, and the harnesses it can be installed into. */
export const KINDS = ['skill', 'agent', 'plugin'] as const;
export type Kind = (typeof KINDS)[number];
export const HARNESSES = ['claude', 'omp'] as const;
export type Harness = (typeof HARNESSES)[number];
/** App, skill, agent and plugin names: safe as a file or directory name. */
export const NAME_PATTERN = /^[a-z0-9][a-z0-9._-]*$/;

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

/** What a connection can be for, until a workspace defines its own `roles`. */
export const DEFAULT_ROLES: readonly { name: string; description: string }[] = [
  { name: 'logs', description: 'where the logs are searched' },
  { name: 'metrics', description: 'dashboards and time series' },
  { name: 'traces', description: 'request traces' },
  { name: 'alerts', description: 'where alerts come from' },
  { name: 'runtime', description: 'what is running, and where' },
  { name: 'database', description: 'where the data is kept' },
  { name: 'docs', description: 'documentation and runbooks' },
  { name: 'tracking', description: 'issues and tickets' },
  { name: 'comms', description: 'chat and notifications' },
  { name: 'cost', description: 'spend' },
  { name: 'source', description: 'code hosting and CI' },
  { name: 'directory', description: 'where the app is catalogued' },
];
