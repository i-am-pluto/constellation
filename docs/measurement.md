# Does cstl help? Measurement protocol

## Method
- Each task runs twice with cstl and twice without, fresh sessions, alternating order, same model, in the app's repo.
- **Without:** a throwaway `HOME` and harness config dir with no `skills/cstl` and no instruction block, `cstl` not on
  `PATH`, `CSTL_CONTEXT` unset. Check `command -v cstl` fails before recording.
- Record: tokens, wall time, correct (yes/partly/no), wrong commands, times the user had to step in.
- Also count context-repo commits per week (is write-back happening?).
- Baseline is taken before the new prompts are installed and before any app is re-onboarded.

## Tasks
The 10 tasks and their expected answers name private apps, so they are kept outside this repo. The user confirms
each expected answer before the first run.

## Results
| # | Run | With cstl | Tokens | Seconds | Correct | Wrong commands | User help |
|---|---|---|---|---|---|---|---|
