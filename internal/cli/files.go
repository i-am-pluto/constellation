package cli

// filesHelp is a small context repo that passes `check`: each file is its name, then its text indented by four.
const filesHelp = `The context repo is markdown with YAML frontmatter, one file per thing. A minimal one:

workspace.yml
    repos:
      orders: { path: ../orders }
    connectors:
      opensearch: { url: "http://opensearch:9200" }

apps/orders.md
    ---
    name: orders
    repo: orders
    description: Accepts customer orders
    owners: [checkout-team]
    docs:
      - { title: Runbook, path: docs/runbook.md }
    deployments:
      - { name: orders, image: "registry.example/orders:1" }
    links:
      - to: payments
        via: HTTP POST /v1/charges
        evidence:
          - { repo: orders, path: app.py, line: 11, text: /v1/charges }
    connections:
      - role: logs
        connector: opensearch
        info: { index: "orders-*" }
        auth: env:OPENSEARCH_TOKEN
        read_only_commands: ["GET /orders-*/_search"]
        checked: 2027-01-01
        skills:
          - { do: query, skill: tail-logs, when: reading its logs, repo: orders }
    not_applicable: { traces: no tracing }
    placement:
      targets:
        - { where: { stability: [prod] }, info: "namespace shop" }
    ---
    Free text about the app.

environment.md
    ---
    levels: [stability, cluster]
    targets:
      - { stability: prod, cluster: eu-1 }
    ---
    How deployment works here.

apps/payments.md
    ---
    name: payments
    ---

The file name is the app's name. A link is written in the caller's file; a connection needs role and connector.
A loop is loops/<name>.md: frontmatter name, description, every (30m, 6h, 1d, 7d), then the prompt, where {{app}},
{{window}} and {{previous}} are filled in. It and agents/<name>.md replace the bundled file of the same name.
A scheduled loop may run only the app's read_only_commands; <window> in one becomes the time range, <level> each target.

"auth" names an environment variable: never write a secret. "cstl roles" lists the roles, "cstl check" what is wrong.
"cstl graph show [app]" answers who calls whom, from these links and those found in code; "--format mermaid" draws it.
"cstl how <app> docs" and "how <app> runtime" answer from "docs" and "deployments"; a doc "path" is in the app's repo.
"environment.md" is how the team deploys: its own "levels", the "targets" and, in "source" (info, auth), where the full
list lives. An app's "placement" has one of "targets" (entries of "where", level to list of values; {} is every
target; "except" in an entry leaves values out, and targets without that level), "lookup" (info, auth,
read_only_commands) or "none" (why), and may say "by", "checked" and "evidence". A connection may narrow the
placement for its commands with "where". A read-only command may hold <level>, which is filled in for each target.
"not_applicable" says why a role does not apply to the app. "cstl app" lists in "not_recorded" the expected roles that
are neither recorded nor excused, and "owners" if none. A workspace with its own "roles" marks them "expected: true".
"checked" on a link, connection or fact is the day it was last seen to work, as YYYY-MM-DD; "cstl app" lists in
"unchecked" the expected roles with "read_only_commands" and no such day. "evidence" cites a repo file; "text" is
part of the cited line. "cstl check" reports evidence and doc paths that a repo on this machine no longer backs.
A skill with "repo" is that repo's own .claude/skills/<name>/SKILL.md, or else .agents/skills/<name>/SKILL.md; it is
not copied into the context repo. "cstl how" gives its path.
"cstl learn repos" lists the repos that past sessions ran commands in, and "cstl learn scan" the commands; both read
private history, so ask before running them.
"cstl verify <app>" lists the "read_only_commands" and runs nothing; "cstl verify run <app> <command>" runs one,
exactly as recorded and without a shell, so a pipe or a variable in it makes it not runnable. Ask before running it.
Paste the "run" line of a listed command as it is; do not quote the command yourself.
`
