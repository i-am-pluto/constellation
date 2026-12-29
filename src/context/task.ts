/** One `tasks/<id>.md` file. Frontmatter this module does not know about is kept when a task is rewritten. */
import { basename } from 'node:path';
import { MARKDOWN_EXT } from '../constants.ts';
import { isAbsent, readList, readMap, readString, type Raw } from './fields.ts';
import { noteTitle } from './note-title.ts';
import { splitFrontmatter, toYaml } from './yaml.ts';

/** A task with no `status` is in the board's first column. */
export interface Task { id: string; title: string; status?: string; apps: string[]; body: string }
export interface TaskFile { task: Task; frontmatter: Raw }

export function parseTaskFile(file: string, text: string): TaskFile {
  const { data, body } = splitFrontmatter(text);
  const frontmatter = isAbsent(data) ? {} : readMap(data, 'frontmatter');
  const task: Task = {
    id: basename(file, MARKDOWN_EXT),
    title: noteTitle(file, frontmatter, body),
    ...(!isAbsent(frontmatter.status) && { status: readString(frontmatter.status, 'status') }),
    apps: readList(frontmatter.apps, 'apps', readString),
    body,
  };
  return { task, frontmatter };
}

export const renderTaskFile = (frontmatter: Raw, body: string): string => `---\n${toYaml(frontmatter)}---\n${body}`;
