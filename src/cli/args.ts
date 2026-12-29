import { parseArgs } from 'node:util';

const OPTIONS = {
  context: { type: 'string' },
  force: { type: 'boolean' },
  direction: { type: 'string' },
  out: { type: 'string' },
  container: { type: 'string' },
  input: { type: 'string' },
  status: { type: 'string' },
  app: { type: 'string', multiple: true },
  body: { type: 'string' },
  note: { type: 'string' },
  description: { type: 'string' },
  do: { type: 'string' },
  when: { type: 'string' },
  before: { type: 'string' },
  closed: { type: 'boolean' },
  open: { type: 'boolean' },
  to: { type: 'string' },
  type: { type: 'string' },
  for: { type: 'string' },
  'dry-run': { type: 'boolean' },
  help: { type: 'boolean', short: 'h' },
} as const;

export function parseCommandLine(argv: string[]) {
  const { values, positionals } = parseArgs({ args: argv, allowPositionals: true, options: OPTIONS });
  return { words: positionals, flags: values };
}

export type Flags = ReturnType<typeof parseCommandLine>['flags'];
export type FlagName = keyof Flags;
