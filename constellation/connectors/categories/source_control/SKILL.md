# Source control (category)

Use this to learn how a codebase is hosted and how it changes: repository metadata, files, merge/pull requests,
CI pipelines and deployments. It is read-mostly; do not push, merge or delete unless the user asked for it.

Scope (from the Application->Connector edge) names the repository, e.g. `{"project": "group/repo"}`.
Credentials come from the environment (the connector's `endpoint_ref` names the variable); never print them.

Interface: `get_repo` / `repo_info`, `list_changes(since)`, `read_file(path, ref)`, `search(query)`,
`merge_requests(state, since)`, `pipelines(ref, status)`, `deployments(environment)`, and `raw(request)` for anything else.

How to do the job
- Start with `get_repo` to learn the default branch and visibility, then read `README`, CI config and manifests with `read_file`.
- For "what changed lately", use `list_changes(since)`; for review state use `merge_requests`; for health use `pipelines` (failed, on the default branch first).
- For "what runs where", use `deployments` and match environment names to deployments in the graph.
- Cite the repo path, ref and commit/MR id for every fact written to the graph; lower confidence for anything inferred from names alone.
- Large results are paged: narrow with `since`, `ref`, `status` before asking for more.

These are defaults, not limits: if a question needs a call the helpers do not cover, use `raw`. The subtype skill has the
tool-specific recipes; the edge parameters then say which repository to use.
