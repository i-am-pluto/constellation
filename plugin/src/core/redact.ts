export const REDACTED = '[redacted]';

/** A key whose value is a secret, unless it only names one (`env:NAME`). */
export const SECRET_KEY = /token|secret|password|api[_-]?key/i;

const PATTERNS: [RegExp, string][] = [
  // PEM private keys, whole block (or to the end of the text when it was cut off).
  [/-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)/g, REDACTED],
  // Credentials in a URL. The last `@` of the authority ends them.
  [/(?<=\b[a-z][a-z0-9+.-]*:\/\/)(?!\[redacted\]@)[^\s/?#"'<>]+(?=@)/gi, REDACTED],
  // Token shapes that are secrets wherever they appear.
  [/\b(?:gh[pousr]_[A-Za-z0-9]{16,}|github_pat_\w{20,}|sk-[A-Za-z0-9_-]{16,}|xox[abprs]-[A-Za-z0-9-]{10,}|AKIA[A-Z0-9]{16})/g, REDACTED],
  [/(?<=\bbearer\s+)(?!env:)[A-Za-z0-9._~+/-]{12,}=*/gi, REDACTED],
  // `API_TOKEN=value`, `password: value`, `?secret=value`.
  [/(?<=(?:token|secret|password|api[_-]?key)[\w-]*["']?\s*[:=]\s*["']?)(?!env:|\[redacted\]|["'])[^\s"'`,;&]+/gi, REDACTED],
];

/** Replaces what looks like a secret in free text, calling `found` once per replacement. */
export function redactText(text: string, found: () => void = () => {}): string {
  let out = text;
  for (const [pattern, replacement] of PATTERNS) {
    out = out.replace(pattern, () => {
      found();
      return replacement;
    });
  }
  return out;
}
