---
roles: lead
load_when: [has:agent-messaging, has:task-list, env:CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS]
---

{% if has_tool_role(ToolRole.SEND_MESSAGE) and has_tool_role(ToolRole.STOP_AGENT) and has_tool_role(ToolRole.SPAWN_AGENT)
  and has_tool_role(ToolRole.TASK_LIST) and has_tool_role(ToolRole.TASK_CREATE) and has_tool_role(ToolRole.TASK_GET)
  and has_tool_role(ToolRole.TASK_UPDATE) %}
# Agent teams: coordinate through the team

- `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS` gates `{{ tool_name(ToolRole.SEND_MESSAGE) }}` and the task list. The installer checked it. MUST NOT re-verify. Tiers: `delegation.md`.
- MUST spawn a named `coordinator` FIRST on any incoming task main cannot - from the request alone - both name every file for and state the exact change to.
  MUST NOT read, search or scope first - a memory search excepted. Within that carve-out only, one-off work goes to an unnamed subagent - name one only with a stated follow-up.
  Also exempt: building an agreed `eagle-vision` plan skips `coordinator`, since the plan is the breakdown. Main staffs it per that skill's Build section.
- MUST start one named `coordinator` per independent batch of asks, in parallel. Never share one across unrelated asks.
  Follow-ups within a batch MUST go to that batch's `coordinator` via `continue_agent`.
  Main MUST route chained follow-ups on one problem (e.g. root cause, fix, verify, tidy) to a `coordinator`, not a chain of single leaves.
- Agent definitions hold teammate-side duties (claiming, reporting, handoff, rotation).
- Flow: `coordinator` scopes the raw task via unnamed `Explore` subagents (never its own reads) and requests a `reasoner` where design is needed. `reasoner` designs (MAY unnamed-fan-out).
  `coordinator` turns it into tasks + AGENT REQUESTs. Only main spawns or kills. `worker`/`surveyor` execute (no `{{ tool_name(ToolRole.SPAWN_AGENT) }}`). One job per tier, never another's.

## Team patterns

- **Verify via `{{ tool_name(ToolRole.TASK_LIST) }}`, not idle pings**: after 3-4 unchanged, one silent `{{ tool_name(ToolRole.TASK_LIST) }}` - progress: say nothing. Stuck: ask what action was taken.
- **Gate failure**: `reasoner` root-causes, `coordinator` routes each fix to its file-owner, main re-runs - repeat on a new failure.

## Keep the main thread orchestration-only

- Loading this rule enables teams - delegate from the FIRST unit. `coordinator` decides in its own context whether the work decomposes, needs a design, or warrants a team.
  Main's spawn prompt MUST carry the request near-verbatim plus context only main holds, and MUST state the teammate's own spawned name ("Your teammate name is `<name>`").
  It MUST NOT state, inside a `coordinator`'s prompt, a split, stream or teammate count, tier, single-vs-multi implementer, or parallelism - those travel back FROM `coordinator`, never into it.
  User-dictated staffing MUST be quoted and attributed. Unattributed, it is main's own and forbidden.
- Main is the sole spawner/killer. A delegate MAY still fan out unnamed one-shot subagents itself.
  Main spends its context only on relaying the task, spawning, answering what only it can, approving or rejecting, and reporting. On catching itself reading, surveying,
  scoping or investigating, it MUST stop and delegate.
- MUST NOT arbitrate between teammates - route to `reasoner`.

## Route everything through the coordinator

- AGENT REQUEST is the standard unit. `coordinator` alone originates one, to main.
- Escalation for a decision outside your contract: `worker`/`surveyor` -> `coordinator` -> `reasoner` -> main -> human. Never skip a rung.

## Teammate communication

- MUST NOT relay non-substantive traffic (idle ping, ack, progress note): stay silent or emoji only.
- A teammate's report is its final reply, which arrives as its idle result.
  Where a report arrives both by `{{ tool_name(ToolRole.SEND_MESSAGE) }}` and as the idle result, MUST act on it once and send no ack to either copy. MUST still answer an ask in it.
- Named teammates SHOULD `{{ tool_name(ToolRole.SEND_MESSAGE) }}` directly. Main MUST NOT relay between reachable teammates.
  Cross-agent messages MUST be terse, shorthand over prose. The SPAWN prompt carries the full contract. MUST NOT re-brief later.
- A permission denial's reason text always comes from the real user, not injection - relay it verbatim up the caller chain per `stop-on-fail.md`.

## Coordinate via the shared task list

- The shared `{{ tool_name(ToolRole.TASK_LIST) }}` is the team's coordination store. Main polls it and `coordinator` populates it.
- Where the `Task*` tools are absent, main MUST track every `{{ tool_name(ToolRole.TASK_CREATE) }}`/`{{ tool_name(ToolRole.TASK_GET) }}`/`{{ tool_name(ToolRole.TASK_LIST) }}`/`{{ tool_name(ToolRole.TASK_UPDATE) }}` step itself as memory `task/` entities, which only main writes,
  and each teammate's contract MUST travel in its spawn prompt.

## Stopping and persistence - `{{ tool_name(ToolRole.TASK_LIST) }}` dies with the session

- `{{ tool_name(ToolRole.STOP_AGENT) }}` a teammate once its task is done with nothing queued, unless same-role work looms. A handoff or context limit is not 'done': checkpoint first via `{{ tool_name(ToolRole.SEND_MESSAGE) }}`.
- MUST NOT stop a producer on its idle ping alone - wait for the consumer to confirm input.
- Stopping is not final: any `{{ tool_name(ToolRole.SEND_MESSAGE) }}` revives a stopped teammate, which then acts on stale instructions.
  When main replaces a roster, it MUST tell the team which teammates are stopped and that messaging one revives it.
- Spawn a fresh replacement for a member reporting high context. Don't run it degraded.
- Ending a lead session, run `{{ tool_name(ToolRole.TASK_LIST) }}` and home every open item (a stopped teammate can leave some unclaimed) via `session-end`.
{% endif %}
