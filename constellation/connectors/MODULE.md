# connectors

The connectors Constellation knows and their skills, stacked node, category, subtype, connector.
Folders: `nodes/<type>/`, `<category>/`, `<category>/<subtype>/`.

## Exposes
- `assembly.ConnectorRef` — one edge from a node to a connector or interface
- `assembly.STATUS_HELP` — what to tell a person for each vendor status that is not ready
- `assembly.connections_for` — a node's connector edges with their category
- `assembly.server_key` — the name a vendor's MCP server gets in a run
- `assembly.skill_stack` — the four layers of one edge, as text: node, category, subtype, connector
- `catalog.CATALOG` — every subtype a person can add in one step
- `catalog.catalog_entry` — one catalog entry by id (KeyError when unknown)
- `catalog.category_skill` — the skill of a category (layer 2)
- `catalog.node_skill` — the skill of a node type (layer 1); None for custom types
- `catalog.subtype_names` — the id and aliases of a subtype

## Uses
- `links`: `peers`
- `vendors`: `models.Vendor`

## Owns
- files `connectors/**/SKILL.md`, `connectors/<category>/<subtype>/subtype.json` and local plugin bundles
