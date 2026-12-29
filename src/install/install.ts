/** Puts a stored skill, agent or plugin into a harness for the current user. */
import { spawnSync } from 'node:child_process';
import {
  lstatSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, renameSync, rmSync, writeFileSync,
} from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join } from 'node:path';
import { CLI_NAME, ENV, MARKDOWN_EXT, type Harness, type Kind } from '../constants.ts';
import { findItem, parseAgent, parseManifest, parsePublishedPlugin, type PublishedPlugin } from '../context/items.ts';
import { toYaml } from '../context/yaml.ts';
import { errorCode, errorMessage, NOT_FOUND } from '../shared/errors.ts';
import { redactText } from '../shared/redact.ts';
import { writeFileAtomically } from '../shared/write-file.ts';

/** A marketplace may have to be cloned first. */
const INSTALL_TIMEOUT_MS = 300_000;
const OUTPUT_TAIL = 2000;

export interface InstallRequest {
  contextDir: string; kind: Kind; name: string; harness: Harness;
  dryRun: boolean; force: boolean; env: NodeJS.ProcessEnv;
}
type State = 'absent' | 'same' | 'different';
export type Installed =
  & { kind: Kind; name: string; for: Harness; dry_run?: true; note?: string }
  & (
    | { status: 'installed' | 'replaced' | 'unchanged'; target: string } & Changes
    | { status: 'ran'; command: string[] }
  );
/** What a dry run of a folder shows: what would be written, what of it can run, and what would be lost. */
interface Changes { files?: string[]; executable?: string[]; removes?: string[] }

function harnessDir(harness: Harness, env: NodeJS.ProcessEnv): string {
  const home = env[ENV.home] || homedir();
  if (harness === 'omp') return env[ENV.ompAgentDir] || join(home, '.omp', 'agent');
  return env[ENV.claudeConfig] || join(home, '.claude');
}

const statOf = (path: string) => lstatSync(path, { throwIfNoEntry: false });

type Entry = [path: string, content: Buffer | null, executable: boolean];

/** Every file and folder below `root`, with what makes two copies equal. Throws on anything else, links included. */
function snapshot(root: string, below = ''): Entry[] {
  return readdirSync(join(root, below)).sort().flatMap((name): Entry[] => {
    const path = join(below, name);
    const stat = lstatSync(join(root, path));
    if (stat.isDirectory()) return [[path, null, false], ...snapshot(root, path)];
    if (!stat.isFile()) throw new Error(`${join(root, path)} is not a regular file`);
    return [[path, readFileSync(join(root, path)), (stat.mode & 0o111) !== 0]];
  });
}

/** Null when the target cannot be read as a plain folder. */
function readTarget(target: string): Entry[] | null {
  if (!statOf(target)?.isDirectory()) return null;
  try {
    return snapshot(target);
  } catch {
    return null;
  }
}

function compareFolders(source: Entry[], target: string, found: Entry[] | null): State {
  if (!statOf(target)) return 'absent';
  const same = found?.length === source.length && source.every(([path, content, executable], i) => {
    const [otherPath, otherContent, otherExecutable] = found[i];
    return path === otherPath && executable === otherExecutable
      && (content === null ? otherContent === null : otherContent !== null && content.equals(otherContent));
  });
  return same ? 'same' : 'different';
}

function folderChanges(source: Entry[], found: Entry[] | null): Changes {
  const files = source.filter(([, content]) => content !== null);
  const kept = new Set(source.map(([path]) => path));
  const executable = files.filter(entry => entry[2]).map(([path]) => path);
  const removes = (found ?? []).filter(([path]) => !kept.has(path)).map(([path]) => path);
  return {
    files: files.map(([path]) => path),
    ...(executable.length && { executable }), ...(removes.length && { removes }),
  };
}

/**
 * Writes exactly what was read and checked. The old folder is moved aside, not deleted, until the new one is in
 * place, so a failure leaves it as it was.
 */
function writeFolder(entries: Entry[], target: string): void {
  mkdirSync(dirname(target), { recursive: true });
  // Beside the target so that renaming works, and unique so that nothing left over is merged in.
  const work = mkdtempSync(join(dirname(target), `.${CLI_NAME}-`));
  const fresh = join(work, 'new');
  const old = join(work, 'old');
  let keepWork = false;
  try {
    mkdirSync(fresh);
    for (const [path, content, executable] of entries) {
      if (content === null) mkdirSync(join(fresh, path));
      else writeFileSync(join(fresh, path), content, { mode: executable ? 0o755 : 0o644 });
    }
    const replacing = statOf(target) !== undefined;
    if (replacing) renameSync(target, old);
    try {
      renameSync(fresh, target);
    } catch (e) {
      if (replacing) {
        keepWork = true;
        renameSync(old, target);
        keepWork = false;
      }
      throw e;
    }
  } finally {
    // Never deleted while it holds the only copy of the old folder.
    if (!keepWork) rmSync(work, { recursive: true, force: true });
  }
}

function compareFile(content: string, target: string): State {
  const stat = statOf(target);
  if (!stat) return 'absent';
  return stat.isFile() && readFileSync(target, 'utf8') === content ? 'same' : 'different';
}

