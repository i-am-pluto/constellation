/** The names the previous graph used. */
import type { By } from '../../context/model.ts';

export const NODE_TYPES = {
  application: 'application',
  repository: 'repository',
  deployment: 'deployment',
  interface: 'interface',
  connector: 'connector',
  party: 'party',
  task: 'task',
  document: 'document',
} as const;

export const EDGE_TYPES = {
  contains: 'contains',
  deployedAs: 'deployed_as',
  sendsTo: 'sends_to',
  receivesFrom: 'receives_from',
  dependsOn: 'depends_on',
  calledBy: 'called_by',
  ownedBy: 'owned_by',
  documentedIn: 'documented_in',
} as const;

/** The prefix of an edge's `source`, as who claimed it. */
export const AUTHOR_BY_SOURCE: Record<string, By> = { user: 'person', scanner: 'scanner', model: 'agent' };

/** The old board's columns on the new one. Anything else is left to default. */
export const TASK_STATUS_BY_LEGACY: Record<string, string> = {
  todo: 'todo', approved: 'todo', in_progress: 'in_progress', mr_raised: 'review', testing: 'review',
  merged: 'done', uat: 'done', prod: 'done', rejected: 'rejected',
};
