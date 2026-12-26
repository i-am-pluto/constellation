# Apps talking to each other: plan (proposed, not built)

## Short answer
Yes, it can be generic, and it does not need a connector or plugin per protocol. A link between two apps is
**graph data plus one skill file**, not a vendor. Vendors are only needed to *poke* a link (see "Testing").

## Model
- One node type, `interface`: the thing in the middle. `props.kind` = http | queue | topic | event | table | library.
- Two edge types, both category `interface`: `sends_to` and `receives_from` (application -> interface).
  "A talks to B" is derived: A sends to X, B receives from X. It works for SQS/SNS, where the two sides never
  name each other, and for HTTP (the server receives, the client sends).
- Each edge keeps **evidence** (`repo, file, line` on that side), connection info (URL variable, queue name,
  auth *variable name*, environment) and the usual source and confidence. Never secret values.
- `depends_on` stays, filled from these.

## The skill file
`skills/categories/interface/SKILL.md`, the same first layer logs and docs already use:
find the other side; open the evidence lines, not the whole repo; follow one request or message end to end
(ids, timestamps) in both apps' logs; check contract, auth, timeout, retry and dead-letter; test read-only first.
Layer 2 (vendor) is empty unless a probe exists. Layer 3 is the edge's connection info.

## Finding links
What exists: `scanners/treesitter` extracts HTTP routes and calls, but links apps only **within one repo**.
Measured on your graph today: 51 outgoing calls (hub 6, job-hunter 43, tijori 2; includes tests), **0 routes**
(plain Node handlers are not recognised). So rules alone would find nothing here.

1. **Rules** (cheap, exact): a cross-repo linker over stored `code_facts`, run after every scan; resolve base
   URLs from compose files and `.env.example` (names and hosts only); add SQS/SNS/Kafka publish and consume
   patterns, and take queue names from Terraform where present.
2. **Agent** (for what rules miss): during onboarding it reads the server's handler and each unresolved call,
   and records model facts with file and line.
3. **Questions** (for what code cannot say): "tijori posts to `$PULSE_URL/api/events`. Is that pulse?" Your
   answer is locked. You can also just tell the chat "hub proxies notes" and accept the card.

A link seen on both sides is confident; on one side it is a question, never a guess shown as fact.

## Using a link while debugging or testing
1. **Code:** chat and loop runs cannot read repos today (only onboarding can). Give them read and search over
   the app's repo and its **direct** neighbours, starting at the evidence lines. Needs the checkout path stored
   on the repository node, and a deny list (`.env*`, keys, credentials) on top of the existing redaction.
2. **Neighbour's connectors:** a run currently gets only its own app's vendors. Include the direct neighbours'
   **read** tools and connection info (one hop; private categories still need a grant).
3. **Testing:** two generic local vendors, configured by the edge: `http-probe` (GET only, only to hosts on an
   interface edge, no redirects) and `queue-inspect` (depth and dead-letter attributes; never consumes).
   Anything that writes or sends is a proposal you accept. No production target unless the edge says so.

## For production
- **Repo access:** clone with read-only tokens (encrypted like vendor tokens); rescan on merge (webhook) or by loop.
- **Staleness:** every link shows when its evidence was last seen; a rescan that no longer finds it marks it stale.
  Check first whether incremental scans already retire removed facts.
- **False matches:** `/api/health` exists everywhere; never link on path alone, require a host or variable match.
- **Privacy and cost:** neighbour code goes to the model, so it follows repo permissions; cap files and spend.
- **Teams:** who may read which repo must be enforced per user before more than one person uses it.
  Constellation has no user accounts today, so this is the largest gap for company use.

## Order of work (each step useful alone)
1. Node and edge types, skill file, add and confirm links from chat, show them on app pages and the graph.
2. Cross-repo linker, agent reading during onboarding, questions for unresolved calls.
3. Repo read tools in chat and loops; neighbour connectors.
4. Queues, topics and events.
5. Probes, and a loop that reports new or broken links.

## Decisions for you
- Start with steps 1 to 3 on your family apps (HTTP and shared database)? Recommended: they have no queues to test
  step 4 against.
- Should testing ever send real requests that change data, even with Accept? Recommended: not against live apps.
