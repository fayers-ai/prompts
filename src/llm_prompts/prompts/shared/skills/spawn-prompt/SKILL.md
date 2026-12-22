---
name: spawn-prompt
description: What a delegate's spawn prompt or task must carry. Use before writing the task for any delegate you start or steer.
load_when: tool-role:spawn-agent
---

# Spawn prompt contract

State the change concisely.
State derivable mechanics only if risky or ambiguous.{% if has_tool_role(ToolRole.SEND_MESSAGE) %} `{{ tool_name(ToolRole.SEND_MESSAGE) }}` follows this plus
`anti-yap.md`: ask/answer only.{% endif +%}

- MUST NOT ask a read-only role to write files - artifacts go to a `{% if has_fai_tool("fork") %}writer{% else %}worker{% endif %}`, scratch notes to the report unless asked.
- MUST state a code comment's policy/convention, not draft prose.
- A design/planning prompt MUST send full output to implementers, and only change, gain, risk to main.
- Where a lead starts several planners for one task, it MUST give every planner's spawn prompt one shared plan contract: the plan format and required fields.
- MUST state the goal and constraints, not the steps. The delegate investigates and picks its own approach.
- MUST name each skill that applies (e.g. `tdd`, `pr-review`). MUST NOT copy, summarise or excerpt its text: the delegate reads the skill itself.

{% if has_fai_tool("fork") and has_fai_feature("fork-context")
%}A warm fork inherits the session: its task SHOULD be one line, ideally the user's words, and MUST add the list items its role changes (scope boundary, own paths).
{% endif %}Every {% if has_fai_tool("fork") and has_fai_feature("fork-context") %}cold worker's {% endif %}spawn prompt MUST specify:

{% if has(FrontendCapability.ROLE_BUNDLES) %}
- the memory/MCP facts it needs.
{% endif %}
- source order - memory, local checkout, internal/official docs, public web last - report back if unanswered, never widen.
- for a tracked task (memory `task/`, plan slice, ticket): its recorded decisions, and that new ones go to the report, never memory.
- the scope boundary it MUST NOT cross - remote/live systems: read-only, naming disallowed mutations, whether it may push, and the branch it pushes to.
- MUST NOT tell it to stop on a guard block that names a remedy it can follow. It follows the remedy. It MAY quote a block with no remedy.
{% if has(FrontendCapability.ROLE_BUNDLES) %}
- where it MAY run `contribute sync --apply`: the task's first line `GRANT contribute-sync-apply <branch>`, alone, and the command's `--only <branch>`.
{% endif %}
- where others edit the same files: its own paths, and that it MUST NOT touch or repair theirs, even half-written.
- lint/format/test conventions: package config outranks memory/global preferences - MUST match the file edited.
- where the prompt pins a shape (signature, return type, format) and says match a sibling, MUST reconcile them.
- for code/prose, the output-size limit - minimal diff, no unrequested refactors or reformatting, no comment that restates the code or the change description, terse report.
- for a UI/visual change: test-runs.md's rendered check, reported as seen - MUST NOT accept "done" from a test pass or "folded into another slice".
{% if has_tool_role(ToolRole.SHELL) %}
- for a shell-restricted delegate: name {% for role in [ToolRole.READ, ToolRole.SEARCH, ToolRole.FIND] if has_tool_role(role)
  %}{{ "/" if not loop.first else "" }}`{{ tool_name(role) }}`{% if loop.last %} to investigate and {% endif %}{% endfor %}the exact command it MAY run,
  never implicit `{{ tool_name(ToolRole.SHELL) }}`.
{% endif %}
- a delegate asked a question MUST report the answer, not raw output/file text (except failure, error or named value). A drafted edit returns new wording only.
- for a delegate expected to run long (profiling, a broad survey, a big build): a turn budget, and its stages.
  It MUST report each finished measurement in one line as it lands, not only at the end.
  The lead MUST tell the user the expected duration before it starts, and relay each stage.
