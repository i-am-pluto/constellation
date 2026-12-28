/** The only module that talks to codebase-memory-mcp. It never runs the tool's `install`. */
import { execFile } from 'node:child_process';
import { createHash } from 'node:crypto';
import { accessSync, constants, realpathSync, statSync } from 'node:fs';
import { homedir } from 'node:os';
import { delimiter, join, posix, resolve } from 'node:path';
import { loadContext } from '../core/files.ts';
import { saveGraphLinks, type Core, type GraphLink } from '../core/query.ts';
import { redactText } from '../core/redact.ts';
import type { App } from '../core/schema.ts';

export const CBM_VERSION = '0.13.0';

const CROSS = 'CROSS_HTTP_CALLS|CROSS_ASYNC_CALLS|CROSS_GRPC_CALLS|CROSS_GRAPHQL_CALLS|CROSS_TRPC_CALLS|CROSS_CHANNEL';
const LOCAL = 'HTTP_CALLS|ASYNC_CALLS|GRPC_CALLS|GRAPHQL_CALLS|TRPC_CALLS|EMITS';

/**
 * Cross-repo relations of one project, from the caller's side only. The tool stores each one in both projects;
 * only the caller also has the local call edge to the same node. `a.start_line` is where the calling function
 * starts (the tool records no line for the call itself).
 */
export const CROSS_QUERY = `MATCH (a)-[l:${LOCAL}]->(b)<-[r:${CROSS}]-(a) MATCH (p:Project) `
  + 'RETURN DISTINCT type(r), p.name, a.file_path, a.start_line, r.target_project, r.target_file, '
  + 'r.transport, r.url_path, r.channel_name';

export type Exec = (args: string[]) => Promise<string>;
export interface RawLink {
  relation: string; fromProject: string; fromPath: string; fromLine?: number;
  toProject: string; toPath?: string; route: string;
}

function findBinary(env: NodeJS.ProcessEnv): string {
  if (env.CSTL_CBM_BIN) return env.CSTL_CBM_BIN;
  for (const dir of (env.PATH ?? '').split(delimiter)) {
    if (!dir) continue;
    const file = join(dir, 'codebase-memory-mcp');
    try {
      accessSync(file, constants.X_OK);
      return file;
    } catch {
      // not in this directory
    }
  }
  throw new Error(`codebase-memory-mcp not found on PATH; set CSTL_CBM_BIN to the ${CBM_VERSION} binary`);
}

/** The end of the tool's output, without its log noise and without secrets. */
function excerpt(text: string): string {
  const lines = text.split('\n').filter(l => l.trim() && !/^level=(debug|info|warn)\b/.test(l));
  return redactText(lines.slice(-5).join('\n')).slice(-600);
}

function run(bin: string, args: string[], env: NodeJS.ProcessEnv, timeout: number): Promise<string> {
  const { promise, resolve: done, reject: fail } = Promise.withResolvers<string>();
  execFile(bin, args, { env, timeout, killSignal: 'SIGKILL', maxBuffer: 64 * 1024 * 1024 }, (error, stdout, stderr) => {
    if (!error) return done(stdout);
    const e = error as NodeJS.ErrnoException & { killed?: boolean; signal?: string };
    if (e.code === 'ENOENT') return fail(new Error(`cannot run ${bin}; set CSTL_CBM_BIN to the ${CBM_VERSION} binary`));
    const why = e.code === 'ERR_CHILD_PROCESS_STDIO_MAXBUFFER' ? 'printed too much output'
      : e.killed ? `did not finish within ${timeout / 1000} s`
      : e.signal ? `was killed by ${e.signal}`
      : `failed (${e.code})`;
    const detail = excerpt(`${stderr}\n${stdout}`);
    fail(new Error(`codebase-memory-mcp ${why}${detail ? `: ${detail}` : ''}`));
  });
  return promise;
}

