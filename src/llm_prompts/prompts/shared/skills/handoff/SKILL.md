---
name: handoff
description: {% if has_fai_tool("compact_now") %}Compact the context into a summary and continue. Use on a `[session]` note or when the user says hand off.{% else %}Write a handoff doc for a fresh session to resume work. Use when ending mid-effort, context high, or user says hand off. Resuming uses `pickup`.{% endif +%}
---

# handoff

If the invocation names a part (a sibling `<part>.md`, e.g. `live`), MUST read `{{SKILL_DIR}}/<part>.md` first.

Write one self-contained, minimal handoff doc a new session can resume from with no prior context.
Then stop the work it hands over, unless the doc compacts the context or goes to an explicitly parallel session.

## Where it goes

{% if not has_fai_tool("compact_now") %}
A live handoff continues the work in a fresh session.

{% endif %}
{% if has_fai_tool("compact_now") %}
{% if has_fai_tool("compact_now", param="instructions") %}
Unless starting a new session, MUST pass the doc as the `compact_now` `instructions` and omit Step 0.
{% endif %}
{% if has_fai_tool("change_dir") %}
MUST use `change_dir` for a cwd or worktree change only when the tool is available and permits the move.
{% endif %}
MUST NOT write `HANDOFF.md` or start a new session unless the user asks for one.
When starting a new session, {% if has_command("herdr") or has_command("hc") %}MUST follow the next paragraph.{% else %}write `HANDOFF.md`.{% endif %}

{% endif %}
{% if has_command("herdr") or has_command("hc") %}
Inside Herdr (`test "${HERDR_ENV:-}" = 1`) or herdr-core (`test -n "${HC_TERMINAL_ID:-}"`),
{% if has_fai_tool("compact_now") %}when starting a new session, {% endif %}MUST send the doc live per `{{SKILL_DIR}}/live.md` and omit Step 0,
unless the user asks for a disk handoff or has opted out.{% if not has_fai_tool("compact_now") %} Otherwise:{% endif %}

{% endif %}
{% if has_fai_tool("compact_now") %}Only for a disk handoff{% if has_command("herdr") or has_command("hc") %} or outside Herdr and herdr-core{% endif %}, write{% else %}Write{% endif %} to
`HANDOFF.md` in the workspace root
(or the directory the work lives in),
unless the user names another location. One handoff doc at a time - overwrite a
stale `HANDOFF.md`.

- Before writing, MUST read any existing `HANDOFF.md` and confirm it belongs to the current effort.
- Where it belongs to a different effort, MUST NOT overwrite it. Append a new section or write a differently-named file, and tell the user about the collision.

## Writing vs. resuming

This skill writes a handoff. "do/resume/pick up the handoff" means execute an existing `HANDOFF.md`, so use `pickup`.
If in doubt about "do the handoff" for an existing doc, use `pickup`, not a rewrite.

## Required structure

The doc MUST open with a self-delete instruction as step 1:

```markdown
# Handoff: <what is being handed off>

## Step 0 - Delete this doc first
Before doing anything else, delete this file (`HANDOFF.md`). The real record
is in memory ([[entity-name]]) and the committed code/docs.
```

Then include, in order:

1. **Where things stand.** What was just completed (commit/branch), the tree/build/test state, the branch name, and whether it is pushed.
2. **The next task, stated concretely.** What "done" looks like for the next slice, and the first action.
3. **Memory entities to load first.** An explicit list of `task/`, `feature/` and `pattern/` entities (with project scope), each with a one-line note:
   a `task/` its status and what is pending, a `feature/` its gotchas and decisions, a `pattern/` the technique that applies.
4. **Context the code doesn't show.** Decisions and why, dead ends ruled out, gotchas and fidelity gaps. Reference step-3 entities with `[[entity-name]]` instead of restating their detail.
5. **Known failures and caveats.** Expected or pre-existing red vs. what the next session must fix.
6. **Verification commands.** Exact build/test commands for the starting state and the next slice.

## Rules

- Write for a resuming session with zero context that acts on your claims without re-checking.
  State a fact (a commit SHA, "tests pass") only if verified this session. Mark anything inferred or relayed "UNVERIFIED - re-check before relying on this".
- MUST NOT commit or push uncommitted work unless the user asks. Capture the tree as-is and note what is uncommitted and where.
{% if has_fai_tool("fork_steer") %}
- Before writing, MUST `fork_steer` each live background fork to reach a commit or checkpoint and report its state, and MUST read its result message before ending.
- The doc and the reply MUST name every `fork` worktree not yet landed and what state it left.
{% else %}
- Before writing, MUST {% if has_tool_role(ToolRole.SEND_MESSAGE) %}`{{ tool_name(ToolRole.SEND_MESSAGE) }}`{% else %}message{% endif %} each running delegate to reach a commit or checkpoint and report its state. MUST wait for that report{% if has_tool_role(ToolRole.STOP_AGENT) %} before `{{ tool_name(ToolRole.STOP_AGENT) }}`{% endif %}.
  A handoff request is not an instruction to stop in-flight work.
- The doc and the reply MUST name every delegate stopped and what state it left.
{% endif %}
- Durable facts (decisions, learnings, task status) MUST be in memory before you write the doc. If not, persist them now per `session-end`.
- MUST NOT dump diffs or narrate play-by-play. Link the commit, summarise intent, use bullets.
- Point to the plan file, if any.
- MUST point the resuming session at the workspace's governing rules file (if any) and the effort's authoritative memory entity, not only the doc.
- For multi-step work, MUST tell the resuming session to track steps {% if has(FrontendCapability.TASK_LIST) and has_tool_role(ToolRole.TASK_CREATE) and has_tool_role(ToolRole.TASK_UPDATE) and has_tool_role(ToolRole.TASK_LIST) %}with the harness task tools
  ({{ tool_name(ToolRole.TASK_CREATE) }}/{{ tool_name(ToolRole.TASK_UPDATE) }}/{{ tool_name(ToolRole.TASK_LIST) }}){% else %}as memory `task/` entities{% endif %} and update status as it goes.
- For multi-phase work, MUST list EVERY remaining phase or slice with its status, scope and context or references (file:line, gate).
{% if has_fai_tool("compact_now") %}
- Unless the doc went to `compact_now`, after writing the doc, run `session-end` except its step 4 task review.
  If you came from `session-end`, do not run it again. Then tell the user where the doc lives.
{% else %}
- After writing the doc, run `session-end` except its step 4 task review. If you came from `session-end`, do not run it again. Then tell the user where the doc lives.
{% endif %}
