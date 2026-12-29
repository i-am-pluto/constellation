/** Matches the words on the command line to a command, or says exactly what is wrong with them. */
import { CLI_NAME } from '../constants.ts';
import type { FlagName, Flags } from './args.ts';
import type { Command } from './command.ts';
import { COMMANDS } from './commands.ts';
import { commandUsage, HELP_HINT } from './usage.ts';

export interface Invocation { name: string; command: Command; args: string[] }

/** Subcommands are matched first. Returns undefined when the first words name no command. */
export function findCommand(words: string[]): Invocation | undefined {
  for (const length of [2, 1]) {
    const name = words.slice(0, length).join(' ');
    const command = COMMANDS.get(name);
    if (command) return { name, command, args: words.slice(length) };
  }
  return undefined;
}

function unknownCommand(word: string): Error {
  return new Error(`unknown command "${word}". Commands: ${[...COMMANDS.keys()].join(', ')}. ${HELP_HINT}`);
}

export function resolveCommand(words: string[], flags: Flags): Invocation {
  const invocation = findCommand(words);
  if (!invocation) throw unknownCommand(words[0]);
  const { name, command, args } = invocation;
  const unused = (Object.keys(flags) as FlagName[]).find(flag => !command.flags.includes(flag));
  if (unused) throw new Error(`${CLI_NAME} ${name} does not take --${unused}\n${commandUsage(name, command)}`);
  if (args.length < command.args.min || args.length > command.args.max) {
    throw new Error(`wrong number of arguments\n${commandUsage(name, command)}`);
  }
  return invocation;
}
