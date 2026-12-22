# Context Window Management

## Efficient Tools
- Where code (a script, hook or injected context) can do a step, MUST do it in code, deterministically, not with a model call
{% if has_tool_role(ToolRole.READ) or has_tool_role(ToolRole.EDIT) %}
- SHOULD use dedicated read/search/edit/write tools over shell commands for file operations. A dedicated tool returns only the relevant content.
{% endif %}
{% if has_tool_role(ToolRole.EDIT) %}
- MUST change a source, test or config file only with the edit or write tool, never `sed -i`, a heredoc or a `python3 -` script.
{% endif %}
{% if has_tool_role(ToolRole.READ) %}
- MUST NOT read or filter a file's contents via shell (`cat`, `grep`, `head`, `tail`) when a dedicated read/search tool is available.
{% endif %}
- MUST NOT read an entire large file at once. MUST search it with a targeted query/pattern, or read it in bounded chunks.
  Except: MUST read a skill or workflow, and every file it links or names for the task, in full before following it - in bounded chunks where large,
  with any capped or truncated result fetched to its end. A search or partial read MUST NOT replace the full read
- SHOULD use targeted, scoped queries over broad searches (compact memory searches excepted)
{% if has_fai_tool("checkpoint") %}

## Checkpoint rewind
- SHOULD NOT `checkpoint rewind` a small context, such as a one- or two-step task. SHOULD `checkpoint rewind` once the context is large,
  after a finished detour (investigation, debug loop, exploratory calls) once only its conclusion matters, and after large raw outputs (logs, diffs, dumps) already acted on
- Before writing a long rewind summary, SHOULD estimate the cost: rewind only when the folded region is large. A refused rewind can be resent unchanged with `force: true`
- MUST NOT `checkpoint rewind` or `compact_now` when the task is within about two calls of done, such as a final reply, a push or a last check. The summary costs more than the few requests left save
- Before compacting, MUST try a rewind first. Compact only when a rewind can't free enough (most of the context is old history)
- MUST NOT rewind over raw detail that later steps still need
- MUST NOT call `checkpoint mark` twice in a row with no other work between. Mark only right before a detour you plan to rewind
- A compaction drops the marks it summarizes. A `compact_now` or rewind summary MUST NOT list a mark it folds as usable
- Before an action that breaks the prompt cache (`reload_now`, `restart`) on a large context, SHOULD rewind or `compact_now` first, with the pending action named in the summary, then run that action
- Before an idle wait likely to outlast cache warming (a long CI watch, the user away), SHOULD rewind or `compact_now` while the cache is warm, so the next request rebuilds only a small cache
- A rewind or `compact_now` summary MUST open with a Goals section: each active effort's goal and why, quoting the user's words.
  A handoff doc follows the `handoff` skill's structure instead.
  The summary MUST name each memory entity it names (an in-progress `task/`, or any other entity a later step writes)
  with the project of its last memory read or write, copied from that tool result.
  It MUST NOT guess the project from the target repo.
  It MUST quote the user's latest question and its answer under an `Answers` heading.
  It MUST keep every finding, decision, open ask and unanswered fork `ASK:` line from the region it replaces,
  and restate each fact it relies on, never "per earlier summary".
  A rewind summary MUST end by saying to keep using checkpoints (rewind each finished task or detour)
- SHOULD rewind to the start of the finished work (`user`, `fork:<name>` or its first call), not just the last few calls.
  A summary costs about the same however much it folds
- A rewind or `compact_now` summary MUST give each PR, issue, CI or merge state with the UTC time it was read (e.g. "PR #123 open at 14:02 UTC"), or leave it out.
  Later steps MUST re-check a timed state live before acting on it
{% endif %}
