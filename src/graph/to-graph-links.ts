/** Turns repo-to-repo relations from the tool into app-to-app links with evidence. */
import { DEFAULT_LINK_TYPE } from '../constants.ts';
import type { App, Evidence } from '../context/model.ts';
import type { GraphLink } from '../store/graph-links.ts';
import { appOwningFile } from './app-ownership.ts';
import type { RawLink } from './cbm-protocol.ts';
import { projectPrefix } from './project-names.ts';

const HTTP_RELATION = 'CROSS_HTTP_CALLS';

const linkType = (relation: string): string =>
  relation === HTTP_RELATION ? DEFAULT_LINK_TYPE : relation.replace(/^CROSS_/, '').toLowerCase();

function addEvidence(link: GraphLink, evidence: Evidence): void {
  const isKnown = link.evidence.some(known =>
    known.repo === evidence.repo && known.path === evidence.path && known.line === evidence.line);
  if (!isKnown) link.evidence.push(evidence);
}

export function toGraphLinks(rawLinks: RawLink[], contextDir: string, apps: App[]): GraphLink[] {
  const prefix = projectPrefix(contextDir);
  const links = new Map<string, GraphLink>();
  for (const raw of rawLinks) {
    if (!raw.fromProject.startsWith(prefix) || !raw.toProject.startsWith(prefix)) continue;
    const repo = raw.fromProject.slice(prefix.length);
    const src = appOwningFile(apps, repo, raw.fromPath);
    const dst = appOwningFile(apps, raw.toProject.slice(prefix.length), raw.toPath);
    if (src === dst) continue;
    const type = linkType(raw.relation);
    const key = JSON.stringify([src, dst, type, raw.route]);
    let link = links.get(key);
    if (!link) links.set(key, link = { src, dst, type, via: raw.route, evidence: [] });
    addEvidence(link, { repo, path: raw.fromPath, ...(raw.fromLine !== undefined && { line: raw.fromLine }) });
  }
  return [...links.values()];
}
