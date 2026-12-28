---
name: gitlab
description: Using the gitlab tools (gitlab_repo, gitlab_merge_requests, gitlab_pipelines, gitlab_api, ...).
---

# GitLab tools

Read-only, through `glab`. The token is the vendor login (`GITLAB_TOKEN`); the project path comes from the
edge's connection info (pass it as `project`, e.g. `group/sub/repo`; the tools encode it).

- `gitlab_repo`, `gitlab_changes(project, since)` (commits and merge requests, tagged by kind),
  `gitlab_read_file(project, path, ref)`, `gitlab_search(project, query)`, `gitlab_merge_requests`,
  `gitlab_pipelines(project, ref, status)`, `gitlab_deployments(project, environment)`: first page only.
- `gitlab_api(endpoint)` is any GET, e.g. `projects/group%2Frepo/pipelines/123/jobs` or
  `projects/<enc>/jobs/<id>/trace` for a job log. Flags and other methods are refused.
- Blob search needs search enabled on the instance; otherwise list the tree and read files.
- 404 can mean the token cannot see the project; check `gitlab_check()` and the path first.
