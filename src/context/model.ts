/** The shape of what a context repo holds. */
import type { AUTHORS, CONNECTION_KINDS, STATUSES } from '../constants.ts';

export type By = (typeof AUTHORS)[number];
export type Status = (typeof STATUSES)[number];
export type ConnectionKind = (typeof CONNECTION_KINDS)[number];

export interface Evidence { repo: string; path: string; line?: number; hash?: string }
/** Who claimed something, whether it still holds, and what backs it. */
export interface Origin { by: By; status: Status; evidence: Evidence[]; confidence?: number }
export interface EdgeSkill { do: string; skill: string; when: string }
export interface Link extends Origin { to: string; type: string; via?: string; skills: EdgeSkill[] }
export interface Connection extends Origin {
  role: string; use: string; kind?: ConnectionKind;
  info?: string | Record<string, unknown>; auth?: string; read: string[]; skills: EdgeSkill[]; on?: string;
}
export interface Fact extends Origin { fact: string }
export interface Doc { title: string; url?: string; path?: string }
export type Deployment = { name: string } & Record<string, unknown>;
export interface App {
  name: string; aliases: string[]; repo?: string; path?: string; description?: string; owners: string[];
  docs: Doc[]; deployments: Deployment[];
  links: Link[]; connections: Connection[]; facts: Fact[]; body: string;
}
/** What a connection is for, such as `logs`. Its skills tell an agent what the role means and how to work with it. */
export interface Role { name: string; description?: string; skills: EdgeSkill[] }
/** A board column. Their order is the board's; the first one takes new tasks. */
export interface BoardStatus { name: string; closed: boolean }
/** A tool named by `use`; its skills apply to every edge that uses it. */
export type Connector = Record<string, unknown> & { skills: EdgeSkill[] };
export interface Workspace {
  team?: string; statuses?: BoardStatus[]; roles?: Role[]; repos: Record<string, { path?: string; url?: string }>;
  connectors: Record<string, Connector>; parties: Record<string, Record<string, unknown>>;
}
export type NoteKind = 'decision' | 'task';
export interface Note { kind: NoteKind; file: string; title: string; body: string }
export interface Problem { file: string; message: string }
