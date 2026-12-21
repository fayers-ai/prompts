# Eagle Vision pi build

- On pi, per wave, MUST fork one team that reports once to the lead. No step replays a script call by hand.
  The team forks a base fork that reads the plan once, then one `worker` fork per node from that base.
  Forks use model classes `worker@sonnet`, `surveyor@haiku` (checks) and `reasoner@opus` (triage).
- A writer MUST mark a checkpoint, commit its tests, rewind to the mark with a summary naming the test commit, then build.
  The gate MUST run `focus.py tests <node> --commit <sha>` and fail where test files changed since.
- `focus.py gate` prints `<PREFIX>_ESCALATE` after 3 failed rounds or on a change outside the node's scope, and `tests` after 2 failed rounds. The fork MUST then stop and escalate.
- The team MUST run `focus.py waves <dir>` to list the wave's nodes.
  Before wave 1 it MUST run `focus.py probe <dir> [sub] --wave N --stamp S --worktree <path>`.
- The base fork MUST start cold as `worker@sonnet`. Each node writer forks `from` it with role writer.
- A writer MUST run `focus.py start <plan> <node>` before it builds.
  It MUST gate with `focus.py gate <dir> <node> --wave N --stamp S --worktree <writer worktree> --attempt N`.
  `--worktree` skips the add and sync steps. A pass prints `GATE_PASS <sha>`.
- Writers land on the team's branch, not by a merge step. `EV_TARGET` in `hooks.sh` MUST name that branch.
- A landing that reports a rebase conflict MUST NOT stop the wave. The team MUST run `focus.py reopen <plan> <node>`, then `fork_resume` that writer.
  The writer rebases onto the team branch and keeps both sides of each conflict as its brief says.
  It then runs `focus.py start` and `focus.py gate`, and ends its turn to land again. A second conflict escalates to the lead.
- Before landing, the team MUST run `focus.py checks <plan> base --wave N --stamp S --touched d1,d2`.
  After landing, it MUST run `checks <plan> wave-build ...` and `checks <plan> cw-<dir> ...` per touched dir.
  Each prints `CHECK_OK` or `CHECK_FAIL`.
