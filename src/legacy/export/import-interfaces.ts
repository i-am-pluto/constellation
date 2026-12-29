/** An app that sends to an interface and one that receives from it become a direct link. */
import type { By } from '../../context/model.ts';
import type { DumpEdge, DumpNode } from '../dump.ts';
import { addLeftover, addLink, originOf, redactId, type ExportState } from './state.ts';
import { appendTo, hasKeys, legacyDetails, splitEvidence, without } from './values.ts';
import { EDGE_TYPES } from './vocabulary.ts';

/** Interface node id to the `sends_to` and `receives_from` edges that reach it. */
export type Interfaces = Map<string, DumpEdge[]>;

/** A joined link is only as trustworthy as its weaker end. */
const TRUST_RANK: Record<By, number> = { agent: 0, scanner: 1, person: 2 };

export function collectInterfaceEnd(interfaces: Interfaces, edge: DumpEdge): void {
  appendTo(interfaces, edge.dst, edge);
}

function joinEnds(state: ExportState, via: DumpNode, send: DumpEdge, receive: DumpEdge): void {
  const from = state.apps.get(send.src)!;
  const to = state.apps.get(receive.src)!;
  const sent = splitEvidence(send.props?.evidence, from.app.repo);
  const received = splitEvidence(receive.props?.evidence, to.app.repo);
  const rest = [...sent.rest, ...received.rest];
  const sender = without(send.props ?? {}, 'evidence');
  const receiver = without(receive.props ?? {}, 'evidence');
  const info = [...new Set([send.connection_info, receive.connection_info].filter(Boolean))].join('\n');
  const [sendOrigin, receiveOrigin] = [originOf(send), originOf(receive)];
  addLink(from, to, {
    type: 'sends',
    ...(via.name && { via: via.name }),
    by: TRUST_RANK[sendOrigin.by] <= TRUST_RANK[receiveOrigin.by] ? sendOrigin.by : receiveOrigin.by,
    status: 'current',
    confidence: Math.min(sendOrigin.confidence, receiveOrigin.confidence),
    evidence: [...sent.evidence, ...received.evidence],
    ...(rest.length && { legacy_evidence: rest }),
    ...legacyDetails(info, { ...(hasKeys(sender) && { sender }), ...(hasKeys(receiver) && { receiver }) }),
    legacy: [redactId(via.id), redactId(send.id), redactId(receive.id)],
  });
  if (hasKeys(via.props ?? {})) addLeftover(from, 'interfaces', redactId(via.id), { title: via.name, ...via.props });
  state.written.add(via).add(send).add(receive);
}

export function joinInterfaces(state: ExportState, interfaces: Interfaces): void {
  for (const [interfaceId, ends] of interfaces) {
    const via = state.nodesById.get(interfaceId)!;
    const sends = ends.filter(edge => edge.type === EDGE_TYPES.sendsTo);
    const receives = ends.filter(edge => edge.type === EDGE_TYPES.receivesFrom);
    for (const send of sends) {
      for (const receive of receives) {
        if (send.src !== receive.src) joinEnds(state, via, send, receive);
      }
    }
  }
}
