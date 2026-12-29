import { basename } from 'node:path';
import { MARKDOWN_EXT } from '../constants.ts';

const FIRST_HEADING = /^#[ \t]+(.+?)[ \t]*$/m;

/** The frontmatter `title`, else the first heading, else the file name. */
export function noteTitle(file: string, data: unknown, body: string): string {
  const title = (data as { title?: unknown } | null | undefined)?.title;
  if (typeof title === 'string' && title) return title;
  return FIRST_HEADING.exec(body)?.[1] ?? basename(file, MARKDOWN_EXT);
}
