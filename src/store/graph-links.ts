/** Who-calls-whom as found in the code. */
import type { DatabaseSync } from 'node:sqlite';
import type { Evidence } from '../context/model.ts';
import { META_KEYS, setMeta, transaction } from './database.ts';

export interface GraphLink { src: string; dst: string; type: string; via: string; evidence: Evidence[] }

export function saveGraphLinks(db: DatabaseSync, links: GraphLink[], indexedAt: string): void {
  transaction(db, () => {
    db.exec('DELETE FROM graph_links');
    const insert = db.prepare('INSERT INTO graph_links VALUES (?, ?, ?, ?, ?)');
    for (const l of links) insert.run(l.src, l.dst, l.type, l.via, JSON.stringify(l.evidence));
    setMeta(db, META_KEYS.graphIndexedAt, indexedAt);
  });
}

export function readGraphLinks(db: DatabaseSync): GraphLink[] {
  return db.prepare('SELECT src, dst, type, via, evidence FROM graph_links').all().map(row => ({
    src: row.src as string,
    dst: row.dst as string,
    type: row.type as string,
    via: row.via as string,
    evidence: JSON.parse(row.evidence as string) as Evidence[],
  }));
}

export function countGraphLinks(db: DatabaseSync): number {
  return db.prepare('SELECT COUNT(*) AS n FROM graph_links').get()!.n as number;
}
