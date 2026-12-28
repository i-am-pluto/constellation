# sessions

The append-only event log a job or chat streams to the browser.

## Exposes
- `models.EventType` — the event types of a job or chat
- `models.JobStatus` — job states
- `models.TERMINAL_STATES` — states a job does not leave
- `models.can_move` — whether a state change is allowed
- `recorder.GraphRecorder` — turns graph history into `graph_change` events
- `store.PostgresEventLog` — the event log of jobs and chats

## Uses
- `graph`: `store.PostgresGraphStore`
- `redaction`: `scrub_obj`

## Owns
- table `job_events`
