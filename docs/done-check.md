# Done check

Evidence that Constellation works end to end. Each row says how it was checked and when.
The previous log (from the first, company-internal build) was retired when Constellation became standalone;
the checks below are re-run against the standalone build.

| # | Item | Status | Evidence |
|---|---|---|---|
| 1 | Full test suite passes | pending | `dev/run-tests.sh` |
| 2 | Chat in claude-code mode answers, streams and proposes | pending | live run |
| 3 | Family apps onboarded and questions answered | pending | acceptance run |
