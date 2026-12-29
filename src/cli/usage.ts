/** Help and usage-error texts. */
import { CLI_NAME } from '../constants.ts';
import type { Command } from './command.ts';
import { COMMANDS } from './commands.ts';

export const HELP_HINT = `Run: ${CLI_NAME} help`;

const signature = (name: string, { synopsis }: Command): string => synopsis ? `${name} ${synopsis}` : name;

export const commandUsage = (name: string, command: Command): string =>
  `usage: ${CLI_NAME} ${signature(name, command)}\n  ${command.summary}`;

function commandList(group: Command['group']): string {
  return [...COMMANDS]
    .filter(([, command]) => command.group === group)
    .map(([name, command]) => `  ${signature(name, command)}\n      ${command.summary}`)
    .join('\n');
}

export const helpText = (): string => `${CLI_NAME}: which apps exist, who owns them and who calls whom.

usage: ${CLI_NAME} <command> [--context <dir>]

Questions:
${commandList('Questions')}

<name> is an app name or alias. An unknown one answers {"found":false} with suggestions.
"notes" in an answer says what it may be missing. "repos" gives the directory of each repo cited in "evidence".

Tasks:
${commandList('Tasks')}

Roles of connections (an app's logs, database, ...):
${commandList('Roles')}

Skills, agents and plugins:
${commandList('Items')}

Upkeep:
${commandList('Upkeep')}

Every command prints one JSON value on stdout. Errors are text on stderr with exit code 1.`;
