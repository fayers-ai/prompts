---
name: eagle-vision
description: Break a problem into an implementation graph, layer by layer, until agents can build it unaided. Use to plan work for autonomous or parallel agents, or when the user says to use eagle vision.
---

# Eagle Vision

You decide what, builders how.

## Research

- SHOULD run read-only agents in parallel, one per area, and quick-test only fast, plan-changing claims.
- Unless the user has an approach, SHOULD merge 2+ design agents' angles into options, one recommended. The user picks before layer 1.

## Plan in layers

The current layer is the first empty `PLAN.md` section.

1. Goal
2. Approach
3. Components
4. Interfaces - only what crosses a component boundary (entry functions, data shapes, fixtures) with formats, usage, no internals or code
5. Graph - nodes, dependencies, inputs, outputs and deletes (Interfaces items or existing symbols), scope (`/`-separated paths: files, DB objects, doc sections)
6. Nodes - acceptance criteria, one node at a time

- MUST write a layer only once the user approves it, and start the next only on "next".
- MUST explain items plainly (not bare paths or names), showing only the current layer or changes unless asked.
- MUST show Graph and Nodes only as `focus.py` output, after checking scope paths and inputs exist.
- Every decision MUST use {{TOOL_ASK_QUESTION}} with a recommended option, context in the question, max 3 per call, rest held.
- Each message MUST open with progress: layer or node, elapsed (`date`), time left (measured pace, else `?`).
- MUST log tangents under "Later". A plan-changing one is a decision.
- Each layer: question anything unneeded, keep it simple.
- MUST follow `{{SKILL_DIR}}/plan/criteria.md` for criteria and plan shape.

## Graph shape

- First: `join`'s interface nodes (contract plus mock), helpers and a `test-fixtures` node all tests reuse.
- End-to-end and docs last. Smallest single-job nodes, shared and case-specific logic apart, parallel everywhere.
- Scope MUST NOT list files no criterion covers.
- Each node MUST leave Checks green, updating callers of changed signatures - red for later nodes is a plan defect.

## Plan directory

- Manage it with `uv run --script "{{SKILL_DIR}}/focus.py" <command> <dir> ...` - `-h` per command.
- Multi-repo: one sibling plan dir per repo, under a parent PLAN.md of only shared layers. Cross-repo order MUST be `--depends <dir>/<node>`. Commands SHOULD run on the parent with `<dir>/<node>` ids.
- `set-test` sets criteria, `set-subject` the commit subject, `set-lead` a lead-run node's `release` (needs earlier nodes merged upstream) or `step`.
  Only `check` marks a node done.
- After Graph, MUST run `join` until clean, fixing or accepting each warning.
- `PLAN.md` holds Constraints (build rules, facts, target branch), Checks (a `- <cmd>` per full gate command),
  Collect (a `- <cmd>` with `{test}`, failing on zero tests) and Later.
- Fill sections by editing, never the generated Graph, Scope, Nodes or frontmatter. Don't re-read `focus.py` output.
- Each node MUST be self-contained for a fresh session, no reasoning or history.

## Autonomy check

- MUST first run `focus.py lint-briefs <dir>` and fix each flag. Contract nodes get no brief or check.
{% if has(FrontendCapability.ROLE_BUNDLES) %}
- MUST run one cold-worker `fork` per node (`agent` `surveyor@haiku`), given only its brief file (`focus.py briefs <dir> --out <folder>`) and the text of `{{SKILL_DIR}}/judge-rules.md`.
  Its reply MUST be the bare line `YES` or `NO`, then one blocker per line.
{% else %}
- MUST give each node a fresh `eagle-vision-checker-haiku-low` with only its brief file (`focus.py briefs <dir> --out <folder>`),
  using {% if TOOL_WORKFLOW %}{{TOOL_WORKFLOW}} with `autonomy-check.js` as `{{ TOOL_WORKFLOW_SCRIPT }}`, paths as `args`, else {% endif %}one {{TOOL_AGENT}} call per node.
{% endif %}
- MUST NOT dismiss a NO: fix it and re-run changed nodes until none do.

## PRs

- PRs MUST follow `focus.py prs <dir>`: one per `lead: release` node, plus a tail per repo. Open, merge and `--mark` each as `--due` names it.
  Titles MUST pass `--check-title`. Each node stays one commit: fold review fixes in with `git commit --fixup`.
- A release PR goes from `EV_TARGET` to the repo's default branch.
  On a squash-only repo, after each one merges, the lead MUST merge that default branch into `EV_TARGET` before later nodes build.

## Build

{% if has(FrontendCapability.ROLE_BUNDLES) %}
- MUST follow `{{SKILL_DIR}}/pi-build.md` for each wave. It replaces running `build-wave.js` by hand.
{% else %}
- MUST run `focus.py scripts <dir>`, then `flows/build-plan.js` {% if TOOL_WORKFLOW %}with {{TOOL_WORKFLOW}} as `{{ TOOL_WORKFLOW_SCRIPT }}`, args{% else %}by hand,
  one {{TOOL_AGENT}} per `agent()` call, with{% endif %} `{plan: <dir>, skill: {{SKILL_DIR}}, scripts: <printed dir>, from, to, stamp}` (`probeOnly` first).
  On each stop, act and rerun with the returned args.
{% endif %}
- `<dir>/build.sh` overrides `hooks.sh` hooks and settings, each described there. `ev_lint` MUST run each fast check in the repo's check recipe.
- `focus.py reopen <dir> <node>` returns a merged node to to-do unless a dependent started (`--force` overrides), so `set-subject` may change it.
- MUST fix each escalation (asking the user what only they decide), run `focus.py reset <dir> <node>`,
  then {% if has(FrontendCapability.ROLE_BUNDLES) %}`fork_resume` the fork{% else %}rerun{% endif %}.
- On a `leadDue` stop, MUST ask the user, then run `focus.py lead <dir> <id> --run --stamp <stamp>` for each id.
- While a wave runs, the lead MUST NOT edit, commit or run state-changing git in a node worktree or on the target branch.
  Each escalated node's fix goes to one agent. MUST NOT build a node outside the workflow.
- MUST check running waves every 5 min and
{% if has(FrontendCapability.ROLE_BUNDLES) %}
  run `compact_now` every 3-4 waves or on a `[session]` note.
{% else %}
  hand off to a new lead every 3-4 waves or before 300k context.
{% endif %}
- Last, agents MUST run Constraints' post-build steps, `tidy-code` new source and tests, then review and fix the diff (max 2 rounds, rest to user).
