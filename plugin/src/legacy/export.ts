/** Turns a dump of the previous graph into context repo files. Records keep their old ids under `legacy`. */
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { stringify } from 'yaml';
import { REDACTED, SECRET_KEY, redactText } from '../core/redact.ts';
import { renderApp, type App, type By, type Connection, type Evidence, type Link } from '../core/schema.ts';
import type { Dump, DumpEdge, DumpNode } from './dump.ts';

type Props = Record<string, unknown>;
interface AppEntry { app: App & { legacy: string[] }; leftovers: Record<string, Props> }

const BY: Record<string, By> = { user: 'person', scanner: 'scanner', model: 'agent' };

const yaml = (value: unknown) => stringify(value, { lineWidth: 0, aliasDuplicateObjects: false });
const text = (value: unknown): string | undefined => typeof value === 'string' && value ? value : undefined;
const without = (props: Props, ...keys: string[]): Props =>
  Object.fromEntries(Object.entries(props).filter(([k]) => !keys.includes(k)));
const has = (props: Props) => Object.keys(props).length > 0;

/** Edge details that the record it becomes has no field for. */
function extra(info: string | undefined, props: Props): { legacy_info?: string; legacy_props?: Props } {
  return { ...(info && { legacy_info: info }), ...(has(props) && { legacy_props: props }) };
}

/** Keeps what the record's own `name` and `legacy` fields would overwrite. */
function keep(props: Props, name?: string): Props {
  return {
    ...without(props, 'name', 'legacy'),
    ...(props.name !== undefined && props.name !== name && { legacy_name: props.name }),
    ...(props.legacy !== undefined && { legacy_legacy: props.legacy }),
  };
}

/** Recorded `path:line` strings become evidence in `repo`; anything else is carried over as it was. */
function evidenceOf(value: unknown, repo: string | undefined): { evidence: Evidence[]; rest: unknown[] } {
  const evidence: Evidence[] = [];
  const rest: unknown[] = [];
  for (const item of Array.isArray(value) ? value : value === undefined ? [] : [value]) {
    // Strictly `path:line`: a URL or `path:line:column` must not turn into a citation.
    const match = typeof item === 'string' ? /^([^:\s]+):([1-9]\d*)$/.exec(item) : null;
    if (match && repo) evidence.push({ repo, path: match[1], line: Number(match[2]) });
    else rest.push(item);
  }
  return { evidence, rest };
}

