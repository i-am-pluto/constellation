/** Entry point of the `cstl` command. */
import { parseCommandLine } from './cli/args.ts';
import { findCommand, resolveCommand } from './cli/resolve-command.ts';
import { commandUsage, helpText } from './cli/usage.ts';
import { errorMessage } from './shared/errors.ts';

const HELP_COMMAND = 'help';

/** `help`, `help <command>` and `<command> --help`. */
function printHelp(words: string[]): void {
  const found = findCommand(words);
  console.log(found ? commandUsage(found.name, found.command) : helpText());
}

async function main(argv: string[]): Promise<void> {
  const { words, flags } = parseCommandLine(argv);
  if (words.length === 0) return console.log(helpText());
  if (words[0] === HELP_COMMAND) return printHelp(words.slice(1));
  if (flags.help) return printHelp(words);
  const { command, args } = resolveCommand(words, flags);
  await command.run(args, flags);
}

try {
  await main(process.argv.slice(2));
} catch (e) {
  console.error(errorMessage(e));
  process.exitCode = 1;
}
