/** Writes exported context files without destroying work that is already there. */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { APPS_DIR, EMPTY_WORKSPACE, TASKS_DIR, WORKSPACE_FILE } from '../constants.ts';
import { listMarkdownFiles } from '../context/files.ts';

/** The untouched `workspace.yml` of `cstl init` holds nothing worth keeping. */
const isBlankWorkspace = (name: string, file: string): boolean =>
  name === WORKSPACE_FILE && readFileSync(file, 'utf8') === EMPTY_WORKSPACE;

function assertNothingToOverwrite(outDir: string, names: Iterable<string>): void {
  const apps = join(outDir, APPS_DIR);
  if (listMarkdownFiles(apps).length) throw new Error(`${apps} already has app files; pass --force to overwrite`);
  for (const name of names) {
    const file = join(outDir, name);
    if (existsSync(file) && !isBlankWorkspace(name, file)) {
      throw new Error(`${file} already exists; pass --force to overwrite`);
    }
  }
}

/**
 * Writes the files under `outDir`. Without `overwrite` it refuses a directory with apps, or with any file it
 * would replace. Nothing is deleted: returns the app and task files already there that were not written now.
 */
export function writeExport(outDir: string, files: Map<string, string>, opts: { overwrite: boolean }): string[] {
  if (!opts.overwrite) assertNothingToOverwrite(outDir, files.keys());
  for (const [name, content] of files) {
    const file = join(outDir, name);
    mkdirSync(dirname(file), { recursive: true });
    writeFileSync(file, content);
  }
  return [APPS_DIR, TASKS_DIR]
    .flatMap(subdir => listMarkdownFiles(join(outDir, subdir)).map(name => `${subdir}/${name}`))
    .filter(name => !files.has(name));
}
