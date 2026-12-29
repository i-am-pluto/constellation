/**
 * Indexes the repos, links them, and replaces the stored graph links with what every repo of this workspace
 * calls. Any failure keeps the previous links, so a partial run never reads as "no callers".
 */
import { statSync } from 'node:fs';
import { APPS_DIR, WORKSPACE_FILE } from '../constants.ts';
import { loadContext } from '../context/load.ts';
import { resolveRepoPath } from '../context/locations.ts';
import type { App, Workspace } from '../context/model.ts';
import { errorMessage } from '../shared/errors.ts';
import type { ContextIndex } from '../store/context-index.ts';
import { countGraphLinks, saveGraphLinks } from '../store/graph-links.ts';
import type { Exec } from './cbm-process.ts';
import { indexProject, linkProject, queryCrossLinks, type RawLink } from './cbm-protocol.ts';
import { projectName } from './project-names.ts';
import { toGraphLinks } from './to-graph-links.ts';

const REPO_KEY = /^[A-Za-z0-9._-]+$/;

export interface IndexResult { indexed: string[]; failed: { repo: string; error: string }[]; links: number }

/** One indexing run over a workspace; a repo that fails a step is skipped in the later ones. */
interface Run {
  exec: Exec;
  contextDir: string;
  repos: string[];
  dirs: Map<string, string>;
  failed: Map<string, string>;
}

async function attempt(run: Run, repo: string, work: () => Promise<void> | void): Promise<void> {
  if (run.failed.has(repo)) return;
  try {
    await work();
  } catch (e) {
    run.failed.set(repo, errorMessage(e));
  }
}

/** Repos are turned into app names, so an unreadable app file would store links under the wrong app. */
function loadIndexableWorkspace(contextDir: string): { workspace: Workspace; apps: App[] } {
  const { workspace, apps, problems } = loadContext(contextDir);
  const broken = problems.find(p => p.file === WORKSPACE_FILE || p.file.startsWith(`${APPS_DIR}/`));
  if (broken) throw new Error(`${broken.file}: ${broken.message}; fix it, then index again`);
  if (Object.keys(workspace.repos).length === 0) throw new Error(`${WORKSPACE_FILE} has no repos to index`);
  return { workspace, apps };
}

function checkedRepoDir(contextDir: string, repo: string, path: string | undefined): string {
  if (!REPO_KEY.test(repo)) throw new Error('repo key may only use letters, digits, ".", "_" and "-"');
  if (!path) throw new Error(`no path for repo ${repo}`);
  const dir = resolveRepoPath(contextDir, path, process.env);
  if (!statSync(dir, { throwIfNoEntry: false })?.isDirectory()) {
    throw new Error(`no path for repo ${repo}: ${dir} is not a directory`);
  }
  return dir;
}

function rejectUnknownRepos(run: Run, wanted: string[]): void {
  for (const repo of wanted) {
    if (!run.repos.includes(repo)) run.failed.set(repo, `not a repo in ${WORKSPACE_FILE}`);
  }
}

async function resolveRepoDirs(run: Run, workspace: Workspace): Promise<void> {
  for (const repo of run.repos) {
    await attempt(run, repo, () => {
      run.dirs.set(repo, checkedRepoDir(run.contextDir, repo, workspace.repos[repo].path));
    });
  }
}

async function indexRepos(run: Run, wanted: string[]): Promise<string[]> {
  const indexed: string[] = [];
  for (const repo of wanted) {
    await attempt(run, repo, async () => {
      await indexProject(run.exec, run.dirs.get(repo)!, projectName(run.contextDir, repo));
      indexed.push(repo);
    });
  }
  return indexed;
}

/**
 * Only this workspace's projects are targets, not '*': the tool keeps one target per call, so an unrelated
 * project serving the same route (another clone, say) would silently take the link.
 */
async function linkRepos(run: Run): Promise<void> {
  for (const repo of run.repos) {
    const targets = run.repos.filter(other => other !== repo).map(other => projectName(run.contextDir, other));
    if (targets.length === 0) continue;
    await attempt(run, repo, () =>
      linkProject(run.exec, run.dirs.get(repo)!, projectName(run.contextDir, repo), targets));
  }
}

async function collectCrossLinks(run: Run): Promise<RawLink[]> {
  const links: RawLink[] = [];
  for (const repo of run.repos) {
    await attempt(run, repo, async () => {
      links.push(...await queryCrossLinks(run.exec, projectName(run.contextDir, repo)));
    });
  }
  return links;
}

function replaceGraphLinks(index: ContextIndex, run: Run, rawLinks: RawLink[], apps: App[]): void {
  const projects = new Set(run.repos.map(repo => projectName(run.contextDir, repo)));
  const ours = rawLinks.filter(raw => projects.has(raw.fromProject) && projects.has(raw.toProject));
  saveGraphLinks(index.db, toGraphLinks(ours, run.contextDir, apps), new Date().toISOString());
}

/** `onlyRepos` limits which repos are re-indexed; all are still linked and queried. */
export async function indexGraph(index: ContextIndex, exec: Exec, onlyRepos?: string[]): Promise<IndexResult> {
  const { contextDir } = index;
  const { workspace, apps } = loadIndexableWorkspace(contextDir);
  const repos = Object.keys(workspace.repos);
  const run: Run = { exec, contextDir, repos, dirs: new Map(), failed: new Map() };
  const wanted = onlyRepos?.length ? [...new Set(onlyRepos)] : repos;

  rejectUnknownRepos(run, wanted);
  await resolveRepoDirs(run, workspace);
  const indexed = await indexRepos(run, wanted);
  await linkRepos(run);
  const rawLinks = await collectCrossLinks(run);
  if (run.failed.size === 0) replaceGraphLinks(index, run, rawLinks, apps);

  const failed = [...run.failed].map(([repo, error]) => ({ repo, error }));
  return { indexed, failed, links: countGraphLinks(index.db) };
}
