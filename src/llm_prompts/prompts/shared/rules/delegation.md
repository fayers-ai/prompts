---
roles: lead, coordinator, reasoner
audience: team
load_when: tool-role:spawn-agent
---

# Delegation

- MUST delegate complex thought to {% if delegate_tier("frontier") == "Judgment" %}a judgment{% else %}an {{ delegate_tier("frontier") }}{% endif %} agent, not inline.
- Main MUST run work (research, builds, side lookups such as API reads, diffs and memory, and code edits or fixes, however small)
  in background agents, except a known-target read its step needs or a small lookup.
  A small lookup (under 5 independent reads{% if
  has_tool_role(ToolRole.CODE_RUN) and code_mode() %}, or one `{{ tool_name(ToolRole.CODE_RUN) }}` script{% endif %}) MUST stay inline unless the user asks for a delegate.{% if has_fai_tool("checkpoint") %}
  SHOULD `checkpoint rewind` it once acted on.{% endif +%}
{% if has_fai_tool("fork", param="agent") and has_tool_role(ToolRole.SPAWN_AGENT) %}
- SHOULD run mechanical or review work, writers included, as a cold worker (`{{ tool_name(ToolRole.SPAWN_AGENT) }}` + its tier's `agent`, else `model`), judgment and side lookups as a warm fork.
  A writer or team `{{ tool_name(ToolRole.SPAWN_AGENT) }}` with no `agent`, `model` or `from` is refused, as it would run at your model.
  Such a `{{ tool_name(ToolRole.SPAWN_AGENT) }}` on `reasoner`, `reviewer` or opus is refused without a short `reason`.
{% elif has_tool_role(ToolRole.SPAWN_AGENT) %}
- SHOULD match {{ tool_name(ToolRole.SPAWN_AGENT) }}'s `model` to the work. Name one only for expected follow-up, e.g. a foreseeable-blocker stop (size/lint gate, permission denial, build slot).
{% endif %}
{% if cross_author_delegates() %}
  - Cheapest fitting installed tier, escalating on evidence.
  - Judgment (`opus`, `reasoner`/`reviewer`) - design, architecture, root causes, debugging, planning, synthesis.
  - Mechanical (`sonnet`, `worker`/`surveyor`) - decided parallel work: edit pattern, bounded search.
  - Lookup (`haiku`, `<agent>@haiku`) - exact change, known shell recipe, never real reasoning.
{% else %}
{% set suffixed = has(InstallKind.AGENTS) %}
  - **{{ delegate_tier("frontier") }}**{% if suffixed %} (`-{{ delegate_tier("frontier") | lower }}-high`){% endif %} - design, architecture, root-cause work, debugging, planning, synthesis.
  - **{{ delegate_tier("mid") }}**{% if suffixed %} (`-{{ delegate_tier("mid") | lower }}-medium`){% endif %} - parallel mechanical work {{ delegate_tier("frontier") }} decided: edit pattern, bounded search.
  - **{{ delegate_tier("low") }}**{% if suffixed %} (`-{{ delegate_tier("low") | lower }}-medium`){% endif %} - a lookup, exact change, known shell recipe. Judgment, not file count, sets tier. Never real reasoning.
{% endif %}
{% set teams = has(FrontendCapability.AGENT_MESSAGING) and env_set("CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS") %}
{% if not teams %}
- A known target (file, symbol, doc) is a trivial lookup: read it yourself. MUST NOT let it become "find out about X".{% if has_tool_role(ToolRole.SPAWN_AGENT) %} Above the inline floor: one `{{ tool_name(ToolRole.SPAWN_AGENT) }}` per unit.{% endif +%}
{% if has_fai_tool("fork") %}
- MUST start, resume or steer 2+ forks in one codemode script and read their results in one.
- A fork commits that dimension: MUST NOT resume reads on it or reread its report.
{% endif %}
{% else %}
- A known target (file, symbol, doc) is a trivial lookup: read it yourself. MUST NOT let it become "find out about X". Above the inline floor, units go to `coordinator`.
- A spawn commits that dimension: MUST NOT resume reads on it or re-read its report.{% if has_tool_role(ToolRole.SEND_MESSAGE) %} `{{ tool_name(ToolRole.SEND_MESSAGE) }}` instead.{% endif +%}
{% endif %}
- Design/editor agents MUST NOT run tests.

{% if has_tool_role(ToolRole.SPAWN_AGENT) and (has(FrontendCapability.AGENT_MESSAGING) or has_fai_tool("fork", param="branch")) %}
## Who holds `{{ tool_name(ToolRole.SPAWN_AGENT) }}`

{% if not has(FrontendCapability.AGENT_MESSAGING) %}
- Any delegate except a `team` MUST NOT fork.
- A `team` forks readers and writers (landing in its worktree) and reports once. Given `branch`, it pushes and owns that change per the `lead` skill.
  A writer member gets branch `fork/<name>` unless `branch` is set. For a second repo, set `target`, `branch` and `base`, never a clone in the worktree.
- A `reader` (default) only reads. A `writer` works only in its worktree, landing on the current branch or its `branch`, one per branch.
  A writer MUST NOT `cd` outside its worktree. It uses absolute paths or `git -C` instead.
  A writer MUST NOT push or open a PR unless its task grants it. Where granted, it pushes only after CLEAN or the stop rule. It commits locally and replies with its worktree and head.
  A writer given `branch` MUST get `target`, the change's checkout, else the fork uses another. On an existing checkout it takes `target` alone.
- SHOULD keep each writer task in one context.
- A cold worker starts with an empty session: its `task` MUST carry every binding constraint.
{% else %}
- MUST use only named tiers, passing the installed `<tier>-<model>-<effort>` name, never the bare tier - `reasoner` ({{ delegate_tier("frontier") }}, holds `{{ tool_name(ToolRole.SPAWN_AGENT) }}`), `worker` (mechanical),
  `surveyor` (read-only){% if teams %}, `coordinator` (breakdown, `Explore`-only `{{ tool_name(ToolRole.SPAWN_AGENT) }}`){% endif %}. Never `general-purpose`.
- `Explore`/`Plan` inherit no rules: their prompt MUST carry every binding constraint. SHOULD prefer `Explore` to `surveyor` for bounded read-only search.
- Only main spawns a NAMED teammate. Roster is flat. `reasoner` MAY fan out unnamed subagents (may recurse){% if teams %}, `coordinator` unnamed `Explore` only. Else report to `coordinator` for the AGENT REQUEST{% endif %}.
{% endif %}

{% endif %}
## Parallelise by default

- SHOULD parallelise decomposable work above the inline floor, design and research too, unless a step needs prior output.
{% if has_fai_tool("fork") and not teams %}
- Main MUST fork a new ask above the inline floor under the work cap in the batch ending its step, not after bookkeeping (memory writes, retries).
{% endif %}
- On open design questions, SHOULD send {{ delegate_tier("frontier") | replace("Judgment", "judgment") }} delegates on a few angles and synthesize.

{% if has_fai_tool("fork") %}
## Reuse a warm fork

- SHOULD give a finished warm low-context fork its next judgment task via `fork_resume`.
- For judgment work, MUST start cold only if no warm fork holds the context or it costs more.
{% if has_fai_tool("fork", param="from") %}
- SHOULD use `from` mainly for many forks on one base.
{% endif %}

{% endif %}
## Effort, not model tier

{% if not has(FrontendCapability.AGENT_MESSAGING) %}
{% if has_fai_tool("fork", param="agent") %}
- A warm fork runs at main's model and effort, a cold one at its `agent`/`model`'s, else pi's default. Mechanical/lookup SHOULD run `low`/`medium`.
{% endif %}
{% else %}
- Unset, a delegate inherits the spawner's effort: a mechanical {{ delegate_tier("mid") }}/{{ delegate_tier("low") }} SHOULD run `low`/`medium`.
{% endif %}
- Within {{
  delegate_tier("frontier") | replace("Judgment", "judgment")
  }}: a quick or two-option call is `medium`. `high`/`xhigh` only for architecture, hard root cause, cross-source synthesis.
{% if has(FrontendCapability.AGENT_MESSAGING) and has_tool_role(ToolRole.SPAWN_AGENT) %}
- `{{ tool_name(ToolRole.SPAWN_AGENT) }}` has no `effort` param - a delegate runs at its `subagent_type`'s pin.{% if has_tool_role(ToolRole.WORKFLOW) %}
  `{{ tool_name(ToolRole.WORKFLOW) }}`'s `agent()` takes `opts.effort`.{% endif %}
{% endif %}

## Escalation and waiting

- A delegate stuck on ambiguity or needing a user preference SHOULD escalate.
- MUST stop a review loop per `pr-review`'s `review-loop.md`.
- A delegate whose work outgrows its estimate (steps/files/phases) MUST stop and escalate to its owner, noting more agents may help.
- MUST NOT idle-wait on a background agent or command, `sleep` or placeholder. {% if
  has(FrontendCapability.COMPLETION_WAKES) or has_fai_feature("fork-wake") %}Completion wakes you, so work or end turn.{% endif %}{% if
  has(FrontendCapability.AGENT_MESSAGING) and has_tool_role(ToolRole.SEND_MESSAGE) %} Exception: while any delegate runs,
  MUST keep ONE background `sleep 300` armed per session. On firing, MUST `{{ tool_name(ToolRole.SEND_MESSAGE) }}` each delegate silent since arming for status, then re-arm.{% endif +%}
- A delegate's status summary about an issue, PR or review is not live state once it is older than this turn. MUST re-read the item before stating its state.
{% if has(FrontendCapability.AGENT_MESSAGING) and has_tool_role(ToolRole.SEND_MESSAGE) %}
- A mid-turn message is ignored: wait or re-verify. Once idle, `{{ tool_name(ToolRole.SEND_MESSAGE) }}` resumes a NAMED delegate - ask for a missing section, not re-derive.
- A resend returns a SUMMARY. Read its transcript `.jsonl` under `subagents/` - MUST NOT re-ask/re-run.
{% endif %}
