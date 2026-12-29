/** Projects are named per context repo, so two workspaces do not overwrite each other's graph. */
import { realpathSync } from 'node:fs';
import { CLI_NAME } from '../constants.ts';
import { sha256Hex } from '../shared/hash.ts';

const HASH_LENGTH = 8;

export const projectPrefix = (contextDir: string): string =>
  `${CLI_NAME}-${sha256Hex(realpathSync(contextDir)).slice(0, HASH_LENGTH)}-`;

export const projectName = (contextDir: string, repoKey: string): string => projectPrefix(contextDir) + repoKey;
