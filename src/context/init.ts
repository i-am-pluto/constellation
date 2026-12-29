/** Creates a context repo and points the user config at it. */
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { AGENTS_DIR, CONTEXT_SUBDIRS, EMPTY_WORKSPACE, PLUGINS_DIR, SKILLS_DIR, WORKSPACE_FILE } from '../constants.ts';
import { ALREADY_EXISTS, errorCode, NOT_FOUND } from '../shared/errors.ts';
import { userConfigPath } from './locations.ts';

type Config = Record<string, unknown>;

function readConfig(file: string, force: boolean): Config {
  try {
    return JSON.parse(readFileSync(file, 'utf8'));
  } catch (e) {
    if (errorCode(e) !== NOT_FOUND && !force) throw new Error(`cannot read ${file}; fix it or pass --force`);
    return {};
  }
}

function assertNotPointingElsewhere(config: Config, configFile: string, dir: string): void {
  const current = config?.context;
  if (current && resolve(dirname(configFile), String(current)) !== dir) {
    throw new Error(`${configFile} already points at ${current}; pass --force to replace it`);
  }
}

function createContextLayout(dir: string): void {
  for (const subdir of [...CONTEXT_SUBDIRS, SKILLS_DIR, AGENTS_DIR, PLUGINS_DIR]) mkdirSync(join(dir, subdir), { recursive: true });
  try {
    writeFileSync(join(dir, WORKSPACE_FILE), EMPTY_WORKSPACE, { flag: 'wx' });
  } catch (e) {
    if (errorCode(e) !== ALREADY_EXISTS) throw e;
  }
}

function writeConfig(file: string, config: Config): void {
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file, `${JSON.stringify(config, null, 2)}\n`);
}

/** Returns the absolute path of the context repo. */
export function initContextRepo(target: string, opts: { force: boolean; env: NodeJS.ProcessEnv }): string {
  const dir = resolve(target);
  const configFile = userConfigPath(opts.env);
  const config = readConfig(configFile, opts.force);
  if (!opts.force) assertNotPointingElsewhere(config, configFile, dir);
  createContextLayout(dir);
  writeConfig(configFile, { ...config, context: dir });
  return dir;
}
