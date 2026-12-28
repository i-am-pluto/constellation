# graph.links

How applications talk to each other, through `interface` nodes.

**Edit this when you** change what links two applications.
**Start at** `service.py`.

## Exposes
- `service.KINDS` — the kinds of link between applications
- `service.add_link` — write one link between two applications
- `service.link_calls` — draw the links the scanned code states outright
- `service.neighbour_apps` — applications one hop away
- `service.outbound_calls` — HTTP calls the scanners saw, by application
- `service.peers` — the other ends of an application's interfaces

## Uses
- `graph.model`: `models.Edge`, `models.Node`, `models.scanner_source`

## Owns
- none
