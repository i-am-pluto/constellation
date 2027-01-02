---
description: Compare alternatives for an architectural decision, without implementing it
---
Decide: $ARGUMENTS

Use these agents if your harness has them: `cstl agents` lists them and `cstl install agent <name> --for <claude|omp>`
installs one (ask first; see the cstl skill, `setup.md`). Without one, do its step yourself and say so.
Give each agent the request, the files it may write and where earlier findings are; pass findings as files, not
pasted text. At most two at once, only on independent work, never two writing the same files.

1. architect: the alternatives and their trade-offs. Check `cstl search` for earlier decisions.
2. investigator: only for evidence that is missing.
3. tester: how testable each alternative is.
4. Present the trade-offs and a recommendation. Implement nothing until the user approves; then record it in the
   context repo as `decisions/<date>-<topic>.md`.
