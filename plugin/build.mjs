import { join } from 'node:path';
import { build } from 'esbuild';

const outdir = process.argv[2] ?? 'dist';
const common = { absWorkingDir: import.meta.dirname, bundle: true, platform: 'node', format: 'esm', target: 'node24' };

await build({
  ...common,
  entryPoints: ['src/cli.ts'],
  outfile: join(outdir, 'cli.js'),
  // `yaml` is CommonJS under Node, so the ESM bundle needs a real `require`.
  banner: { js: "#!/usr/bin/env node\nimport { createRequire } from 'node:module';\nconst require = createRequire(import.meta.url);" },
});
await build({ ...common, entryPoints: ['src/omp/extension.ts'], outfile: join(outdir, 'omp.js') });
