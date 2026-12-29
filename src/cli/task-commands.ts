import { ALL_STATUSES_FILTER } from '../constants.ts';
import { addTask, listTasks, moveTask, showTask } from '../tasks/board.ts';
import { addStatus, editStatus, listStatuses, removeStatus, renameStatus } from '../tasks/columns.ts';
import type { Flags } from './args.ts';
import { answer, NONE, ONE, type Command } from './command.ts';

const TWO = { min: 2, max: 2 };

/** `--closed` and `--open` as one value; undefined when neither was given. */
function parseClosed({ closed, open }: Flags): boolean | undefined {
  if (closed && open) throw new Error('--closed and --open exclude each other');
  return closed ? true : open ? false : undefined;
}

export const TASK_COMMANDS: Record<string, Command> = {
  tasks: {
    group: 'Tasks', synopsis: `[--status <status>|${ALL_STATUSES_FILTER}] [--app <name>]`,
    summary: 'the board: its columns and the open tasks, or one column',
    args: NONE, flags: ['context', 'status', 'app'],
    run(_args, flags) {
      if (flags.app && flags.app.length > 1) throw new Error('tasks takes one --app');
      return answer(flags, index => listTasks(index, { status: flags.status, app: flags.app?.[0] }));
    },
  },
  task: {
    group: 'Tasks', synopsis: '<id>', summary: 'one task with its description and notes',
    args: ONE, flags: ['context'], run: ([id], flags) => answer(flags, index => showTask(index, id)),
  },
  'task add': {
    group: 'Tasks', synopsis: '<title...> [--app <name>]... [--body <text>]',
    summary: 'create a task in the first column',
    args: { min: 1, max: Infinity }, flags: ['context', 'app', 'body'],
    run: (words, flags) => answer(flags, index =>
      addTask(index, { title: words.join(' '), apps: flags.app ?? [], body: flags.body })),
  },
  'task move': {
    group: 'Tasks', synopsis: '<id> <status> [--note <text>]',
    summary: 'change status; also how you claim a task (fails if already there)',
    args: TWO, flags: ['context', 'note'],
    run: ([id, status], flags) => answer(flags, index => moveTask(index, id, status, flags.note)),
  },
  statuses: {
    group: 'Tasks', synopsis: '', summary: 'the columns of the board, in order',
    args: NONE, flags: ['context'], run: (_args, flags) => answer(flags, listStatuses),
  },
  'status add': {
    group: 'Tasks', synopsis: '<name> [--before <status>] [--closed]',
    summary: 'add a column; a closed one is left out of "tasks"',
    args: ONE, flags: ['context', 'before', 'closed'],
    run: ([name], flags) => answer(flags, index =>
      addStatus(index, name, { before: flags.before, closed: flags.closed ?? false })),
  },
  'status edit': {
    group: 'Tasks', synopsis: '<name> [--before <status>] [--closed|--open]', summary: 'reorder, close or reopen a column',
    args: ONE, flags: ['context', 'before', 'closed', 'open'],
    run([name], flags) {
      const closed = parseClosed(flags);
      if (closed === undefined && flags.before === undefined) {
        throw new Error('status edit needs --before, --closed or --open');
      }
      return answer(flags, index => editStatus(index, name, { before: flags.before, closed }));
    },
  },
  'status rename': {
    group: 'Tasks', synopsis: '<name> <new-name>', summary: 'rename a column and move its tasks along',
    args: TWO, flags: ['context'], run: ([from, to], flags) => answer(flags, index => renameStatus(index, from, to)),
  },
  'status remove': {
    group: 'Tasks', synopsis: '<name> [--to <status>]', summary: 'remove a column; --to says where its tasks go',
    args: ONE, flags: ['context', 'to'], run: ([name], flags) => answer(flags, index => removeStatus(index, name, flags.to)),
  },
};