function renderAgent(name: string, source: string, harness: Harness): string {
  const agent = parseAgent(name, readFileSync(source, 'utf8'));
  const { name: _, description: __, ...extra } = agent[harness] ?? {};
  return `---\n${toYaml({ name, description: agent.description, ...extra })}---\n${agent.body}`;
}

/** Writes `target` unless it already matches; a different one needs `force`. */
function place(
  request: InstallRequest, target: string, state: State, write: () => void, changes: Changes = {},
): Installed {
  const { kind, name, harness, dryRun, force } = request;
  const base = { kind, name, for: harness, ...(dryRun && { dry_run: true as const, ...changes }), target };
  if (state === 'same') return { ...base, status: 'unchanged' };
  if (state === 'different' && !force) {
    throw new Error(`${target} exists and differs; pass --force to replace it`);
  }
  if (!dryRun) write();
  return {
    ...base, status: state === 'absent' ? 'installed' : 'replaced', note: 'a new session may be needed to see it',
  };
}

function pluginCommand({ source, marketplace }: PublishedPlugin, harness: Harness): string[] {
  if (!marketplace) return [harness, 'plugin', 'install', source];
  if (harness === 'omp') {
    throw new Error(`omp takes no marketplace at install; run: omp plugin marketplace add ${marketplace}\n`
      + `then: omp plugin install ${source}`);
  }
  // With --marketplace, Claude takes the bare plugin name.
  return [harness, 'plugin', 'install', source.split('@')[0], '--marketplace', marketplace];
}

/** omp treats an unknown `name@x` as an npm package and runs its code, so the marketplace must be one it has. */
function requireMarketplace(source: string, env: NodeJS.ProcessEnv): void {
  const marketplace = source.split('@')[1];
  const output = runHarness(['omp', 'plugin', 'marketplace', 'list'], env);
  if (!output.split('\n').some(line => /^\s/.test(line) && line.trim().split(/\s+/)[0] === marketplace)) {
    throw new Error(`omp has no marketplace "${marketplace}"; add it with: omp plugin marketplace add <source>`);
  }
}

/** No shell, and no stdin: a confirmation the harness asks for cannot be answered from here. */
function runHarness(command: string[], env: NodeJS.ProcessEnv): string {
  const [program, ...args] = command;
  const result = spawnSync(program, args, {
    env, stdio: ['ignore', 'pipe', 'pipe'], encoding: 'utf8', timeout: INSTALL_TIMEOUT_MS,
  });
  if (result.error) {
    const reason = errorCode(result.error) === NOT_FOUND ? 'not found on PATH' : errorMessage(result.error);
    throw new Error(`${program}: ${reason}`);
  }
  if (result.status !== 0) {
    const output = redactText(`${result.stdout}${result.stderr}`.trim()).slice(-OUTPUT_TAIL);
    throw new Error(`${command.join(' ')} failed (${result.status ?? result.signal}):\n${output}`);
  }
  return result.stdout;
}

function runPluginInstall(request: InstallRequest, plugin: PublishedPlugin): Installed {
  const { kind, name, harness, dryRun, force, env } = request;
  if (force) throw new Error('--force does not apply to a published plugin');
  const command = pluginCommand(plugin, harness);
  if (harness === 'omp') requireMarketplace(plugin.source, env);
  const base = { kind, name, for: harness, status: 'ran' as const, command };
  if (dryRun) return { ...base, dry_run: true };
  runHarness(command, env);
  return { ...base, note: 'a new session may be needed to see it' };
}

export function install(request: InstallRequest): Installed {
  const { contextDir, kind, name, harness, env } = request;
  const item = findItem(contextDir, kind, name);
  if (!item) throw new Error(`no ${kind} "${name}". Run: ${CLI_NAME} ${kind}s`);
  const root = harnessDir(harness, env);
  if (item.kind === 'agent') {
    const content = renderAgent(name, item.path, harness);
    const target = join(root, 'agents', name + MARKDOWN_EXT);
    if (statOf(target)?.isDirectory()) throw new Error(`${target} is a directory; move it away first`);
    return place(request, target, compareFile(content, target), () => {
      mkdirSync(dirname(target), { recursive: true });
      writeFileAtomically(target, content);
    });
  }
  if (item.kind === 'plugin') {
    if (item.published) return runPluginInstall(request, parsePublishedPlugin(readFileSync(item.path, 'utf8')));
    if (harness !== 'claude') throw new Error('a stored plugin can only be installed for claude');
    // Claude loads it under the manifest's name, so a wrong one could pose as another plugin.
    parseManifest(name, readFileSync(item.path, 'utf8'));
  }
  // A stored plugin is its whole folder, two levels above its manifest. Claude loads it from `skills/`.
  const source = item.kind === 'skill' ? dirname(item.path) : dirname(dirname(item.path));
  const files = snapshot(source);
  const target = join(root, 'skills', name);
  const found = readTarget(target);
  return place(request, target, compareFolders(files, target, found), () => writeFolder(files, target),
    folderChanges(files, found));
}
