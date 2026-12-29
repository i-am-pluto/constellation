/** Everything that gets written is redacted first. Ids stay raw, so records still find each other. */
import { REDACTED, SECRET_KEY, redactText } from '../../shared/redact.ts';
import type { Dump, DumpEdge, DumpNode } from '../dump.ts';
import { without, type Props } from './values.ts';

export interface LiveRecords { nodes: DumpNode[]; edges: DumpEdge[]; redacted: number }

const byId = <T extends { id: string }>(a: T, b: T) => a.id < b.id ? -1 : a.id > b.id ? 1 : 0;

function createCleaner(onRedaction: () => void) {
  const redactSecret = (): string => {
    onRedaction();
    return REDACTED;
  };
  /** `isSecret` is inherited from the key the value sits under. */
  const clean = (value: unknown, isSecret: boolean): unknown => {
    if (typeof value === 'string') {
      if (!isSecret) return redactText(value, onRedaction);
      return value === '' || value.startsWith('env:') ? value : redactSecret();
    }
    if (typeof value === 'number' && isSecret) return redactSecret();
    if (Array.isArray(value)) return value.map(item => clean(item, isSecret));
    if (value === null || typeof value !== 'object') return value;
    // `{ name: "DB_PASSWORD", value: … }` names its secret in a sibling.
    const { name, key } = value as Props;
    const namedBySibling = [name, key].some(n => typeof n === 'string' && SECRET_KEY.test(n));
    return Object.fromEntries(Object.entries(value)
      .map(([k, v]) => [k, clean(v, isSecret || SECRET_KEY.test(k) || namedBySibling && k === 'value')]));
  };
  return (record: Props): unknown => clean(record, false);
}

/** The records that were not deleted, sorted by id and with their secrets removed. */
export function redactDump(dump: Dump): LiveRecords {
  let redacted = 0;
  const clean = createCleaner(() => { redacted++; });
  const nodes = dump.nodes.filter(n => !n.tombstoned).sort(byId).map((n): DumpNode => ({
    ...clean(without({ ...n }, 'id')) as Omit<DumpNode, 'id'>, id: n.id,
  }));
  const edges = dump.edges.filter(e => !e.tombstoned).sort(byId).map((e): DumpEdge => ({
    ...clean(without({ ...e }, 'id', 'src', 'dst')) as Omit<DumpEdge, 'id' | 'src' | 'dst'>,
    id: e.id, src: e.src, dst: e.dst,
  }));
  return { nodes, edges, redacted };
}
