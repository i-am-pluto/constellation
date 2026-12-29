/** Runs codebase-memory-mcp. It never runs the tool's `install`. */
import { execFile } from 'node:child_process';
import { ENV } from '../constants.ts';
import { redactText } from '../shared/redact.ts';

export const CBM_VERSION = '0.13.0';
export const CBM_NAME = 'codebase-memory-mcp';

const DEFAULT_TIMEOUT_MS = 10 * 60_000;
const VERSION_TIMEOUT_MS = 60_000;
const MAX_OUTPUT_BYTES = 64 * 1024 * 1024;
const EXCERPT_LINES = 5;
const EXCERPT_CHARS = 600;
const LOG_NOISE = /^level=(debug|info|warn)\b/;
const VERSION_LINE = new RegExp(`^${CBM_NAME} (\\S+)`, 'm');

/** Runs the pinned binary with these arguments and returns its stdout. */
export type Exec = (args: string[]) => Promise<string>;

type ExecError = NodeJS.ErrnoException & { killed?: boolean; signal?: string };

/** The end of the tool's output, without its log noise and without secrets. */
function excerpt(text: string): string {
  // Redacted before it is cut: a cut can remove the line that marks what follows as a secret.
  const lines = redactText(text).split('\n').filter(line => line.trim() && !LOG_NOISE.test(line));
  return lines.slice(-EXCERPT_LINES).join('\n').slice(-EXCERPT_CHARS);
}

function failureReason(error: ExecError, timeoutMs: number): string {
  if (error.code === 'ERR_CHILD_PROCESS_STDIO_MAXBUFFER') return 'printed too much output';
  if (error.killed) return `did not finish within ${timeoutMs / 1000} s`;
  if (error.signal) return `was killed by ${error.signal}`;
  return `failed (${error.code})`;
}

function toRunError(error: ExecError, bin: string, output: string, timeoutMs: number): Error {
  if (error.code === 'ENOENT') {
    return new Error(`cannot run ${bin}; set ${ENV.graphBinary} to the ${CBM_VERSION} binary`);
  }
  const detail = excerpt(output);
  return new Error(`${CBM_NAME} ${failureReason(error, timeoutMs)}${detail ? `: ${detail}` : ''}`);
}

function runBinary(bin: string, args: string[], env: NodeJS.ProcessEnv, timeoutMs: number): Promise<string> {
  const { promise, resolve, reject } = Promise.withResolvers<string>();
  const options = { env, timeout: timeoutMs, killSignal: 'SIGKILL' as const, maxBuffer: MAX_OUTPUT_BYTES };
  execFile(bin, args, options, (error, stdout, stderr) => {
    if (!error) return resolve(stdout);
    reject(toRunError(error as ExecError, bin, `${stderr}\n${stdout}`, timeoutMs));
  });
  return promise;
}

/** Finds the binary (`CSTL_CBM_BIN`, else PATH) and checks that it is the pinned version. */
export async function connectCbm(env: NodeJS.ProcessEnv, timeoutMs = DEFAULT_TIMEOUT_MS): Promise<Exec> {
  const bin = env[ENV.graphBinary] || CBM_NAME;
  const output = await runBinary(bin, ['--version'], env, Math.min(timeoutMs, VERSION_TIMEOUT_MS));
  const version = VERSION_LINE.exec(output)?.[1];
  if (version !== CBM_VERSION) {
    throw new Error(`${bin} is ${version ? `version ${redactText(version)}` : `not ${CBM_NAME}`}; `
      + `version ${CBM_VERSION} is required (set ${ENV.graphBinary})`);
  }
  return args => runBinary(bin, args, env, timeoutMs);
}
