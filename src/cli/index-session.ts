/** What every command that reads the index starts from. */
import { NO_CONTEXT_MESSAGE, WORKSPACE_FILE } from '../constants.ts';
import { databasePath, hasWorkspaceFile, resolveContextDir } from '../context/locations.ts';
import { errorCode, errorMessage, SQLITE_ERROR } from '../shared/errors.ts';
import { openContextIndex, type ContextIndex } from '../store/context-index.ts';
import { reindexIfStale } from '../store/reindex.ts';

export function requireContextDir(flag: string | undefined): string {
  const dir = resolveContextDir({ flag, cwd: process.cwd(), env: process.env });
  if (!dir) throw new Error(NO_CONTEXT_MESSAGE);
  return dir;
}

/** Runs `work` against an up to date index and closes it afterwards. */
export async function withFreshIndex<T>(
  flag: string | undefined, work: (index: ContextIndex) => T | Promise<T>,
): Promise<T> {
  const dir = requireContextDir(flag);
  if (!hasWorkspaceFile(dir)) throw new Error(`no ${WORKSPACE_FILE} in ${dir}`);
  let index: ContextIndex | undefined;
  try {
    index = openContextIndex(dir);
    reindexIfStale(index);
    return await work(index);
  } catch (e) {
    // SQLite's own messages ("file is not a database") do not say which file.
    if (errorCode(e) !== SQLITE_ERROR) throw e;
    throw new Error(`index ${databasePath(dir, process.env)}: ${errorMessage(e)}`);
  } finally {
    index?.db.close();
  }
}
