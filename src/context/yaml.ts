import { parse, parseDocument, stringify, type Document } from 'yaml';
import { fail } from './fields.ts';

const FRONTMATTER = /^---[ \t]*\r?\n([\s\S]*?\r?\n)??---[ \t]*(?:\r?\n|$)/;
const BYTE_ORDER_MARK = 0xfeff;

export const toYaml = (value: unknown): string => stringify(value, { lineWidth: 0, aliasDuplicateObjects: false });

export function parseYaml(text: string, field: string): unknown {
  try {
    return parse(text, { prettyErrors: false });
  } catch (e) {
    // The library's messages can quote the file, so only its error code and line are passed on.
    const { code, pos } = e as { code?: string; pos?: [number, number] };
    const line = pos && text.slice(0, pos[0]).split('\n').length;
    fail(field, `invalid YAML: ${code && line ? `${code} at line ${line}` : 'unresolved or excessive alias'}`);
  }
}

/** Splits markdown into its YAML frontmatter (undefined when there is none) and body. */
export function splitFrontmatter(text: string): { data: unknown; body: string } {
  const clean = text.charCodeAt(0) === BYTE_ORDER_MARK ? text.slice(1) : text;
  const match = FRONTMATTER.exec(clean);
  if (!match) return { data: undefined, body: clean };
  return { data: parseYaml(match[1] ?? '', 'frontmatter'), body: clean.slice(match[0].length) };
}

/** Changes the frontmatter in place, keeping its comments, unknown fields and the body. */
export function editFrontmatter(text: string, edit: (document: Document) => void): string {
  const match = FRONTMATTER.exec(text.charCodeAt(0) === BYTE_ORDER_MARK ? text.slice(1) : text);
  if (!match) return text;
  const document = parseDocument(match[1] ?? '');
  edit(document);
  return text.replace(match[1], () => document.toString({ lineWidth: 0 }));
}