/** Finds the binary (`CSTL_CBM_BIN`, else PATH) and checks that it is the pinned version. */
export async function cbmExec(env: NodeJS.ProcessEnv, timeout = 10 * 60_000): Promise<Exec> {
  const bin = findBinary(env);
  const out = await run(bin, ['--version'], env, Math.min(timeout, 60_000));
  const found = /^codebase-memory-mcp (\S+)/m.exec(out)?.[1];
  if (found !== CBM_VERSION) {
    throw new Error(`${bin} is ${found ? `version ${redactText(found)}` : 'not codebase-memory-mcp'}; `
      + `version ${CBM_VERSION} is required (set CSTL_CBM_BIN)`);
  }
  return args => run(bin, args, env, timeout);
}

const projectPrefix = (contextDir: string): string =>
  `cstl-${createHash('sha256').update(realpathSync(contextDir)).digest('hex').slice(0, 8)}-`;

export function projectName(contextDir: string, repoKey: string): string {
  return projectPrefix(contextDir) + repoKey;
}

function json(stdout: string, command: string): Record<string, unknown> {
  try {
    const value = JSON.parse(stdout);
    if (value && typeof value === 'object' && !Array.isArray(value)) return value;
  } catch {
    // reported below, without echoing the output
  }
  throw new Error(`unreadable output from codebase-memory-mcp ${command}`);
}

/** Reads the output of `CROSS_QUERY` asked with `--format json`. */
export function parseCrossLinks(stdout: string): RawLink[] {
  const { rows, has_more, truncated } = json(stdout, 'query_graph');
  if (!Array.isArray(rows) || !rows.every(r => Array.isArray(r) && r.length === 9)) {
    throw new Error('unreadable output from codebase-memory-mcp query_graph');
  }
  if (has_more || truncated) throw new Error('codebase-memory-mcp returned only part of the cross-repo links');
  return (rows as unknown[][]).map(row => {
    const [relation, fromProject, fromPath, line, toProject, toPath, transport, url, channel] =
      row.map(v => String(v ?? ''));
    const fromLine = Number(line);
    return {
      relation, fromProject, fromPath,
      ...(Number.isInteger(fromLine) && fromLine > 0 && { fromLine }),
      toProject,
      ...(toPath && { toPath }),
      route: redactText([transport, url || channel].filter(Boolean).join(' ')),
    };
  });
}

function appFor(apps: App[], repo: string, file: string | undefined): string {
  const inRepo = apps.filter(a => a.repo === repo);
  let best: string | undefined;
  let length = -1;
  for (const app of inRepo) {
    if (app.path === undefined || file === undefined) continue;
    // A clean repo-relative directory; '' is the repo root.
    const dir = posix.normalize(`${app.path}/`).replace(/^(\.\/|\/)+|\/+$/g, '');
    if (dir.length > length && (dir === '' || file === dir || file.startsWith(`${dir}/`))) {
      best = app.name;
      length = dir.length;
    }
  }
  return best ?? (inRepo.length === 1 ? inRepo[0].name : repo);
}

export function toAppLinks(raw: RawLink[], contextDir: string, apps: App[]): GraphLink[] {
  const prefix = projectPrefix(contextDir);
  const links = new Map<string, GraphLink>();
  for (const r of raw) {
    if (!r.fromProject.startsWith(prefix) || !r.toProject.startsWith(prefix)) continue;
    const repo = r.fromProject.slice(prefix.length);
    const src = appFor(apps, repo, r.fromPath);
    const dst = appFor(apps, r.toProject.slice(prefix.length), r.toPath);
    if (src === dst) continue;
    const type = r.relation === 'CROSS_HTTP_CALLS' ? 'calls' : r.relation.replace(/^CROSS_/, '').toLowerCase();
    const key = JSON.stringify([src, dst, type, r.route]);
    let link = links.get(key);
    if (!link) links.set(key, link = { src, dst, type, via: r.route, evidence: [] });
    const evidence = { repo, path: r.fromPath, ...(r.fromLine !== undefined && { line: r.fromLine }) };
    if (!link.evidence.some(e => e.repo === repo && e.path === evidence.path && e.line === evidence.line)) {
      link.evidence.push(evidence);
    }
  }
  return [...links.values()];
}