export function exportDump(dump: Dump): {
  files: Map<string, string>;
  counts: { written: number; unmapped: number; tombstoned: number; redacted: number };
} {
  let redacted = 0;
  const found = () => { redacted++; };
  const clean = (value: unknown, secret: boolean): unknown => {
    if (typeof value === 'string') {
      if (!secret) return redactText(value, found);
      if (value === '' || value.startsWith('env:')) return value;
      found();
      return REDACTED;
    }
    if (typeof value === 'number' && secret) {
      found();
      return REDACTED;
    }
    if (Array.isArray(value)) return value.map(v => clean(v, secret));
    if (value === null || typeof value !== 'object') return value;
    // `{ name: "DB_PASSWORD", value: … }` names its secret in a sibling.
    const { name, key } = value as Props;
    const named = [name, key].some(n => typeof n === 'string' && SECRET_KEY.test(n));
    return Object.fromEntries(Object.entries(value)
      .map(([k, v]) => [k, clean(v, secret || SECRET_KEY.test(k) || named && k === 'value')]));
  };
  const id = (raw: string) => redactText(raw);
  const byId = <T extends { id: string }>(a: T, b: T) => a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
  // Everything that gets written is redacted first. Ids stay raw, so records still find each other.
  const nodes = dump.nodes.filter(n => !n.tombstoned).sort(byId).map((n): DumpNode => ({
    ...clean(without({ ...n }, 'id'), false) as Omit<DumpNode, 'id'>, id: n.id,
  }));
  const edges = dump.edges.filter(e => !e.tombstoned).sort(byId).map((e): DumpEdge => ({
    ...clean(without({ ...e }, 'id', 'src', 'dst'), false) as Omit<DumpEdge, 'id' | 'src' | 'dst'>,
    id: e.id, src: e.src, dst: e.dst,
  }));
  const node = new Map(nodes.map(n => [n.id, n]));
  const category = new Map(dump.edge_types.map(t => [t.name, t.category]));
  const written = new Set<DumpNode | DumpEdge>();

  const taken = new Map<string, Set<string>>();
  const slug = (group: string, name: string): string => {
    const base = name.toLowerCase().replace(/[^a-z0-9._-]+/g, '-').replace(/^[._-]+/, '').slice(0, 100) || 'item';
    const used = taken.get(group) ?? new Set<string>();
    taken.set(group, used);
    let out = base;
    for (let i = 2; used.has(out); i++) out = `${base}-${i}`;
    used.add(out);
    return out;
  };

  const apps = new Map<string, AppEntry>();
  const repos = new Map<string, { slug: string; entry: Props }>();
  const records = { connector: new Map<string, { slug: string; entry: Props }>(),
    party: new Map<string, { slug: string; entry: Props }>() };
  const tasks = new Map<string, { slug: string; node: DumpNode; apps: string[]; legacy: string[] }>();
  for (const n of nodes) {
    const props = n.props ?? {};
    if (n.type === 'application') {
      const name = slug('app', n.name);
      const aliases = Array.isArray(props.aliases) ? props.aliases.filter((a): a is string => !!text(a)) : [];
      if (name !== n.name && n.name && !aliases.includes(n.name)) aliases.push(n.name);
      const rest = without(props, 'aliases');
      apps.set(n.id, {
        app: { name, aliases, owners: [], docs: [], deployments: [], links: [], connections: [], facts: [], body: '',
          legacy: [id(n.id)] },
        leftovers: has(rest) ? { props: rest } : {},
      });
    } else if (n.type === 'repository') {
      const path = text(props.path);
      const url = text(props.remote_url);
      repos.set(n.id, { slug: slug('repo', n.name), entry: {
        ...(path && { path }), ...(url && { url }),
        ...without(props, ...(path ? ['path'] : []), ...(url ? ['remote_url'] : [])), legacy: [id(n.id)],
      } });
    } else if (n.type === 'connector' || n.type === 'party') {
      records[n.type].set(n.id, {
        slug: slug(n.type, n.name), entry: { ...keep(props, n.name), name: n.name, legacy: [id(n.id)] },
      });
    } else if (n.type === 'task') {
      tasks.set(n.id, { slug: slug('task', n.name), node: n, apps: [], legacy: [] });
    } else continue;
    written.add(n);
  }

  const appsOfRepo = new Map<string, AppEntry[]>();
  const appsOfDeployment = new Map<string, { entry: AppEntry; name: string }[]>();
  const push = <T>(map: Map<string, T[]>, key: string, value: T) => {
    const list = map.get(key);
    if (list) list.push(value);
    else map.set(key, [value]);
  };
  const note = (entry: AppEntry, group: string, key: string, value: Props) => {
    if (has(value)) (entry.leftovers[group] ??= {})[key] = value;
  };
  const origin = (e: DumpEdge) => ({
    by: BY[e.source.split(':', 1)[0]] ?? 'agent' as By, status: 'current' as const, confidence: e.confidence,
  });
  // For relations whose record has nowhere to say who claimed them, and how sure.
  const provenance = (entry: AppEntry, e: DumpEdge, details: Props = {}) =>
    note(entry, 'edges', id(e.id), { source: e.source, confidence: e.confidence, ...details });

  // Which apps a repository and a deployment stand for has to be known before anything hangs off them.
  for (const e of edges) {
    const src = node.get(e.src);
    const dst = node.get(e.dst);
    const info = text(e.connection_info);
    if (e.type === 'contains' && repos.has(e.src) && apps.has(e.dst)) {
      const entry = apps.get(e.dst)!;
      // An app has one repo; a second `contains` stays unmapped.
      if (entry.app.repo !== undefined) continue;
      entry.app.repo = repos.get(e.src)!.slug;
      entry.app.legacy.push(id(e.id));
      note(entry, 'edges', id(e.id), extra(info, e.props ?? {}));
      push(appsOfRepo, e.src, entry);
    } else if (e.type === 'deployed_as' && apps.has(e.src) && dst?.type === 'deployment' && src) {
      const entry = apps.get(e.src)!;
      const name = dst.name || id(dst.id);
      entry.app.deployments.push({
        ...keep(dst.props ?? {}, name), name, ...extra(info, e.props ?? {}), legacy: [id(dst.id), id(e.id)],
      });
      provenance(entry, e);
      push(appsOfDeployment, e.dst, { entry, name });
      written.add(dst);
    } else continue;
    written.add(e);
  }

  /** The apps an edge from this node is about, and what the fact is attached to when it is not the app itself. */
  const owners = (nodeId: string): { entry: AppEntry; on?: string }[] => {
    const app = apps.get(nodeId);
    if (app) return [{ entry: app }];
    if (repos.has(nodeId)) return (appsOfRepo.get(nodeId) ?? []).map(entry => ({ entry, on: 'repository' }));
    return (appsOfDeployment.get(nodeId) ?? []).map(({ entry, name }) => ({ entry, on: `deployment:${name}` }));
  };

  const addLink = (from: AppEntry, to: AppEntry, link: Omit<Link, 'to' | 'skills'> & Props) => {
    from.app.links.push({ to: to.app.name, skills: [], ...link });
  };
  const interfaces = new Map<string, { sends: DumpEdge[]; receives: DumpEdge[] }>();

  for (const e of edges) {
    if (written.has(e) || e.type === 'contains' && apps.has(e.dst)) continue;
    const src = node.get(e.src);
    const dst = node.get(e.dst);
    if (!src || !dst) continue;
    const props = e.props ?? {};
    const info = text(e.connection_info);

    if ((e.type === 'sends_to' || e.type === 'receives_from') && apps.has(e.src) && dst.type === 'interface') {
      const ends = interfaces.get(e.dst) ?? { sends: [], receives: [] };
      interfaces.set(e.dst, ends);
      ends[e.type === 'sends_to' ? 'sends' : 'receives'].push(e);
    } else if (src.type === 'task' || dst.type === 'task') {
      const task = tasks.get(src.type === 'task' ? e.src : e.dst)!;
      const app = apps.get(src.type === 'task' ? e.dst : e.src);
      if (!app || info || has(props)) continue;
      if (!task.apps.includes(app.app.name)) task.apps.push(app.app.name);
      task.legacy.push(id(e.id));
      written.add(e);
    } else if ((e.type === 'depends_on' || e.type === 'called_by') && apps.has(e.src) && apps.has(e.dst)) {
      const called = e.type === 'called_by';
      const from = apps.get(called ? e.dst : e.src)!;
      // Whose code `called_by` evidence points into was never recorded, so it is carried over, not attributed.
      const { evidence, rest } = evidenceOf(props.evidence, called ? undefined : from.app.repo);
      addLink(from, apps.get(called ? e.src : e.dst)!, {
        type: called ? 'calls' : 'depends_on', ...origin(e), evidence,
        ...(rest.length && { legacy_evidence: rest }), ...extra(info, without(props, 'evidence')), legacy: [id(e.id)],
      });
      written.add(e);
    } else if (dst.type === 'connector') {
      const connector = records.connector.get(e.dst)!;
      for (const { entry, on } of owners(e.src)) {
        const { evidence, rest } = evidenceOf(props.evidence, entry.app.repo);
        const other = without(props, 'evidence');
        const said = info ?? text(other.connection_info);
        const unused = said === text(other.connection_info) ? without(other, 'connection_info') : other;
        const connection: Connection & Props = {
          role: category.get(e.type) || e.type, use: connector.slug, ...origin(e), evidence, read: [], skills: [],
          ...(said ? { info: said } : has(other) && { info: other }),
          ...(on && { on }), ...(rest.length && { legacy_evidence: rest }),
          ...(said && has(unused) && { legacy_props: unused }), legacy: [id(e.id)],
        };
        entry.app.connections.push(connection);
        written.add(e);
      }
    } else if (e.type === 'owned_by' && records.party.has(e.dst)) {
      const party = records.party.get(e.dst)!.slug;
      for (const { entry } of owners(e.src)) {
        if (!entry.app.owners.includes(party)) entry.app.owners.push(party);
        entry.app.legacy.push(id(e.id));
        provenance(entry, e, extra(info, props));
        written.add(e);
      }
    } else if ((e.type === 'documented_in' || e.type === 'contains') && dst.type === 'document') {
      const p = dst.props ?? {};
      const title = text(p.title) ?? (dst.name || id(dst.id));
      const url = text(p.url);
      const path = text(p.path);
      for (const { entry } of owners(e.src)) {
        const doc = {
          title, ...(url && { url }), ...(path && { path }), ...extra(info, props), legacy: [id(dst.id), id(e.id)],
        };
        entry.app.docs.push(doc);
        const unused = without(p, 'title', ...(url ? ['url'] : []), ...(path ? ['path'] : []));
        // Keyed by id: two documents of one app can have the same title.
        if (has(unused)) note(entry, 'documents', id(dst.id), { title, ...unused });
        provenance(entry, e);
        written.add(dst).add(e);
      }
    }
  }

  for (const [nodeId, { sends, receives }] of interfaces) {
    const via = node.get(nodeId)!;
    for (const s of sends) {
      for (const r of receives) {
        if (s.src === r.src) continue;
        const from = apps.get(s.src)!;
        const to = apps.get(r.src)!;
        const ours = evidenceOf(s.props?.evidence, from.app.repo);
        const theirs = evidenceOf(r.props?.evidence, to.app.repo);
        const rest = [...ours.rest, ...theirs.rest];
        const sender = without(s.props ?? {}, 'evidence');
        const receiver = without(r.props ?? {}, 'evidence');
        const rank = { agent: 0, scanner: 1, person: 2 };
        const [a, b] = [origin(s), origin(r)];
        addLink(from, to, {
          type: 'sends', ...(via.name && { via: via.name }), by: rank[a.by] <= rank[b.by] ? a.by : b.by,
          status: 'current', confidence: Math.min(a.confidence, b.confidence),
          evidence: [...ours.evidence, ...theirs.evidence], ...(rest.length && { legacy_evidence: rest }),
          ...extra([...new Set([s.connection_info, r.connection_info].filter(Boolean))].join('\n'),
            { ...(has(sender) && { sender }), ...(has(receiver) && { receiver }) }),
          legacy: [id(nodeId), id(s.id), id(r.id)],
        });
        if (has(via.props ?? {})) note(from, 'interfaces', id(nodeId), { title: via.name, ...via.props });
        written.add(via).add(s).add(r);
      }
    }
  }

  const files = new Map<string, string>();
  const section = (map: Map<string, { slug: string; entry: Props }>) =>
    Object.fromEntries([...map.values()].map(r => [r.slug, r.entry]));
  files.set('workspace.yml',
    yaml({ repos: section(repos), connectors: section(records.connector), parties: section(records.party) }));
  for (const { app, leftovers } of apps.values()) {
    if (has(leftovers)) app.body = `# ${app.name}\n\nFrom the previous graph:\n\n\`\`\`yaml\n${yaml(leftovers)}\`\`\`\n`;
    files.set(`apps/${app.name}.md`, renderApp(app));
  }
  for (const { slug: name, node: task, apps: about, legacy } of tasks.values()) {
    const front = { id: id(task.id), title: task.name, apps: about, props: task.props, ...(legacy.length && { legacy }) };
    files.set(`tasks/${name}.md`, `---\n${yaml(front)}---\n`);
  }
  const unmapped = <T extends DumpNode | DumpEdge>(all: T[]) => all.filter(r => !written.has(r)).map(r => ({
    ...r, id: id(r.id), ...('src' in r && { src: id(r.src), dst: id(r.dst) }),
  }));
  files.set('unmapped.yml', yaml({ nodes: unmapped(nodes), edges: unmapped(edges) }));

  const total = nodes.length + edges.length;
  return {
    files,
    counts: {
      written: written.size, unmapped: total - written.size,
      tombstoned: dump.nodes.length + dump.edges.length - total, redacted,
    },
  };
}

