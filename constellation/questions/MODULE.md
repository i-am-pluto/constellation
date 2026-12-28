# questions

Questions for a person: gaps, confirmations, vendor bindings and what agents ask.

## Exposes
- `models.Answer` — a person's answer
- `models.Question` — an open or closed question
- `models.QuestionStatus` — question states
- `service.QuestionClosed` — error: already answered
- `service.QuestionNotFound` — error: no such question
- `service.QuestionService` — generate, list, add and answer questions

## Uses
- `connectors`: `catalog.subtype_names`
- `graph`: `models.Edge`, `models.EdgeType`, `models.Node`, `models.NodeType`, `models.edge_id`, `privacy.GraphGrantStore`, `queries.low_confidence`, `queries.nodes_missing_edge`, `service.GraphService`
- `vendors`: `models.Vendor`

## Owns
- table `questions`, `answers`
- files `questions/completeness.json`
