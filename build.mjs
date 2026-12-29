import { chmodSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { build } from 'esbuild';

const outfile = join(process.argv[2] ?? 'dist', 'cli.js');

await build({
  absWorkingDir: import.meta.dirname,
  entryPoints: ['src/cli.ts'],
  outfile,
  bundle: true,
  platform: 'node',
  format: 'esm',
  target: 'node24',
  // `yaml` is CommonJS under Node, so the ESM bundle needs a real `require`.
  banner: { js: "#!/usr/bin/env node\nimport { createRequire } from 'node:module';\nconst require = createRequire(import.meta.url);" },
});
chmodSync(resolve(import.meta.dirname, outfile), 0o755);