function repoDir(contextDir: string, key: string, path: string | undefined): string {
  if (!/^[A-Za-z0-9._-]+$/.test(key)) throw new Error('repo key may only use letters, digits, ".", "_" and "-"');
  if (!path) throw new Error(`no path for repo ${key}`);
  const dir = resolve(contextDir, path === '~' || path.startsWith('~/') ? homedir() + path.slice(1) : path);
  if (!statSync(dir, { throwIfNoEntry: false })?.isDirectory()) {
    throw new Error(`no path for repo ${key}: ${dir} is not a directory`);
  }
  return dir;
}

/**
 * Indexes the repos (all, or `only`), links them, and replaces the stored graph links with what every repo of
 * this workspace calls. Any failure keeps the previous links, so a partial run never reads as "no callers".
 */
export async function indexGraph(core: Core, exec: Exec, only?: string[]):
  Promise<{ indexed: string[]; failed: { repo: string; error: string }[]; links: number }> {
  const { contextDir } = core;
  const { workspace, apps, problems } = loadContext(contextDir);
  const broken = problems.find(p => p.file === 'workspace.yml');
  if (broken) throw new Error(`workspace.yml: ${broken.message}`);
  const all = Object.keys(workspace.repos);
  if (all.length === 0) throw new Error('workspace.yml has no repos to index');

  const failed = new Map<string, string>();
  const attempt = async (repo: string, work: () => Promise<void>) => {
    if (failed.has(repo)) return;
    try {
      await work();
    } catch (e) {
      failed.set(repo, (e as Error).message);
    }
  };
  const dirs = new Map<string, string>();
  const index = (repo: string, mode: string[]) =>
    exec(['cli', 'index_repository', '--repo-path', dirs.get(repo)!, '--name', projectName(contextDir, repo), ...mode]);

  const wanted = only?.length ? [...new Set(only)] : all;
  for (const repo of wanted) {
    if (!all.includes(repo)) failed.set(repo, 'not a repo in workspace.yml');
  }
  for (const repo of all) {
    await attempt(repo, async () => {
      dirs.set(repo, repoDir(contextDir, repo, workspace.repos[repo].path));
    });
  }

  const indexed: string[] = [];
  for (const repo of wanted) {
    await attempt(repo, async () => {
      const { status } = json(await index(repo, ['--mode', 'fast']), 'index_repository');
      if (status !== 'indexed') throw new Error('codebase-memory-mcp did not index the repo');
      indexed.push(repo);
    });
  }
  // Only this workspace's projects are targets, not '*': the tool keeps one target per call, so an unrelated
  // project serving the same route (another clone, say) would silently take the link.
  for (const repo of all) {
    const targets = all.filter(other => other !== repo)
      .flatMap(other => ['--target-projects', projectName(contextDir, other)]);
    if (targets.length === 0) continue;
    await attempt(repo, async () => {
      const out = await index(repo, ['--mode', 'cross-repo-intelligence', ...targets]);
      if (json(out, 'cross-repo pass').status !== 'success') throw new Error('the cross-repo pass did not succeed');
    });
  }
  const raw: RawLink[] = [];
  for (const repo of all) {
    await attempt(repo, async () => {
      const out = await exec(['cli', 'query_graph', '--project', projectName(contextDir, repo),
        '--query', CROSS_QUERY, '--format', 'json', '--max-rows', '99998']);
      raw.push(...parseCrossLinks(out));
    });
  }

  if (failed.size === 0) {
    const projects = new Set(all.map(repo => projectName(contextDir, repo)));
    const ours = raw.filter(r => projects.has(r.fromProject) && projects.has(r.toProject));
    saveGraphLinks(core, toAppLinks(ours, contextDir, apps), new Date().toISOString());
  }
  const links = core.db.prepare('SELECT COUNT(*) AS n FROM graph_links').get()!.n as number;
  return { indexed, failed: [...failed].map(([repo, error]) => ({ repo, error })), links };
}
