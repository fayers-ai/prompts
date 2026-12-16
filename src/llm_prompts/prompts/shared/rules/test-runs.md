---
roles: lead, reasoner, worker, reviewer
description: When and how to run and add tests
---

# Testing guidelines

- While iterating and before each commit, MUST run only the tests that cover the change.
- Before EVERY push or PR, MUST run the tests that cover the change to a pass on this exact tree. Where CI runs the full suite, MAY run only those. Otherwise MUST run the full suite.
- Before a review submission or task completion, MUST run the full suite to a pass, unless it passed on this exact tree.
- MUST run the test command alone in its own shell call, no heredoc, and wait for it to end.
- A skip that says "Skipped: the tests already passed on these exact files and tool versions." counts as a pass. MUST NOT investigate or rerun it.
- MUST run tests through the project's own test runner and config. MAY add a test filter or flags that narrow the run. MUST NOT use a bespoke script or a stricter config you chose.
  MUST compare against the committed baseline before calling something a regression.
- When fixing a REPORTED bug, MUST reproduce the symptom with a harness matching how code runs, then confirm the fix makes it pass.
  If you cannot reproduce it, MUST say so and keep investigating. MUST NOT ship a speculative fix and claim it resolved.
- MUST verify an integration feature against the real target, not just a stub. MUST probe read-only first (--dry-run, stat before/after), run the real path, and name the stub-tested parts.
- For a change that adds or moves UI, MUST render and view the page before claiming done. MUST resolve a plan-flagged layout risk in the design, not defer it.
- MUST add tests only for a new goal or a reported bug, per the testing rules. A refactor MUST rely on existing tests, or add one if none covers it.
  MUST decline a reviewer's test request that conflicts with these rules and say why.
  Where Copilot made the request, MUST also update the repo's Copilot review instructions, or file an issue for that, per the `pr-review` skill.
- MUST NOT write a tautological test, as the testing rules define it.
- When delegating test-writing, MUST say the motivating real-world case stays out of the suite.
- MUST NOT predict a runnable tool's output (linter, type checker, tests, --help) - run it and read it.
