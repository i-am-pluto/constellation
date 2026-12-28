---
name: source
description: How to read an application's source host (GitLab, GitHub): repository, merge requests, pipelines, deployments.
---

# Source

You reach this through a `hosted_in` edge. The edge's **connection info** names the project path (or id),
the host for self-managed instances, the default branch and the environments that matter.

## How to work
1. Use the project from the connection info; encode paths as the tools expect.
2. For "what changed": recent merge requests and commits in the window; for "is it broken": latest pipelines
   on the default branch, then the failing job.
3. Deployments tell you what runs where; tie them to runtime edges.
4. Job logs and files can hold secrets; summarise them.
5. Anything that changes the repository or pipelines is a vendor write: propose it.
