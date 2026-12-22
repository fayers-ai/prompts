---
roles: lead, coordinator, reasoner
audience: team
targets: claude-code, pi
---

# Delegation

- MUST delegate complex thought to {% if has(FrontendCapability.CROSS_PROVIDER_DELEGATES) %}a judgment agent{% else %}an Opus agent{% endif %}, not inline.
- Main MUST run work (research, builds, side lookups such as API reads, diffs and memory, and code edits or fixes, however small)
  in background agents, except a known-target read its step needs or a small lookup.
  A small lookup (under 5 independent reads{% if not
  has(FrontendCapability.AGENT_MESSAGING) %}, or one codemode script{% endif %}) MUST stay inline unless the user asks for a delegate.{% if not has(FrontendCapability.AGENT_MESSAGING) %}
  SHOULD `checkpoint rewind` it once acted on.{% endif +%}
{% if not has(FrontendCapability.AGENT_MESSAGING) %}
- SHOULD run mechanical or review work, writers included, as a cold worker (`fork` + its tier's `agent`, else `model`), judgment and side lookups as a warm fork.
  A writer or team `fork` with no `agent`, `model` or `from` is refused, as it would run at your model.
  Such a `fork` on `reasoner`, `reviewer` or opus is refused without a short `reason`.
{% else %}
- SHOULD match {{TOOL_AGENT}}'s `model` to the work. Name one only for expected follow-up, e.g. a foreseeable-blocker stop (size/lint gate, permission denial, build slot).
{% endif %}
{% if has(FrontendCapability.CROSS_PROVIDER_DELEGATES) %}
  - Cheapest fitting installed tier, escalating on evidence.
  - Judgment (`opus`, `reasoner`/`reviewer`) - design, architecture, root causes, debugging, planning, synthesis.
  - Mechanical (`sonnet`, `worker`/`surveyor`) - decided parallel work: edit pattern, bounded search.
  - Lookup (`haiku`, `<agent>@haiku`) - exact change, known shell recipe, never real reasoning.
{% else %}
  - **Opus** (`-opus-high`) - design, architecture, root-cause work, debugging, planning, synthesis.
  - **Sonnet** (`-sonnet-medium`) - parallel mechanical work Opus decided: edit pattern, bounded search.
  - **Haiku** (`-haiku-medium`) - a lookup, exact change, known shell recipe. Judgment, not file count, sets tier. Never real reasoning.
{% endif %}
{% if not has(FrontendCapability.AGENT_MESSAGING) %}
- A known target (file, symbol, doc) is a trivial lookup: read it yourself. MUST NOT let it become "find out about X". Above the inline floor: one `fork` per unit.
- MUST start, resume or steer 2+ forks in one codemode script and read their results in one.
- A fork commits that dimension: MUST NOT resume reads on it or reread its report.
{% else %}
- A known target (file, symbol, doc) is a trivial lookup: read it yourself. MUST NOT let it become "find out about X". Above the inline floor, units go to `coordinator`.
- A spawn commits that dimension: MUST NOT resume reads on it or re-read its report. `SendMessage` instead.
{% endif %}
- Design/editor agents MUST NOT run tests.

## Who holds `{{TOOL_AGENT}}`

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
- MUST use only named tiers, passing the installed `<tier>-<model>-<effort>` name, never the bare tier - `reasoner` (Opus, holds `{{TOOL_AGENT}}`), `worker` (mechanical),
  `surveyor` (read-only), `coordinator` (breakdown, `Explore`-only `{{TOOL_AGENT}}`). Never `general-purpose`.
- `Explore`/`Plan` inherit no rules: their prompt MUST carry every binding constraint. SHOULD prefer `Explore` to `surveyor` for bounded read-only search.
- Only main spawns a NAMED teammate. Roster is flat. `reasoner` MAY fan out unnamed subagents (may recurse), `coordinator` unnamed `Explore` only. Else report to `coordinator` for the AGENT REQUEST.
{% endif %}

## Parallelise by default

- SHOULD parallelise decomposable work above the inline floor, design and research too, unless a step needs prior output.
{% if not has(FrontendCapability.AGENT_MESSAGING) %}
- Main MUST fork a new ask above the inline floor under the work cap in the batch ending its step, not after bookkeeping (memory writes, retries).
{% endif %}
- On open design questions, SHOULD send {% if has(FrontendCapability.CROSS_PROVIDER_DELEGATES) %}judgment{% else %}Opus{% endif %} delegates on a few angles and synthesize.

{% if not has(FrontendCapability.AGENT_MESSAGING) %}
## Reuse a warm fork

- SHOULD give a finished warm low-context fork its next judgment task via `fork_resume`.
- For judgment work, MUST start cold only if no warm fork holds the context or it costs more.
- SHOULD use `from` mainly for many forks on one base.

{% endif %}
## Effort, not model tier

{% if not has(FrontendCapability.AGENT_MESSAGING) %}
- A warm fork runs at main's model and effort, a cold one at its `agent`/`model`'s, else pi's default. Mechanical/lookup SHOULD run `low`/`medium`.
{% else %}
- Unset, a delegate inherits the spawner's effort: a mechanical Sonnet/Haiku SHOULD run `low`/`medium`.
{% endif %}
- Within {% if
  has(FrontendCapability.CROSS_PROVIDER_DELEGATES) %}judgment{% else %}Opus{% endif
  %}: a quick or two-option call is `medium`. `high`/`xhigh` only for architecture, hard root cause, cross-source synthesis.
{% if has(FrontendCapability.AGENT_MESSAGING) %}
- `{{TOOL_AGENT}}` has no `effort` param - a delegate runs at its `subagent_type`'s pin.{% if TOOL_WORKFLOW %}
  `{{TOOL_WORKFLOW}}`'s `agent()` takes `opts.effort`.{% endif %}
{% endif %}

## Escalation and waiting

- A delegate stuck on ambiguity or needing a user preference SHOULD escalate.
- MUST stop a review loop per `pr-review`'s `review-loop.md`.
- A delegate whose work outgrows its estimate (steps/files/phases) MUST stop and escalate to its owner, noting more agents may help.
- MUST NOT idle-wait on a background agent or command, `sleep` or placeholder. Completion wakes you, so work or end turn.{% if
  has(FrontendCapability.AGENT_MESSAGING) %} Exception: while any delegate runs,
  MUST keep ONE background `sleep 300` armed per session. On firing, MUST `SendMessage` each delegate silent since arming for status, then re-arm.{% endif +%}
- A delegate's status summary about an issue, PR or review is not live state once it is older than this turn. MUST re-read the item before stating its state.
{% if has(FrontendCapability.AGENT_MESSAGING) %}
- A mid-turn message is ignored: wait or re-verify. Once idle, `SendMessage` resumes a NAMED delegate - ask for a missing section, not re-derive.
- A resend returns a SUMMARY. Read its transcript `.jsonl` under `subagents/` - MUST NOT re-ask/re-run.
{% endif %}
