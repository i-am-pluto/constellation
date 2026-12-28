# board

The task board: tasks are graph nodes with a fixed set of status moves.

## Exposes
- `models.BOARD_COLUMNS` — the task statuses shown as columns, in order
- `models.TRANSITIONS` — which status a task may move to from which
- `models.TaskStatus` — the task statuses
- `service.BoardService` — create, move and list tasks (graph nodes)
- `service.InvalidTransition` — error: that move is not allowed
- `service.StatusConflict` — error: the task moved in the meantime
- `service.TaskNotFound` — error: no such task

## Uses
- `graph`: `models.Edge`, `models.EdgeType`, `models.Node`, `models.NodeType`, `service.GraphService`, `service.GraphValidationError`
- `redaction`: `scrub`

## Owns
- none
