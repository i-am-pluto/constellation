# harness

The model runtimes (Claude Code, Claude SDK) and their transcripts.

## Exposes
- `base.EventCallback` — the type of a run event listener
- `base.HarnessRuntime` — the interface every model runtime implements
- `base.Readiness` — whether a runtime can run, and why not
- `base.RunEvent` — one streamed event of a run
- `base.RunRequest` — what one run is given: prompts, servers, tool permissions
- `base.RunResult` — how a run ended
- `select.runtime_from_env` — the runtime named by `CONSTELLATION_HARNESS`
- `transcripts.PostgresTranscriptSink` — records the transcript of a run
- `transcripts.list_transcript` — the stored transcript of a run
- `transcripts.truncate_text` — caps transcript text

## Uses
- `config`: `child_env`, `is_server_secret`
- `redaction`: `scrub`, `scrub_obj`

## Owns
- table `run_transcripts`
- env `CONSTELLATION_HARNESS`, `CONSTELLATION_CLAUDE_BIN`, `ANTHROPIC_*`, `CLAUDE_CODE_USE_BEDROCK`, `CLAUDE_CODE_USE_VERTEX`
- files temporary run folders `constellation-run-*`
