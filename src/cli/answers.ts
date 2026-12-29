/** Query results as the CLI prints them: with the directory of every repo cited, so evidence can be opened. */
import type { Evidence } from '../context/model.ts';
import { readRepoDirs } from '../context/repos.ts';
import { appLinks } from '../queries/app-links.ts';
import { getApp } from '../queries/apps.ts';
import { how } from '../queries/how.ts';
import type { Direction } from '../constants.ts';
import type { ContextIndex } from '../store/context-index.ts';

function citedRepoDirs(index: ContextIndex, evidence: Evidence[]): Record<string, string> {
  const dirs = readRepoDirs(index.contextDir, process.env);
  return Object.fromEntries(evidence.flatMap(({ repo }) => dirs.has(repo) ? [[repo, dirs.get(repo)!]] : []));
}

export function answerLinks(index: ContextIndex, name: string, direction: Direction) {
  const result = appLinks(index, name, direction);
  if (!result.found) return result;
  return { ...result, repos: citedRepoDirs(index, result.links.flatMap(link => link.evidence)) };
}

export function answerApp(index: ContextIndex, name: string) {
  const result = getApp(index, name);
  if (!result.found) return result;
  const { links, connections, facts } = result.app;
  const evidence = [...links, ...connections, ...facts].flatMap(claim => claim.evidence);
  return { ...result, repos: citedRepoDirs(index, evidence) };
}

export function answerHow(index: ContextIndex, app: string, target: string) {
  const result = how(index, app, target);
  if (!result.found) return result;
  return { ...result, repos: citedRepoDirs(index, result.matches.flatMap(match => match.evidence)) };
}
