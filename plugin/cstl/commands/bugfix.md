---
description: Fix a bug: root cause, failing test, approved fix, verification
---
Fix: $ARGUMENTS

Use these agents if your harness has them: `cstl agents` lists them and `cstl install agent <name> --for <claude|omp>`
installs one (ask first; see the cstl skill, `setup.md`). Without one, do its step yourself and say so.
Give each agent the request, the files it may write and where earlier findings are; pass findings as files, not
pasted text. At most two at once, only on independent work, never two writing the same files.

1. investigator: root cause and reproduction steps. `cstl how <app> logs` says where to look.
2. tester: reproduce it; add a failing regression test where practical.
3. Check the evidence yourself. Ask the user if the fix changes behaviour or design.
4. implementer: fix.
5. tester: verify and run the regressions.
6. reviewer: check the change, when the risk justifies it.
7. Report the cause, the fix, what was run and what is still open.
