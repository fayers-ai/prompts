---
roles: lead, coordinator, reasoner
audience: team
targets: claude-code, pi
---

# Delegation

- MUST delegate complex thought to {% if AGENT == "pi" %}a judgment agent{% else %}an Opus agent{% endif %}, not inline.
- Main MUST run work (research, builds, side lookups: API reads, diffs, memory, and code edits or fixes, however small)
  in background agents, except a known-target read its step needs or a small lookup.
  A small lookup (under 5 independent reads{% if AGENT == "pi" %}, or one codemode script{% endif %}) MUST stay inline unless the user asks for a delegate.{% if AGENT == "pi" %}
  SHOULD `checkpoint rewind` it once acted on.{% endif +%}
{% if AGENT == "pi" %}
- SHOULD run mechanical or review work, writers included, as a cold worker (`fork` + its tier's `agent`, else `model`), judgment and side lookups as a warm fork.
  A writer or team `fork` with no `agent`, `model` or `from` is refused, as it would run at your own model.
  A writer or team `fork` on `reasoner`, `reviewer` or opus is refused without a short `reason`.
{% else %}
- SHOULD match {{TOOL_AGENT}}'s `model` to the work. Name one only for expected follow-up, e.g. a foreseeable-blocker stop (size/lint gate, permission denial, build slot).
{% endif %}
{% if AGENT == "pi" %}
  - Cheapest fitting installed tier by job, escalating on evidence.
  - Judgment (`opus`, `reasoner`/`reviewer`) - design, architecture, root causes, debugging, planning, synthesis.
  - Mechanical (`sonnet`, `worker`/`surveyor`) - decided parallel work: edit pattern, bounded search.
  - Lookup (`haiku`, `<agent>@haiku`) - exact change, known shell recipe, never real reasoning.
{% else %}
  - **Opus** (`-deep`) - design, architecture, root-cause work, debugging, planning, synthesis.
  - **Sonnet** (`-mid`) - parallel mechanical work Opus decided: edit pattern, bounded search.
  - **Haiku** (`-low`) - a lookup, exact change, known shell recipe. Judgment, not file count, sets tier. Never real reasoning.
{% endif %}
{% if AGENT == "pi" %}
- A known target (file, symbol, doc) is a trivial lookup: read it yourself. MUST NOT let it become "find out about X". Above the inline floor: one `fork` per unit.
- MUST start, resume or steer 2+ forks in one codemode script and read their results in one.
- A fork commits that dimension: MUST NOT resume reads on it or reread its report.
{% else %}
- A known target (file, symbol, doc) is a trivial lookup: read it yourself. MUST NOT let it become "find out about X". Above the inline floor, units go to `coordinator`.
- A spawn commits that dimension: MUST NOT resume reads on it or re-read its report. `SendMessage` instead.
{% endif %}
- Design/editor agents MUST NOT run tests.

## Who holds `{{TOOL_AGENT}}`

{% if AGENT == "pi" %}
- Any delegate except a `team` MUST NOT fork.
- A `team` forks readers and writers (landing in its worktree) and reports once. Given `branch`, it pushes and owns that change per the `lead` skill.
- A `reader` (default) only reads. A `writer` works only in its worktree, landing on the current branch or its `branch`, one per branch.
  A writer given `branch` MUST get `target`, the change's checkout, else the fork uses another. A writer on an existing checkout takes `target` alone.
- SHOULD keep each writer task in one context, not relay it across contexts.
- A cold worker starts with an empty session: its `task` MUST carry every binding constraint.
{% else %}
- MUST use only named tiers, passing the installed `<tier>-<model>-<effort>` name, never the bare tier - `reasoner` (Opus, holds `{{TOOL_AGENT}}`), `worker` (mechanical),
  `surveyor` (read-only), `coordinator` (breakdown, `Explore`-only `{{TOOL_AGENT}}`). Never `general-purpose`.
- `Explore`/`Plan` inherit no rules: their prompt MUST carry every binding constraint. SHOULD prefer `Explore` to `surveyor` for bounded read-only search.
- Only main spawns a NAMED teammate. Roster is flat. `reasoner` MAY fan out unnamed subagents (may recurse), `coordinator` unnamed `Explore` only. Else report to `coordinator` for the AGENT REQUEST.
{% endif %}

## Parallelise by default

- SHOULD parallelise decomposable work above the inline floor, design/research too, unless a step needs prior output.
{% if AGENT == "pi" %}
- Main MUST fork a new ask above the inline floor under the work cap in the batch ending its step, not after bookkeeping (memory writes, retries).
{% endif %}
- On open design questions, SHOULD send {% if AGENT == "pi" %}judgment{% else %}Opus{% endif %} delegates on a few angles and synthesize.

{% if AGENT == "pi" %}
## Reuse a warm fork

- SHOULD give a finished warm low-context fork its next judgment task via `fork_resume`.
- For judgment work, MUST start cold only if no warm fork holds the context or it costs more.
- SHOULD use `from` mainly for many forks on one base.

{% endif %}
## Effort, not model tier

{% if AGENT == "pi" %}
- A warm fork runs at main's model and effort, a cold one at its `agent`/`model`'s, else pi's default. Mechanical/lookup SHOULD run `low`/`medium`.
{% else %}
- Unset, a delegate inherits the spawner's effort: a mechanical Sonnet/Haiku SHOULD run `low`/`medium`.
{% endif %}
- Within {% if AGENT == "pi" %}judgment{% else %}Opus{% endif %}: a quick or two-option call is `medium`. `high`/`xhigh` only for architecture, hard root cause, cross-source synthesis.
{% if AGENT != "pi" %}
- `{{TOOL_AGENT}}` has no `effort` param - a delegate runs at its `subagent_type`'s pin.{% if TOOL_WORKFLOW %}
  `{{TOOL_WORKFLOW}}`'s `agent()` takes `opts.effort`.{% endif %}
{% endif %}

## Escalation and waiting

- A delegate stuck on ambiguity or needing a user preference SHOULD escalate.
- MUST stop a review loop per `pr-review`'s `review-loop.md`.
- A delegate whose work outgrows its estimate (steps/files/phases) MUST stop and escalate to its owner, noting more agents may help.
- MUST NOT idle-wait on a background agent/command, `sleep` or placeholder - completion wakes you. Work or end turn.{% if AGENT != "pi" %} Exception: while any delegate runs,
  MUST keep ONE background `sleep 300` armed per session. On firing, MUST `SendMessage` each delegate silent since arming for status, then re-arm.{% endif +%}
{% if AGENT != "pi" %}
- A mid-turn message is ignored: wait or re-verify. Once idle, `SendMessage` resumes a NAMED delegate - ask for a missing/truncated section, not re-derive.
- A resend returns a SUMMARY. Read its transcript `.jsonl` under `subagents/` - MUST NOT re-ask/re-run.
{% endif %}
