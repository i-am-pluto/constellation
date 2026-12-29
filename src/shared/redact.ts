export const REDACTED = '[redacted]';

const NAMES = 'token|secret|passw(?:or)?d|api[_-]?key|access[_-]?key|private[_-]?key|credential|authorization';

/** A key whose value is a secret, unless it only names one (`env:NAME`). */
export const SECRET_KEY = new RegExp(NAMES, 'i');

// A whole quoted value, else everything up to the next blank or quote (so `ab&cd` and `ab;cd` go entirely).
const VALUE = `(?!["']?(?:env:|\\[redacted\\]|(?:bearer|basic)\\s))`
  + `(?:"(?:[^"\\\\\\n]|\\\\.)+"|'[^'\\n]+'|["']?[^\\s"'\`]+)`;

const PATTERNS: RegExp[] = [
  // PEM private keys, whole block (or to the end of the text when it was cut off).
  /-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)/g,
  // URL passwords written unencoded, with `/`, `?` or `#` in them. `host:8000/…` is a port, not a password.
  /(?<=\b[a-z][a-z0-9+.-]*:\/\/)[^\s/?#:@"'<>[]*:(?!\d{1,5}(?:[/?#]|$))[^\s/?#@"'<>]*[/?#][^\s"'<>]*(?=@)/gi,
  // Other credentials in a URL. The last `@` of the authority ends them.
  /(?<=\b[a-z][a-z0-9+.-]*:\/\/)(?!\[redacted\]@)[^\s/?#"'<>]+(?=@)/gi,
  // Token shapes that are secrets wherever they appear.
  /\b(?:gh[pousr]_[A-Za-z0-9]{16,}|github_pat_\w{20,}|glpat-[A-Za-z0-9_-]{16,}|sk-[A-Za-z0-9_-]{16,}|xox[abprs]-[A-Za-z0-9-]{10,}|(?:AKIA|ASIA)[A-Z0-9]{16})/g,
  /\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}/g,
  // `Bearer …` and `Basic …`; the lookahead keeps prose such as "basic authentication".
  /(?<=\b(?:[Bb]earer|BEARER|[Bb]asic|BASIC)\s+)(?!env:)(?=[A-Za-z0-9._~+/-]*(?:[0-9+/=]|[a-z][A-Z]))[A-Za-z0-9._~+/-]{8,}=*/g,
  // `API_TOKEN=value`, `password: "a value"`, `"secret": "value"`.
  new RegExp(`(?<=(?:${NAMES})[\\w.-]*["']?\\s*[:=]\\s*)${VALUE}`, 'gi'),
  // `--password value`.
  new RegExp(`(?<=--[\\w-]*(?:${NAMES})[\\w-]*[ \\t]+)(?!-)${VALUE}`, 'gi'),
];

/** Replaces what looks like a secret in free text, calling `found` once per replacement. */
export function redactText(text: string, found: () => void = () => {}): string {
  let out = text;
  for (const pattern of PATTERNS) {
    out = out.replace(pattern, match => {
      found();
      const quote = match[0] === '"' || match[0] === "'" ? match[0] : '';
      return quote && match.endsWith(quote) && match.length > 1 ? `${quote}${REDACTED}${quote}` : REDACTED;
    });
  }
  return out;
}
