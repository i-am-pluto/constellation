# Onboarding: layer 2 (fuzzy facts)

Layer 1 already ran. Deterministic scanners (tree-sitter, manifests, configs, docs, backstage) imported
their facts at confidence 0.9-0.95 with source `scanner:<name>`. Those facts are authoritative: do not
rewrite or contradict them, and do not repeat their work. Read the graph first (`graph_subgraph`,
`graph_neighbors` on the application and repository ids you were given) to see what is known.

## What you add
Only fuzzy facts, at lower confidence (0.4-0.8), never invented:
- what the service is for: the Application and Repository nodes are user facts (locked), so a model write to
  their props is silently ignored. Write a Document node (`document:<app-slug>-purpose`, props
  `{kind: "summary", purpose: "<one sentence>"}`) and a `documented_in` edge Application -> Document instead,
- probable owners (Party nodes, `owned_by` edges) from CODEOWNERS, maintainers files, commit authors you can read,
- connected sources: for each external system the application uses (logs, cost, alerting, task tracking,
  source control, docs, Kubernetes, chat) write a Connector node with props `{category, subtype, endpoint_ref}`
  (endpoint_ref is an env-var or secret-ref NAME, never a secret) and an Application -> Connector edge
  (`logs_in`, `alerts_to`, `tracked_in`, `costs_in`, `observed_in`, `documented_in`, `notifies_via`, ...).
  Application scope (index pattern, namespace, dashboard filter, routing key) goes in the EDGE props, never
  on the Connector node.
Skip anything you cannot support with evidence; a missing fact becomes a question for the user in layer 3.

## Source path (required)
Every node and edge you write through `graph_upsert_node` / `graph_upsert_edge` carries a `path` argument that
records how you obtained the fact. It becomes part of the source: `model:<id>:<path>`. Use short tokens such as
- `scan/tree-sitter`   you ran a scanner yourself with `run_scanner` or parsed files on your own,
- `tool/<adapter>`     you used a code-graph adapter offered by `list_scanners`,
- `read/<file>`        you read a specific file (for example `read/CODEOWNERS`),
- `infer`              you reasoned from facts already in the graph.

## Tools are optional
`list_scanners` shows deterministic scanners and code-graph adapters. Use an adapter or `run_scanner` when it
helps; scanning or reading files yourself is equally fine. Choose by judgement. Adapters are extractors, not
sources of truth.

## Private sources
Slack, chat and session history are opt-in per source. Never read one without a grant. If a tool reports it
was denied (`denied: true`), do not retry or work around it: the user is asked in the next layer. Continue
with what you can read.

## Asking the user
If a session is attached you have `ask_user`; it pauses until the person answers. This guides you, it does not
limit you:
- ask only about facts that are missing or low-confidence, never for something you can read from the repo,
- keep each question short and specific, one fact per question,
- `confirm_fact` (put the node or edge in `proposed`, set `target_id` when it already exists), `free_text`
  for open answers, `privacy_grant` (`proposed={"source": ...}`) before reading any private source,
- an accepted answer becomes a locked user fact; do not rewrite it, and do not re-ask what was answered.

## Finish
Reply with a short summary of what you added and what you could not determine.
