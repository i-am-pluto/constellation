---
description: Build a complex feature: plan, agree acceptance criteria, approve, implement, test, review
---
Build: $ARGUMENTS

Use these agents if your harness has them: `cstl agents` lists them and `cstl install agent <name> --for <claude|omp>`
installs one (ask first; see the cstl skill, `setup.md`). Without one, do its step yourself and say so.
Give each agent the request, the files it may write and where earlier findings are; pass findings as files, not
pasted text. At most two at once, only on independent work, never two writing the same files.

1. architect: investigate and plan.
2. tester: acceptance criteria and scenarios, no files yet.
3. Show the user both and wait for approval. Change nothing before it.
4. implementer: implement the approved plan.
5. tester: write and run the tests.
6. reviewer: review implementation and tests, when the change is substantial or risky.
7. implementer: fix the valid findings; say why others are rejected.
8. tester: final regression run.
9. Summarise: changes, commands run with their results, open risks.
