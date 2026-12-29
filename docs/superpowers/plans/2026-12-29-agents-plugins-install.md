# Agents, plugins and install: implementation plan

**Spec:** `docs/superpowers/specs/2026-12-29-agents-plugins-install-design.md`

Executed inline, one review at the end.

1. **Declarations.** `context/model.ts`: `Entry = {do, when, skill?|agent?|plugin?}`, `Attachments = {skills, agents?, plugins?}`
   on links, connections, roles, connectors. `parse-skill.ts` becomes `parse-entry.ts` (`readAttachments`).
2. **Catalogue.** `context/skills.ts` becomes `context/items.ts`: `findItem`, `locateEntry`, `listItems`,
   `itemProblems`; parsers for agent files and `plugin.yml`.
3. **Surface.** `how`, `roles` (`--type`), `check`, `skills|agents|plugins`, `init` folders.
4. **Install.** `install/install.ts`: copy folders, render agents, run the harness's plugin install. Command
   `install <kind> <name> [--for] [--dry-run] [--force]`.
5. **Proof.** `test/install.test.ts` with a temp HOME and stub `claude`/`omp` on PATH; README; full suite, typecheck, build.

Differs from the spec's wording: with `marketplace:`, Claude takes the bare plugin name (`claude plugin install
<plugin> --marketplace <source>`).
