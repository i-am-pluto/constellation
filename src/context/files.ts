/** Which files a context repo is made of. */
import { readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { CONTEXT_SUBDIRS, MARKDOWN_EXT, WORKSPACE_FILE } from '../constants.ts';
import { errorCode, NOT_FOUND } from '../shared/errors.ts';
import { sha256Hex } from '../shared/hash.ts';

/** Sorted markdown file names in a directory. A missing directory is empty. */
export function listMarkdownFiles(dir: string): string[] {
  try {
    return readdirSync(dir).filter(name => name.endsWith(MARKDOWN_EXT)).sort();
  } catch (e) {
    if (errorCode(e) === NOT_FOUND) return [];
    throw e;
  }
}

/** Relative paths of the visible markdown files in one context subdirectory. */
export function listContextMarkdown(contextDir: string, subdir: string): string[] {
  return listMarkdownFiles(join(contextDir, subdir))
    .filter(name => !name.startsWith('.'))
    .map(name => `${subdir}/${name}`);
}

/** Raise when files are read differently, so an index built by an older version is rebuilt. */
const PARSER_VERSION = '2';

/** Changes whenever a file `loadContext` reads is added, removed or edited. */
export function contextFingerprint(contextDir: string): string {
  const files = [WORKSPACE_FILE, ...CONTEXT_SUBDIRS.flatMap(subdir => listContextMarkdown(contextDir, subdir))];
  const stamps = files.flatMap(file => {
    const stat = statSync(join(contextDir, file), { throwIfNoEntry: false });
    return stat ? [`${file}:${stat.mtimeMs}:${stat.size}`] : [];
  });
  return sha256Hex([PARSER_VERSION, ...stamps.sort()].join('\n'));
}