const markdownIn = (dir: string): string[] =>
  existsSync(dir) ? readdirSync(dir).filter(f => f.endsWith('.md')).sort() : [];

/**
 * Writes the files under `outDir`. Without `force` it refuses a directory with apps, or with any file it would
 * replace (the untouched `workspace.yml` of `cstl init` aside). Nothing is deleted: returns the app and task
 * files already there that this export did not write.
 */
export function writeExport(outDir: string, files: Map<string, string>, force: boolean): string[] {
  if (!force) {
    const apps = join(outDir, 'apps');
    if (markdownIn(apps).length) throw new Error(`${apps} already has app files; pass --force to overwrite`);
    for (const name of files.keys()) {
      const file = join(outDir, name);
      if (existsSync(file) && !(name === 'workspace.yml' && readFileSync(file, 'utf8') === 'repos: {}\n')) {
        throw new Error(`${file} already exists; pass --force to overwrite`);
      }
    }
  }
  for (const [name, content] of files) {
    const file = join(outDir, name);
    mkdirSync(dirname(file), { recursive: true });
    writeFileSync(file, content);
  }
  return ['apps', 'tasks'].flatMap(sub => markdownIn(join(outDir, sub)).map(f => `${sub}/${f}`))
    .filter(name => !files.has(name));
}
