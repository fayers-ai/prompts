# Skill usage (HIGHEST importance)

## Session Start

{% if not has(FrontendCapability.BACKGROUND_PROCESSES) %}
At the start of every new conversation, you **MUST** use the `session-start` skill before responding to the user's first message.
Your first tool call in a new conversation MUST be invoking `session-start`, before any file read, edit, search, or other tool use, even when the request points straight at a specific file or action.

{% endif %}
A subagent (started by another agent) MUST NOT run `session-start`.

## Planning

Once you have planned an implementation and BEFORE showing it to the user (e.g. when you present any plan), you **MUST** use the `refine-plan` skill to refine it,
and MUST do so every time you present a plan. You MAY call multiple tools in a single response here.

## Implementation

Before you begin the implementation (when the user switches to ACT MODE), you **MUST** use the `pre-implementation` skill to gain further insight into the correct implementation workflow.

## TDD

Before writing code for a new user-facing goal or a reported bug, you **MUST** load the `tdd` skill. MUST NOT batch all tests first then implement.
MUST write a test only where it can catch a real behaviour bug that no other test or check catches, never one that restates the code.

## Session End

Before you mark the task as complete or end a conversation, you **MUST** use the `session-end` skill.
This covers ANY response where you indicate work is finished ("all done", "nothing else outstanding", or similar wrap-up language),
**and any moment you internally conclude that all work is complete** - even if the user has not asked you to wrap up. MUST load and run the skill BEFORE giving any wrap-up summary.

User signals that trigger session-end: "anything else?", "that's it", "we're done", "wrap up", a "thanks" that closes the work (not mid-task), or any question implying the task is finished.
On any of these you MUST run the skill FIRST, then respond.

A subagent MUST NOT run `session-end` - it reports to its lead instead.

## Git

You MUST use the `git-usage` skill before interacting with git in **ANY** way, including running ANY `git` command.

{% if has(InstallKind.AGENTS) %}
## Delegation

Before writing or steering a delegate's task, you MUST use the `spawn-prompt` skill.

{% endif %}
{% if has(FrontendCapability.BACKGROUND_SESSIONS) %}
## Background sessions

In a background session given a `CLAUDE_JOB_DIR`, you MUST use the `background-agents` skill before the first edit.

{% endif %}
## PR review

Before each push, PR creation or PR update, you MUST use the `pr-review` skill on your diff and PR text. A branch whose every commit already has a clean commit review needs only its PR text reviewed.
MUST NOT push or open a PR until local tests pass and a reviewer on {% if cross_author_delegates() %}a model by a different author{% else %}a different model{% endif %} from the writer's returns CLEAN, on the whole diff or on each of its commits.
The stop rule in `pr-review`'s `review-loop.md` MAY let the change ship instead.
Where you cannot start such a reviewer, MUST ask the user for one. A delegate hands the review back to its lead instead.

## Handoff

{% if has_command("herdr") or has_command("hc") %}
- Before a live Herdr or herdr-core handoff, MUST use the `handoff` skill and read its `live.md` part.
{% endif %}

Where a `HANDOFF.md` is present in the workspace at session start, or the user points you at a handoff doc (their own or another agent's),
you **MUST** use the `pickup` skill before doing anything else with it. This includes before reading it in full or deciding it is stale.
MUST NOT re-verify claims the handoff or memory already states as fact.
A subagent MUST NOT run `pickup`.

## AFK

When the user says they are away (AFK, overnight, or leaving work running){% if has_fai_command("/afk") %} or runs `/afk`{% endif %}, you **MUST** use the `afk` skill first
and keep following it until the user {% if has_fai_command("/back") %}runs `/back`{% else %}says they are back{% endif %}.
A subagent MUST NOT run `afk`.

## llm-prompts

You MUST load the `llm-prompts` skill and follow its `setup.md` before running `fai-prompts setup`, `update` or `install` or changing its config.

## Issues

Before filing any issue, you MUST use the `file-issue` skill.

## PR triage

When triaging PRs, you **MUST** use the `pr-triage` skill.
