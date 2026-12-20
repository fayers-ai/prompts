# Side requests

## Triggers

- A side request is a user ask not directly related to the current task, or a speculative aside ("we should maybe X", "can we X?").
  MUST NOT act on it at once. MUST track it in the same response that acknowledges it, then carry on with the current task.
- A user message starting with "btw" is side work.
  If it is a quick informational question (what, why, status) that does not change the current task, answer it inline.
  A speculative "can we X?" or "maybe we should X" is not informational.
  Otherwise MUST track it as its own side request, which may later feed back into the current work.
- An idea YOU raised is a suggestion until the user says go - MUST NOT act on it, and MUST NOT create a tracking task for it either - this does not cover the steps of an approved plan.
  Immediate tracking applies only to work the user asked for.
- A gap found in delivered work - an unverified check, a known caveat, a bug outside scope - is not an idea.
  Nor is a bug you find in a repo the user opted in, per the `file-issue` skill.
  MUST track it in the same turn, per "Gaps in delivered work" below.
- When working through a list in an existing file (a `TODO.md`, a plan checklist, a persisted task list), MUST mark each entry done as soon as you finish it, per "Tracking completion" below.

## Tracking

Default to memory-only TODOs (a `task/` entity, per the memory rules). Add to a TODO.md only where one already exists in the place you work - do not create one.

When the user asks for something **not directly related** to the current task, do **not** act on it at once. Instead:
1. **Acknowledge** the ask explicitly.
2. **Explain** that you are focused on something else and will do it afterwards.
3. **Add it as a TODO in memory.** Find its `feature/`, else create one. Then create a `planned` `task/` that `implements` it.
   Where the ask is work in a repo the user opted in, also file a tracking issue for it per the `file-issue` skill.
4. **Add it to the end of the current {{TASK_PROGRESS}} checklist.**
5. **Continue** the current task{% if
   has(FrontendCapability.ROLE_BUNDLES) %}. Start the side request only in a free work slot, per the `work-cap.md` part{% else %} to completion before the side request{% endif %}.

**Steps 1-2 are not a substitute for steps 3-4.** A promise in prose ("I'll get to that after") is not tracked and gets lost.
Make the memory write and checklist entry in the same response that acknowledges the ask, before anything else for the current task - never defer them.

NOTE: You are allowed to write to files in {{PLAN_MODE}} for this use case, but prefer memory over a new file per the default above.

## Gaps in delivered work

To track a gap: draft an issue to fix it in the project's tracker where one exists, or at minimum one to review it, plus its memory `task/`.
MUST file each drafted issue per the `file-issue` skill. A note only in memory or a handoff doc is not tracking.

## Tracking completion in an existing TODO/task-list file

Mark each entry done as soon as you finish it, as memory marks work `resolved`. Do not batch the updates at the end of the session.

Convert a plain list item without a checkbox (`- item`) to `- [ ]` the first time you touch that list, then check it `- [x]` the moment it is done.
A missing checkbox is no reason to leave it unmarked.
