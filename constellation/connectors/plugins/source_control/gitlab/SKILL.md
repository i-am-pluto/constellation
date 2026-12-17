# GitLab (source_control subtype)

Wraps the `glab` CLI (`glab api`). This is guidance, not a fence: any `glab` or REST call is allowed through `raw`.

Auth and scope
- Token: env var named by the connector's `endpoint_ref`; the plugin exports it as `GITLAB_TOKEN`. Never echo it.
- Edge scope: `project` (`group/sub/repo` or numeric id, required), `host` (optional, set as `GITLAB_HOST` for self-managed).
- `verify()` calls `glab api user`; `ok: false` usually means a missing or expired token.

Typed methods (all GET, JSON): `get_repo` (`projects/:id`), `list_changes` (commits + MRs, tagged by `kind`),
`read_file` (`repository/files/:path/raw`, ref defaults to HEAD), `search` (blob search), `merge_requests`,
`pipelines`, `deployments`. Each returns the first page (50-100 items); page deeper with `raw`.

Recipes (via `raw`, args follow `glab api`)
- Page everything: `["--paginate", "projects/<enc>/merge_requests?state=merged"]`
- Pipeline jobs: `["projects/<enc>/pipelines/<id>/jobs"]`; job log: `["projects/<enc>/jobs/<id>/trace"]`
- Tags / releases: `projects/<enc>/repository/tags`, `projects/<enc>/releases`
- Tree listing: `projects/<enc>/repository/tree?recursive=true&per_page=100`
- Environments: `projects/<enc>/environments`
- GraphQL: `["graphql", "-f", "query=..."]`
- Helper: `scripts/failed_pipelines.sh <group/repo> [ref]` lists recent failed pipelines.

Pitfalls
- Project paths must be URL-encoded (`group%2Frepo`) in endpoints; the typed methods do this for you.
- `-f/-F` flags make `glab api` send POST; add `-X GET` if you pass query fields that way.
- Search needs the instance to have search enabled; fall back to the tree plus `read_file`.
- Trace and file outputs can contain secrets; scrub before storing anything in the graph.
- Rate limits (429) and 404 for projects the token cannot see look alike; check `verify()` and the project path first.
