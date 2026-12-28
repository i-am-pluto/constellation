# workflows.questions

Questions for a person: gaps, confirmations, vendor bindings and what agents ask.

**Edit this when you** change what gets asked or what an answer does.
**Start at** `generation.py`, then `answering.py`.

## Exposes
- `dependencies.get_question_service` — dependency: the app's QuestionService
- `exceptions.QuestionClosed` — error: already answered
- `exceptions.QuestionNotFound` — error: no such question
- `models.Answer` — a person's answer
- `models.Question` — an open or closed question
- `models.QuestionStatus` — question states
- `routes.router` — JSON API routes
- `service.QuestionService` — generate, list, add and answer questions

## Uses
- `graph.model`: `dependencies.get_graph_service`, `exceptions.GraphValidationError`, `models.Edge`, `models.EdgeType`, `models.Node`, `models.NodeType`, `models.edge_id`, `privacy.GraphGrantStore`, `queries.low_confidence`, `queries.nodes_missing_edge`, `service.GraphService`
- `integrations.connectors`: `catalog.subtype_names`
- `integrations.vendors`: `models.Vendor`

## Owns
- route `/api/questions*`
- table `questions`, `answers`
- files `questions/completeness.json`
