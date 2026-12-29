import { HARNESSES, KINDS, type Kind } from '../constants.ts';
import { listItems } from '../context/items.ts';
import { listKey } from '../context/parse-entry.ts';
import { install } from '../install/install.ts';
import { parseChoice } from './choice.ts';
import { NONE, type Command } from './command.ts';
import { requireContextDir } from './index-session.ts';
import { printJson } from './output.ts';

const listCommand = (kind: Kind): Command => ({
  group: 'Items', synopsis: '', summary: `every ${kind} the context repo stores`, args: NONE, flags: ['context'],
  run: (_args, flags) => printJson({ [listKey(kind)]: listItems(requireContextDir(flags.context), kind) }),
});

export const ITEM_COMMANDS: Record<string, Command> = {
  ...Object.fromEntries(KINDS.map(kind => [listKey(kind), listCommand(kind)])),
  install: {
    group: 'Items', synopsis: `<${KINDS.join('|')}> <name> [--for ${HARNESSES.join('|')}] [--dry-run] [--force]`,
    summary: `put one into a harness for this user (default ${HARNESSES[0]}); --force replaces a different one`,
    args: { min: 2, max: 2 }, flags: ['context', 'for', 'dry-run', 'force'],
    run([type, name], flags) {
      printJson(install({
        contextDir: requireContextDir(flags.context),
        kind: parseChoice(type, 'the type', KINDS),
        name,
        harness: parseChoice(flags.for ?? HARNESSES[0], '--for', HARNESSES),
        dryRun: flags['dry-run'] ?? false,
        force: flags.force ?? false,
        env: process.env,
      }));
    },
  },
};
