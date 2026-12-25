# Loops: implementation plan
Spec: `2026-12-25-loops-design.md`. Branch `standalone`, inline, test-first, one commit per task.

1. **Docker logs connector.** `vendors/local_server/docker_logs.py`: `list_containers()`,
   `container_logs(container, since="24h", contains=None, tail=500)`; family `docker-logs`; bundle and skill in
   `vendors/library/docker-logs` (category `logs`). Says when output was cut.
2. **Loops core.** Migration 017 (`loops`, `loop_reports`, proposal kind `loop`); `loops/schedule.py`
   (`Schedule`, `next_run(schedule, after)`); `loops/store.py` (`LoopSpec`, `LoopStore` with `claim`).
3. **Planning in chat.** Tools `propose_loop`, `list_loops`; accept creates, updates or deletes; persona rule;
   chat card.
4. **Running.** `loops/runner.py` (`LoopRunner.run(loop)`: one run per application via `run_access`,
   `run_assembly`, `run_agent`, trigger `schedule`); `loops/scheduler.py` (`tick`, `run_now`, `recover`);
   `RunContext.loop_id` hides `start_scan`, `propose_loop`, `show_in_graph`.
5. **Seeing it.** `/api/loops`, `/loops` pages, nav, DESIGN.md, restart the service, live check.

Review focus: a source that cannot be read must not report as fine; no overlap or run storm after downtime;
an unattended run gets no write tool; log secrets never reach the model or a report; cut output says so.
