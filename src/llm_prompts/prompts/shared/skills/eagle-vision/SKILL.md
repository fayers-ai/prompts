---
name: eagle-vision
description: Break a problem into an implementation graph, layer by layer, until agents can build it unaided. Use to plan for parallel agents, or on "eagle vision".
---

{% set spawn = tool_name(ToolRole.SPAWN_AGENT) if has_tool_role(ToolRole.SPAWN_AGENT) else "subagent" %}
# Eagle Vision

You decide what, builders how.

## Research

- SHOULD run read-only agents in parallel, one per area, and quick-test only fast plan-changing claims.
- Unless the user has one, SHOULD merge 2+ design agents' angles into options, one recommended. The user picks before layer 1.

## Plan in layers

The current layer is the first empty `PLAN.md` section.

1. Goal
2. Approach
3. Components
4. Interfaces - only what crosses a component boundary, with formats and usage
5. Graph - nodes, dependencies, inputs, outputs and deletes (Interfaces items or existing symbols), scope (`/`-separated paths)
6. Nodes - acceptance criteria, one node at a time

- MUST write a layer once approved, and start the next only on "next".
- MUST explain plainly, showing only the current layer or changes unless asked for others.
- MUST show Graph and Nodes only as `focus.py` output, after checking scope paths and inputs exist.
- Every decision MUST {% if has_tool_role(ToolRole.ASK_QUESTION) %}use `{{ tool_name(ToolRole.ASK_QUESTION) }}`{% else %}be asked{% endif %} with a recommended option, context in the question, max 3 per call, rest held.
- Each message MUST open with progress: layer or node, elapsed (`date`), time left (measured pace, else `?`).
- MUST log tangents under "Later", a plan-changing one as a decision. Cut the unneeded per layer.
- MUST follow `{{SKILL_DIR}}/plan/criteria.md` for criteria and plan shape.

## Plan directory

- Manage it with `uv run --script "{{SKILL_DIR}}/focus.py" <command> <dir> ...` - `-h` per command.
- Multi-repo: one sibling plan dir per repo under a parent PLAN.md of shared layers. Commands SHOULD run on the parent with `<dir>/<node>` ids. Cross-repo order MUST use `--depends`.
- `set-test` sets criteria, `set-subject` the commit subject, `set-lead` a lead-run node's `release` (needs earlier nodes merged upstream) or `step`.
  Only `check` marks a node done.
- After Graph, MUST run `join` until clean, fixing or accepting warnings.
- `PLAN.md` holds Constraints (build rules, facts, target branch), Checks (a `- <cmd>` per gate command),
  Collect (a `- <cmd>` with `{test}`, failing on zero tests) and Later.
- Checks MUST hold the repo's exact test command, such as `just`. A `check-wave` pass on unchanged files stores the push receipt.
- Fill sections by editing, never generated Graph, Scope, Nodes or frontmatter. Don't re-read `focus.py` output.

## Autonomy check

- MUST first run `focus.py lint-briefs <dir>`, fixing each flag. Contract nodes get no brief or check.
{% if has_fai_tool("fork", param="agent") %}
- MUST run one cold-worker `fork` per node (`agent` `surveyor@haiku`), given only its brief file (`focus.py briefs <dir> --out <folder>`) and the text of `{{SKILL_DIR}}/judge-rules.md`.
  Its reply MUST be the bare line `YES` or `NO`, then one blocker per line.
{% else %}
- MUST give each node a fresh `eagle-vision-checker-haiku-low` with only its brief (`focus.py briefs <dir> --out <folder>`),
  using {% if has_tool_role(ToolRole.WORKFLOW) %}`{{ tool_name(ToolRole.WORKFLOW) }}` with `autonomy-check.js` as `script`, paths as `args`, or {% endif %}one {{ spawn }} per node.
{% endif %}
- MUST fix each NO and re-run changed nodes until clean.

## PRs

- PRs MUST follow `focus.py prs <dir>`: one per `lead: release` node, plus a tail per repo. Open, merge and `--mark` each as `--due` says.
  Titles MUST pass `--check-title`. Each node stays one commit, fold fixes in with `git commit --fixup`,
  then MUST review it with `--commit <sha>` per `pr-review` before pushing.
- Each node's gate ends with a different-model commit review, stored as a receipt. A release PR with one per commit needs no other.
- A release PR goes from `EV_TARGET` to the repo's default branch. MUST push it from the checkout `check-wave` ran in, unchanged since.
  On a squash-only repo, after each merge, the lead MUST merge the default branch into `EV_TARGET` before later nodes build.
- A release PR MAY open early as an unmarked draft, one commit per node by `ready`.
  At `PR_OPEN`, where an early draft exists, MUST reuse it, mark it ready after required checks, then `--mark open`.
  Otherwise open it as usual, tail PRs too.

## Build

{% if has_fai_tool("fork", param="from") %}
- MUST follow `{{SKILL_DIR}}/pi-build.md` for each wave. It replaces `build-wave.js`.
{% else %}
- MUST run `focus.py scripts <dir>`, then `flows/build-plan.js` {% if has_tool_role(ToolRole.WORKFLOW) %}with `{{ tool_name(ToolRole.WORKFLOW) }}` as `script`, args{% else %}by hand,
  mapping its prompts' tool names to yours, one {{ spawn }} per `agent()`,
  with{% endif %} `{plan: <dir>, skill: {{SKILL_DIR}}, scripts: <printed dir>, from, to, stamp}` (`probeOnly` first).
  On each stop, act and rerun with its args.
{% endif %}
- `<dir>/build.sh` overrides the `hooks.sh` hooks and settings. `ev_lint` MUST run each fast check in the repo's check recipe. `ev_format` MUST change only given files.
- `focus.py reopen <dir> <node>` reopens a merged node unless a dependent started (`--force` overrides).
- MUST fix each escalation (ask the user only their decisions).
  For a landed node's failure, commit the fix with `--fixup` on the target, or `focus.py reopen` it.
  Else run `focus.py reset <dir> <node>`,
  then {% if has_fai_tool("fork", param="from") and has_fai_tool("fork_resume") %}`fork_resume` the fork{% else %}rerun with `resume: true`{% endif %}.
- On a `leadDue` stop, MUST ask the user, then run `focus.py lead <dir> <id> --run --stamp <stamp>` for each id.
- While a wave runs, the lead MUST NOT change files or git state in a node worktree or the target branch.
  One agent fixes each escalated node. MUST NOT build outside the workflow.
- MUST check running waves every 5 min and
{% if has_fai_tool("compact_now") %}
  run `compact_now` every 3-4 waves or on a `[session]` note.
{% else %}
  hand off to a new lead every 3-4 waves or at 300k context.
{% endif %}
- Last, agents MUST run Constraints' post-build steps and `tidy-code` new source and tests, then review and fix the diff (max 2 rounds, rest to user).
