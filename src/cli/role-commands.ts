import { KINDS, type Kind } from '../constants.ts';
import { addRole, attach, describeRole, detach, listRoles, removeRole, renameRole } from '../roles/catalogue.ts';
import { parseChoice } from './choice.ts';
import { answer, NONE, ONE, type Command } from './command.ts';

const parseKind = (type: string | undefined): Kind => parseChoice(type ?? 'skill', '--type', KINDS);

export const ROLE_COMMANDS: Record<string, Command> = {
  roles: {
    group: 'Roles', synopsis: '', summary: 'what a connection can be for, what each lists, and the apps using it',
    args: NONE, flags: ['context'], run: (_args, flags) => answer(flags, listRoles),
  },
  'role add': {
    group: 'Roles', synopsis: '<name> [--description <text>]', summary: 'add a role',
    args: ONE, flags: ['context', 'description'],
    run: ([name], flags) => answer(flags, index => addRole(index, name, flags.description)),
  },
  'role edit': {
    group: 'Roles', synopsis: '<name> --description <text>', summary: 'describe a role',
    args: ONE, flags: ['context', 'description'],
    run([name], flags) {
      const { description } = flags;
      if (description === undefined) throw new Error('role edit needs --description <text>');
      return answer(flags, index => describeRole(index, name, description));
    },
  },
  'role rename': {
    group: 'Roles', synopsis: '<name> <new-name>', summary: 'rename a role, in the app files too',
    args: { min: 2, max: 2 }, flags: ['context'],
    run: ([from, to], flags) => answer(flags, index => renameRole(index, from, to)),
  },
  'role remove': {
    group: 'Roles', synopsis: '<name> [--to <role>]', summary: 'remove a role; --to says what its connections become',
    args: ONE, flags: ['context', 'to'], run: ([name], flags) => answer(flags, index => removeRole(index, name, flags.to)),
  },
  'role attach': {
    group: 'Roles', synopsis: `<role> <name> --do <job> --when <text> [--type ${KINDS.join('|')}]`,
    summary: 'attach a skill (default), agent or plugin; "how" returns it for every connection of that role',
    args: { min: 2, max: 2 }, flags: ['context', 'do', 'when', 'type'],
    run([name, item], flags) {
      const { do: job, when } = flags;
      if (!job || !when) throw new Error('role attach needs --do <job> and --when <text>');
      const kind = parseKind(flags.type);
      return answer(flags, index => attach(index, name, kind, { do: job, [kind]: item, when }));
    },
  },
  'role detach': {
    group: 'Roles', synopsis: `<role> <name> [--do <job>] [--type ${KINDS.join('|')}]`,
    summary: 'take an item off a role; its file stays',
    args: { min: 2, max: 2 }, flags: ['context', 'do', 'type'],
    run([name, item], flags) {
      const kind = parseKind(flags.type);
      return answer(flags, index => detach(index, name, kind, item, flags.do));
    },
  },
};
