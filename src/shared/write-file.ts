import { renameSync, writeFileSync } from 'node:fs';
import { basename, dirname, join } from 'node:path';

/** Replaces the file in one step, so a reader never sees half of it. The temporary file is hidden. */
export function writeFileAtomically(file: string, content: string): void {
  const temporary = join(dirname(file), `.${basename(file)}.tmp`);
  writeFileSync(temporary, content);
  renameSync(temporary, file);
}
