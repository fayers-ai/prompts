---
name: eagle-vision
description: Break a problem into an implementation graph, layer by layer, until agents can build it unaided. Use to plan work for autonomous or parallel agents, or when the user says to use eagle vision.
---

# Eagle Vision

Nodes build in parallel. You decide what, builders how.

## Research

- SHOULD run read-only agents in parallel, one per area (docs, code, related repos, conventions).
- SHOULD quick-test only fast-to-check, plan-changing claims.
- Unless the user has an approach, SHOULD merge 2+ design agents' angles into options, one recommended.
- The user picks before layer 1.

## Plan in layers

The current layer is the first empty `PLAN.md` section.

1. Goal
2. Approach
3. Components
4. Interfaces - only what crosses a component boundary (entry functions, shared data shapes, helpers, test fixtures) with formats and usage, not internals, field lists, per-case mechanics or code
5. Graph - nodes, dependencies, inputs, outputs and deletes (Interfaces items or existing symbols), scope (`/`-separated paths: files, DB objects, doc sections)
6. Nodes - acceptance criteria, one node at a time

- MUST write a layer to a plan file only once the user approves its text, and start the next only on "next".
- MUST explain items plainly, not bare paths or names, and show only the current layer or changes unless asked.
- MUST show Graph and Nodes only as `focus.py` output, after checking scope paths and inputs are real.
- Every decision MUST use {{TOOL_ASK_QUESTION}} with a recommended option, context in the question, max 3 per call, rest held.
- Each message MUST open with progress: layer or node, elapsed (`date`), time left (measured pace) or `?`.
- Scope creep: MUST log tangents under "Later". A plan-changing one is a decision.
- Each layer: question anything unneeded, keep it simple.

## Graph shape

- First: `join`'s interface nodes (contract plus mock), helpers and a `test-fixtures` node all tests reuse.
- End-to-end and docs last.
- Smallest single-job nodes, shared and case-specific logic apart, parallel everywhere.
- Scope MUST NOT list files no criterion covers.
- Each node MUST leave Checks green, updating callers of changed signatures - red for later nodes is a plan defect.

## Acceptance criteria

MUST follow `{{SKILL_DIR}}/plan/criteria.md` for every node's criteria and the plan shape.

## Plan directory

- Manage it with `uv run --script "{{SKILL_DIR}}/focus.py" <command> <dir> ...` - `-h` per command.
- Multi-repo: one plan dir per repo, as siblings, under a parent PLAN.md of only the shared layers.
- Cross-repo order MUST be `--depends <dir>/<node>`, and commands SHOULD run on the parent with `<dir>/<node>` ids.
- `set-test` with the criteria, `set-subject` with its commit subject. Only `check` marks a node done.
- After Graph, MUST run `join` until clean, and fix or accept each warning (a scope path missing but named like another file, a test command running a test outside scope).
- `PLAN.md` holds Constraints (build rules, verified facts, target branch, conventions), Checks (one `- <cmd>` per full gate command: tests, lint, format, types),
  Collect (one `- <cmd>` with `{test}`, failing on zero tests) and Later.
- Fill sections by editing, never the generated Graph, Scope, Nodes or frontmatter.
- Trust `focus.py` output - don't re-read.
- Each node MUST be self-contained for a fresh session, no reasoning or history.

## Autonomy check

{% if has(FrontendCapability.ROLE_BUNDLES) %}
- MUST run one cold-worker `fork` per node (`agent` `surveyor@haiku`), given only its brief file (`focus.py briefs <dir> --out <folder>`) and the text of `{{SKILL_DIR}}/judge-rules.md`.
  Its reply MUST be the bare line `YES` or `NO`, then one blocker per line.
{% else %}
- MUST give each node a fresh `eagle-vision-checker-haiku-low` with only its brief file (`focus.py briefs <dir> --out <folder>`).
- {% if TOOL_WORKFLOW %}With {{TOOL_WORKFLOW}}, MUST run `autonomy-check.js` as `{{ TOOL_WORKFLOW_SCRIPT }}`, paths as `args`,
  else {% endif %}one {{TOOL_AGENT}} call per node.
{% endif %}
- MUST NOT dismiss a NO: fix it, re-run the changed nodes, until none say NO.

## Build

{% if has(FrontendCapability.ROLE_BUNDLES) %}
- MUST follow `{{SKILL_DIR}}/pi-build.md` for each wave. It replaces running `build-wave.js` by hand.
{% else %}
- Per wave, MUST run `build-wave.js` {% if TOOL_WORKFLOW %}with {{TOOL_WORKFLOW}} as `{{ TOOL_WORKFLOW_SCRIPT }}`, args{% else %}by hand,
  one {{TOOL_AGENT}} per `agent()` call, with{% endif %} `{plan: <dir>, skill: {{SKILL_DIR}}, wave, stamp}`
  (`probeOnly` before wave 1).
{% endif %}
- Build steps go in `<dir>/build.sh`, overriding the script's `HOOKS`, and MUST include `ev_lint` running each fast check in the repo's check recipe.
  The node gate runs the plan's Checks. `EV_GATE_CHECKS=node` in `build.sh` limits it to the node's tests, e.g. for a slow suite.
- To rebuild a merged node, `focus.py reopen <dir> <node>` returns it to to-do and clears its rounds. It refuses while a dependent has started or finished, unless `--force`.
  Then `set-subject` may change its subject.
- MUST fix each escalation (asking the user what only they decide), run `focus.py reset <dir> <node>`, then {% if has(FrontendCapability.ROLE_BUNDLES) %}`fork_resume` the fork{% else %}`resume: true`{% endif %}.
- While a wave runs, the lead MUST NOT edit, commit or run state-changing git in a node worktree or on the target branch. Repairs wait for between waves.
  Each escalated node's fix goes to one agent. MUST NOT build a node outside the workflow.
- MUST check running waves every 5 min and
{% if has(FrontendCapability.ROLE_BUNDLES) %}
  run `compact_now` every 3-4 waves or on a `[session]` note.
{% else %}
  hand off to a new lead every 3-4 waves or before 300k context.
{% endif %}
- Last, agents MUST run Constraints' post-build steps, `tidy-code` new source and tests, then review and fix the diff (max 2 rounds, rest to user).
