import { addRole, attachSkill, describeRole, detachSkill, listRoles, removeRole, renameRole } from '../roles/catalogue.ts';
import { answer, NONE, ONE, type Command } from './command.ts';

export const ROLE_COMMANDS: Record<string, Command> = {
  roles: {
    group: 'Roles', synopsis: '', summary: 'what a connection can be for, the skills explaining each, and the apps using it',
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
    group: 'Roles', synopsis: '<role> <skill> --do <job> --when <text>',
    summary: 'attach skills/<skill>/SKILL.md to a role; "how" returns it for every connection of that role',
    args: { min: 2, max: 2 }, flags: ['context', 'do', 'when'],
    run([name, skill], flags) {
      const { do: job, when } = flags;
      if (!job || !when) throw new Error('role attach needs --do <job> and --when <text>');
      return answer(flags, index => attachSkill(index, name, { do: job, skill, when }));
    },
  },
  'role detach': {
    group: 'Roles', synopsis: '<role> <skill> [--do <job>]', summary: 'take a skill off a role; the file stays',
    args: { min: 2, max: 2 }, flags: ['context', 'do'],
    run: ([name, skill], flags) => answer(flags, index => detachSkill(index, name, skill, flags.do)),
  },
};
