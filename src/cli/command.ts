/** What a command is, and the helpers its handlers share. */
import type { ContextIndex } from '../store/context-index.ts';
import type { FlagName, Flags } from './args.ts';
import { withFreshIndex } from './index-session.ts';
import { printJson } from './output.ts';

export interface Command {
  group: 'Questions' | 'Tasks' | 'Roles' | 'Items' | 'Upkeep';
  /** The arguments and flags after the command name, as shown in help. */
  synopsis: string;
  summary: string;
  /** How many positional arguments it takes. */
  args: { min: number; max: number };
  /** The flags it reads; any other is an error, so none is silently ignored. */
  flags: FlagName[];
  run(args: string[], flags: Flags): void | Promise<void>;
}

export const NONE = { min: 0, max: 0 };
export const ONE = { min: 1, max: 1 };

/** Prints what `query` finds in an up to date index. */
export async function answer(flags: Flags, query: (index: ContextIndex) => unknown): Promise<void> {
  printJson(await withFreshIndex(flags.context, query));
}
