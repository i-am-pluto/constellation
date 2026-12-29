/** One entry per command: how it is called, what it takes and what it does. The help text is built from these. */
import { readFileSync } from 'node:fs';
import { DEFAULT_DIRECTION, DIRECTIONS } from '../constants.ts';
import { initContextRepo } from '../context/init.ts';
import { loadContext } from '../context/load.ts';
import { itemProblems } from '../context/items.ts';
import { CBM_VERSION, connectCbm } from '../graph/cbm-process.ts';
import { indexGraph } from '../graph/index-graph.ts';
import { parseDump, readDump } from '../legacy/dump.ts';
import { exportDump } from '../legacy/export/export-dump.ts';
import { writeExport } from '../legacy/write-export.ts';
import { listApps } from '../queries/apps.ts';
import { findHere } from '../queries/here.ts';
import { search } from '../queries/search.ts';
import { errorMessage } from '../shared/errors.ts';
import { getMeta, META_KEYS } from '../store/database.ts';
import { countGraphLinks } from '../store/graph-links.ts';
import { reindex } from '../store/reindex.ts';
import { answerApp, answerHow, answerLinks } from './answers.ts';
import type { Flags } from './args.ts';
import { answer, NONE, ONE, type Command } from './command.ts';
import { parseDirection } from './direction.ts';
import { requireContextDir, withFreshIndex } from './index-session.ts';
import { ITEM_COMMANDS } from './item-commands.ts';
import { printJson } from './output.ts';
import { ROLE_COMMANDS } from './role-commands.ts';
import { TASK_COMMANDS } from './task-commands.ts';

const DEFAULT_LEGACY_CONTAINER = 'constellation-db-1';

function initCommand([target]: string[], flags: Flags): void {
  printJson({ context: initContextRepo(target, { force: flags.force ?? false, env: process.env }) });
}

function checkCommand(_args: string[], flags: Flags): void {
  const dir = requireContextDir(flags.context);
  const context = loadContext(dir);
  const problems = [...context.problems, ...itemProblems(dir, context)];
  printJson({ problems });
  if (problems.length) process.exitCode = 1;
}

function linksCommand([name]: string[], flags: Flags): Promise<void> {
  const direction = parseDirection(flags.direction);
  return answer(flags, index => answerLinks(index, name, direction));
}

async function graphIndexCommand(repos: string[], flags: Flags): Promise<void> {
  const result = await withFreshIndex(flags.context, async index =>
    indexGraph(index, await connectCbm(process.env), repos));
  printJson(result);
  if (result.failed.length) process.exitCode = 1;
}

/** The pinned version when the binary can be run, else why it cannot. */
async function probeCbm(): Promise<{ version: string | null; error?: string }> {
  try {
    await connectCbm(process.env);
    return { version: CBM_VERSION };
  } catch (e) {
    return { version: null, error: errorMessage(e) };
  }
}

function graphStatusCommand(_args: string[], flags: Flags): Promise<void> {
  return answer(flags, async ({ db }) => ({
    ...await probeCbm(),
    graph_indexed_at: getMeta(db, META_KEYS.graphIndexedAt) ?? null,
    links: countGraphLinks(db),
  }));
}

async function exportLegacyCommand(_args: string[], flags: Flags): Promise<void> {
  if (!flags.out) throw new Error('export-legacy needs --out <dir>');
  const dump = flags.input
    ? parseDump(readFileSync(flags.input, 'utf8'))
    : await readDump(flags.container ?? DEFAULT_LEGACY_CONTAINER);
  const { files, counts } = exportDump(dump);
  const leftover = writeExport(flags.out, files, { overwrite: flags.force ?? false });
  // Kept: some may be written by hand. The rest describe what is gone and should be removed by a person.
  printJson({ ...counts, ...(leftover.length && { leftover }) });
}

/** A two-word name is a subcommand. In help, commands appear in this order. */
export const COMMANDS = new Map<string, Command>(Object.entries({
  here: {
    group: 'Questions', synopsis: '', summary: 'the app and repo of the current directory (null when unknown)',
    args: NONE, flags: ['context'],
    run: (_args, flags) => answer(flags, index => findHere(index, process.cwd(), process.env)),
  },
  apps: {
    group: 'Questions', synopsis: '', summary: 'every app with its description and owners',
    args: NONE, flags: ['context'], run: (_args, flags) => answer(flags, listApps),
  },
  app: {
    group: 'Questions', synopsis: '<name>', summary: 'one app: owners, docs, links, connections, facts',
    args: ONE, flags: ['context'], run: ([name], flags) => answer(flags, index => answerApp(index, name)),
  },
  links: {
    group: 'Questions', synopsis: `<name> [--direction ${DIRECTIONS.join('|')}]`,
    summary: `"in" is what calls it, "out" is what it calls (default ${DEFAULT_DIRECTION})`,
    args: ONE, flags: ['context', 'direction'], run: linksCommand,
  },
  how: {
    group: 'Questions', synopsis: '<app> <role|app>',
    summary: 'how the app reaches a role (logs, database, ...) or another app, and what to use for it',
    args: { min: 2, max: 2 }, flags: ['context'],
    run: ([app, target], flags) => answer(flags, index => answerHow(index, app, target)),
  },
  search: {
    group: 'Questions', synopsis: '<words...>', summary: 'search apps, decisions and tasks',
    args: { min: 1, max: Infinity }, flags: ['context'],
    run: (words, flags) => answer(flags, index => search(index, words.join(' '))),
  },
  ...TASK_COMMANDS,
  ...ROLE_COMMANDS,
  ...ITEM_COMMANDS,
  init: {
    group: 'Upkeep', synopsis: '<dir> [--force]', summary: 'create a context repo and point this user at it',
    args: ONE, flags: ['force'], run: initCommand,
  },
  check: {
    group: 'Upkeep', synopsis: '', summary: 'report unreadable, unusable and missing files; exit 1 if any',
    args: NONE, flags: ['context'], run: checkCommand,
  },
  reindex: {
    group: 'Upkeep', synopsis: '', summary: 'rebuild the search index (questions already do when files change)',
    args: NONE, flags: ['context'], run: (_args, flags) => answer(flags, reindex),
  },
  'graph index': {
    group: 'Upkeep', synopsis: '[repo...]', summary: 'index the code and store who calls whom; can take minutes',
    args: { min: 0, max: Infinity }, flags: ['context'], run: graphIndexCommand,
  },
  'graph status': {
    group: 'Upkeep', synopsis: '', summary: 'code graph binary, last index and link count',
    args: NONE, flags: ['context'], run: graphStatusCommand,
  },
  'export-legacy': {
    group: 'Upkeep', synopsis: '--out <dir> [--container <name>] [--input <dump.json>] [--force]',
    summary: `write the previous app's graph as context files (container ${DEFAULT_LEGACY_CONTAINER})`,
    args: NONE, flags: ['out', 'container', 'input', 'force'], run: exportLegacyCommand,
  },
} satisfies Record<string, Command>));
